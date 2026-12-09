"""Host-демо каркаса захвата без платы.

Читает config/window_config.yaml, собирает событие 10 с (pre-roll из кольца ≥ 2 с),
пишет WAV 4ch / 44.1 кГц / 16 бит, телеметрию с UUID v4 и обновляет REPORT.md.

Это не прогон на ESP32-S3. Сырой WAV в git не кладётся.
"""

from __future__ import annotations

import json
import struct
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
YAML = ROOT / "config" / "window_config.yaml"
CAPTURE = ROOT / "firmware" / "capture"
ARTIFACTS = CAPTURE / "artifacts"
REPORT = CAPTURE / "REPORT.md"
HEADER = CAPTURE / "components" / "dsp" / "window_contract.h"


def parse_yaml(path: Path) -> dict:
    parsed: dict = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip().strip('"').strip("'")
        if "." in value:
            parsed[key.strip()] = float(value)
        else:
            try:
                parsed[key.strip()] = int(value)
            except ValueError:
                parsed[key.strip()] = value
    return parsed


def samples(seconds, rate: int) -> int:
    return int(float(seconds) * rate)


class RingBuffer:
    def __init__(self, capacity_frames: int, channels: int) -> None:
        if capacity_frames < 1:
            raise ValueError("capacity")
        self.channels = channels
        self.capacity = capacity_frames
        self.data = [0] * (capacity_frames * channels)
        self.write = 0
        self.filled = 0

    def push(self, frame: tuple[int, ...]) -> None:
        base = self.write * self.channels
        for i, sample in enumerate(frame):
            self.data[base + i] = sample
        self.write = (self.write + 1) % self.capacity
        if self.filled < self.capacity:
            self.filled += 1

    def copy_tail(self, n_frames: int) -> list[int]:
        n = min(n_frames, self.filled)
        if n == 0:
            return []
        if self.filled < self.capacity:
            start = self.filled - n
        else:
            start = (self.write + self.capacity - n) % self.capacity
        out: list[int] = []
        for i in range(n):
            src = (start + i) % self.capacity
            base = src * self.channels
            out.extend(self.data[base : base + self.channels])
        return out


