"""Log-mel прошивки (C, через кольцо и среднее 4 каналов) против ml/generate_spectrograms.py.

Синтетический 4-канальный сигнал пишется только во временный каталог.
Нужны numpy, librosa, pandas, tqdm (как для ml/) и C-компилятор хоста.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

import host_build

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "ml"))

RATE = 44100
WINDOW = 110250
SECONDS = 8
MAX_DB = 0.25


def synth() -> np.ndarray:
    rng = np.random.default_rng(20261211)
    t = np.arange(SECONDS * RATE) / RATE
    chirp = np.sin(2 * np.pi * (2000 * t + 400 * t**2))
    song = np.sin(2 * np.pi * 4200 * t) * (np.sin(2 * np.pi * 3 * t) > 0.6)
    noise = rng.normal(0, 0.05, t.size)
    quiet = np.where((t > 3.0) & (t < 4.2), 0.01, 1.0)
    channels = [
        0.45 * chirp * quiet + noise,
        0.30 * np.roll(song, 40) + 0.5 * noise,
        0.20 * np.roll(chirp, 25) + 0.25 * np.sin(2 * np.pi * 150 * t),
        0.90 * np.clip(3 * song, -1, 1) * quiet + 0.1 * noise,
    ]
    pcm = np.stack([np.clip(np.round(c * 32767), -32768, 32767) for c in channels], axis=1)
    return pcm.astype("<i2")


def write_wav(path: Path, pcm: np.ndarray) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(pcm.shape[1])
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(np.ascontiguousarray(pcm).tobytes())


def reference_int8(logmel: np.ndarray) -> np.ndarray:
    """Field-norm по ml/models/nn1_fieldnorm/MODEL_CARD.md, шаг 6, затем квантование."""
    raw = logmel.astype(np.float32)
    norm = np.clip((raw - raw.mean(axis=-1, keepdims=True)) / 10.0, -3, 4).astype(np.float32)
    return np.clip(np.floor(norm / 0.03125 + 0.5), -128, 127).astype(np.int8)


def main() -> int:
    from generate_spectrograms import wav_to_log_mel
    from window_config import load_window_config

    cfg = load_window_config(None)
    pcm = synth()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        exe, compiler = host_build.build(tmp_path)
        print(f"собрано: {compiler}; C-исходники components/dsp + host/sensor_host.c")
        raw = tmp_path / "synth.raw"
        raw.write_bytes(pcm.tobytes())

        counts = {}
        for hop in (44100, 88200, 22050):
            out = subprocess.run(
                [str(exe), "windows", str(raw), str(hop), str(tmp_path / f"lm{hop}.f32"), str(tmp_path / f"q{hop}.i8")],
                check=True, capture_output=True, text=True,
            ).stdout
            counts[hop] = int(out.strip().split("=")[1])
            expected = (pcm.shape[0] - WINDOW) // hop + 1
            if counts[hop] != expected:
                print(f"шаг {hop}: окон {counts[hop]}, ожидалось {expected}")
                return 1

        hop = 44100
        got = np.fromfile(tmp_path / f"lm{hop}.f32", dtype="<f4").reshape(-1, 128, 216)
        got_q = np.fromfile(tmp_path / f"q{hop}.i8", dtype=np.int8).reshape(-1, 128, 216)
        worst = 0.0
        q_mismatch = 0
        q_worst = 0
        for k in range(got.shape[0]):
            start = k * hop
            frag = tmp_path / f"w{k}.wav"
            write_wav(frag, pcm[start : start + WINDOW])
            ref = wav_to_log_mel(str(frag), cfg, mix_channels=True)
            if ref.shape != (128, 216):
                print(f"окно {k}: эталон формы {ref.shape}")
                return 1
            worst = max(worst, float(np.max(np.abs(got[k] - ref))))
            ref_q = reference_int8(ref)
            diff = np.abs(got_q[k].astype(int) - ref_q.astype(int))
            q_mismatch += int(np.count_nonzero(diff))
            q_worst = max(q_worst, int(diff.max()))

    total = got.shape[0] * 128 * 216
    print(f"окон при шаге 1.0/2.0/0.5 с: {counts[44100]}/{counts[88200]}/{counts[22050]} — как ожидалось")
    print(f"log-mel C против generate_spectrograms.py (--mix-channels), {got.shape[0]} окон: "
          f"максимальное расхождение {worst:.4f} дБ (допуск {MAX_DB})")
    print(f"int8-вход из C-спектра против квантования эталонного спектра по карточке: "
          f"не совпало {q_mismatch} из {total} ({100 * q_mismatch / total:.3f}%), максимум {q_worst} разряд")
    if worst > MAX_DB or q_worst > 1:
        print("расхождение больше допуска")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