def write_wav(path: Path, pcm: list[int], channels: int, rate: int, bits: int = 16) -> None:
    if bits != 16:
        raise ValueError("only 16-bit")
    data = struct.pack(f"<{len(pcm)}h", *pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        channels,
        rate,
        rate * channels * (bits // 8),
        channels * (bits // 8),
        bits,
        b"data",
        len(data),
    )
    path.write_bytes(header + data)


def read_wav_info(path: Path) -> dict:
    blob = path.read_bytes()
    if blob[0:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise ValueError("not wav")
    channels = struct.unpack_from("<H", blob, 22)[0]
    rate = struct.unpack_from("<I", blob, 24)[0]
    bits = struct.unpack_from("<H", blob, 34)[0]
    data_bytes = struct.unpack_from("<I", blob, 40)[0]
    frames = data_bytes // (channels * (bits // 8))
    duration_sec = frames / rate
    return {
        "channels": channels,
        "sample_rate": rate,
        "bits": bits,
        "frames": frames,
        "duration_sec": duration_sec,
        "path": str(path),
        "size_bytes": len(blob),
    }


def make_telemetry(device_id: str) -> dict:
    event_id = str(uuid.uuid4())
    if uuid.UUID(event_id).version != 4:
        raise RuntimeError("event_id must be UUID v4")
    return {
        "event_id": event_id,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device_id": device_id,
        "battery_v": 3.25,
        "temperature_c": 21.0,
        "bird_flag": 1,
        "bird_probability": 0.0,
        "azimuth_geo_deg": 0.0,
        "azimuth_confidence": 0.0,
        "track_id": "",
        "quality_flag": 0,
    }


def write_report(cfg: dict, wav_info: dict, telemetry: dict, window_ok: bool) -> None:
    checklist = [
        ("Параметры спектрограммы прочитаны из `window_config.yaml`.", True),
        (
            "Окно анализа 2.5 с, hop инференса 1.0 / 2.0 / 0.5 с по режиму питания.",
            window_ok
            and float(cfg["window_length_sec"]) == 2.5
            and float(cfg["hop_inference_base_sec"]) == 1.0
            and float(cfg["hop_inference_adaptive_sec"]) == 2.0
            and float(cfg["hop_inference_high_sensitivity_sec"]) == 0.5,
        ),
        (
            "Событие сохраняет 10 с, 4 канала, pre-roll из кольцевого буфера.",
            wav_info["duration_sec"] == 10.0
            and wav_info["channels"] == 4
            and float(cfg["pre_roll_sec"]) >= 2.0,
        ),
        (
            "В телеметрии есть поля MVP_SPEC §2.1.",
            all(
                k in telemetry
                for k in (
                    "timestamp_utc",
                    "device_id",
                    "battery_v",
                    "temperature_c",
                    "bird_flag",
                    "bird_probability",
                    "azimuth_geo_deg",
                    "azimuth_confidence",
                    "track_id",
                    "quality_flag",
                )
            ),
        ),
        (
            "`event_id` — UUID v4, создан на устройстве (host-симуляция).",
            uuid.UUID(telemetry["event_id"]).version == 4,
        ),
        ("Отчёт размера модели и времени инференса на целевом сценарии.", False),
    ]

    lines = [
        "# Отчёт формата WAV — каркас захвата (CTO-001)",
        "",
        "Пакет: `doc_v2/packets/CTO-001.md`",
        "Ветка: `firmware/capture`",
        "Плата: нет. Прогон на ESP32-S3 не заявляется.",
        "Сырой WAV в git не коммитится; проверка пересоздаёт файл в `artifacts/`.",
        "",
        "## Окно из `config/window_config.yaml`",
        "",
        "| Ключ | Значение |",
        "|---|---|",
        f"| `window_length_sec` | {cfg['window_length_sec']} |",
        f"| `sample_rate` | {cfg['sample_rate']} |",
        f"| `n_fft` | {cfg['n_fft']} |",
        f"| `hop_length` | {cfg['hop_length']} |",
        f"| `window_function` | {cfg['window_function']} |",
        f"| `freq_max` | {cfg['freq_max']} |",
        f"| `representation` | {cfg['representation']} |",
        f"| `hop_inference_base_sec` | {cfg['hop_inference_base_sec']} |",
        f"| `hop_inference_adaptive_sec` | {cfg['hop_inference_adaptive_sec']} |",
        f"| `hop_inference_high_sensitivity_sec` | {cfg['hop_inference_high_sensitivity_sec']} |",
        f"| `pre_roll_sec` | {cfg['pre_roll_sec']} |",
        f"| `event_wav_sec` | {cfg['event_wav_sec']} |",
        "",
        "## WAV события",
        "",
        "| Параметр | Факт |",
        "|---|---|",
        f"| Каналы | {wav_info['channels']} |",
        f"| Частота | {wav_info['sample_rate']} Гц |",
        f"| Битность | {wav_info['bits']} |",
        f"| Длина | {wav_info['duration_sec']} с ({wav_info['frames']} кадров) |",
        f"| Размер файла | {wav_info['size_bytes']} байт |",
        "",
        "Порядок каналов: N, E, S, W. Pre-roll ≥ 2 с берётся из кольцевого буфера,",
        "затем поток дополняется до 10 с.",
        "",
        "## Телеметрия (пример события)",
        "",
        "```json",
        json.dumps(telemetry, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Чеклист приёмки прошивки (`doc_v2/roles/02_CTO.md`)",
        "",
    ]
    for text, ok in checklist:
        mark = "x" if ok else " "
        lines.append(f"- [{mark}] {text}")
    lines.extend(
        [
            "",
            "## Не измерено в этом пакете",
            "",
            "- размер модели NN1 (порог ≤ 500 КБ);",
            "- время инференса на окне (порог ≤ 300 мс);",
            "- прогон на ESP32-S3 — после появления платы.",
            "",
            "## Как воспроизвести",
            "",
            "```text",
            "python contracts/check_window_config.py",
            "python firmware/capture/host/check_contract.py",
            "python firmware/capture/host/run_capture_demo.py",
            "```",
            "",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    cfg = parse_yaml(YAML)
    rate = int(cfg["sample_rate"])
    channels = 4
    bits = 16
    pre_roll = samples(cfg["pre_roll_sec"], rate)
    event_frames = samples(cfg["event_wav_sec"], rate)
    window_samples = samples(cfg["window_length_sec"], rate)

    if pre_roll < samples(2.0, rate):
        print("pre_roll короче 2 с")
        return 1
    if event_frames != samples(10, rate):
        print("event_wav_sec не 10 с")
        return 1
    if rate != 44100:
        print("sample_rate не 44100")
        return 1

    header = HEADER.read_text(encoding="utf-8")
    window_ok = (
        f"#define SAMPLE_RATE {rate}" in header
        and f"#define WINDOW_SAMPLES {window_samples}" in header
        and f"#define N_FFT {int(cfg['n_fft'])}" in header
        and f"#define HOP_LENGTH {int(cfg['hop_length'])}" in header
        and f'#define WINDOW_FUNCTION_NAME "{cfg["window_function"]}"' in header
        and f'#define REPRESENTATION_NAME "{cfg["representation"]}"' in header
        and f"#define PRE_ROLL_SAMPLES {pre_roll}" in header
        and f"#define EVENT_WAV_SAMPLES {event_frames}" in header
    )
    if not window_ok:
        print("window_contract.h расходится с yaml")
        return 1

    ring = RingBuffer(pre_roll, channels)
    # 3 с потока в кольцо, чтобы хвост был полный pre-roll
    for i in range(samples(3.0, rate)):
        ring.push((1000, 2000, -1000, -2000) if (i // 100) % 2 == 0 else (500, 600, -500, -600))

    preroll_pcm = ring.copy_tail(pre_roll)
    if len(preroll_pcm) != pre_roll * channels:
        print("кольцо не отдало pre-roll")
        return 1

    # остаток события после pre-roll
    remain = event_frames - pre_roll
    rest: list[int] = []
    for i in range(remain):
        rest.extend((1500, 2500, -1500, -2500) if (i // 200) % 2 == 0 else (0, 0, 0, 0))

    pcm = preroll_pcm + rest
    if len(pcm) != event_frames * channels:
        print("длина PCM не 10 с")
        return 1

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    wav_path = ARTIFACTS / "event_demo.wav"
    write_wav(wav_path, pcm, channels, rate, bits)
    wav_info = read_wav_info(wav_path)

    if (
        wav_info["channels"] != 4
        or wav_info["sample_rate"] != 44100
        or wav_info["bits"] != 16
        or abs(wav_info["duration_sec"] - 10.0) > 1e-9
    ):
        print("WAV не совпал с 4ch / 44.1 / 16bit / 10s:", wav_info)
        return 1

    telemetry = make_telemetry(device_id="capture-host-demo")
    tele_path = ARTIFACTS / "event_demo_telemetry.json"
    tele_path.write_text(json.dumps(telemetry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    write_report(cfg, wav_info, telemetry, window_ok)

    print("WAV:", wav_info)
    print("event_id:", telemetry["event_id"])
    print("отчёт:", REPORT)
    print("окно прочитано из config/window_config.yaml: ок")
    return 0


if __name__ == "__main__":
    sys.exit(main())
