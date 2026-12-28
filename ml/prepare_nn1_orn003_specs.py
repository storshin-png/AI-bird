"""
Локальная подготовка wav и спектрограмм для ML-011.

Аудио и .npy пишутся в data/work_tmp/ и в git не входят.
Окно анализа читается из config/window_config.yaml.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cut_fragments import load_audio  # noqa: E402
from generate_spectrograms import wav_to_log_mel  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def cut_praktika(raw_dir: Path, wav_dir: Path, cfg: dict, extra_starts: dict[str, set[int]]) -> int:
    sr = int(cfg["sample_rate"])
    win = int(round(float(cfg["window_length_sec"]) * sr))
    wav_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() == ".mp3")
    if len(files) != 55:
        raise SystemExit(f"ожидалось 55 MP3 в {raw_dir}, найдено {len(files)}")
    for path in files:
        stem = path.stem
        audio = np.asarray(load_audio(str(path), sr, mix_channels=True), dtype=np.float32)
        starts = set(range(0, max(0, len(audio) - win + 1), win))
        for start_ms in extra_starts.get(stem, set()):
            starts.add(int(round(start_ms / 1000 * sr)))
        for begin in sorted(starts):
            fragment = audio[begin : begin + win]
            if len(fragment) != win:
                continue
            start_ms = int(round(begin / sr * 1000))
            fid = f"praktika_{stem}__{start_ms:07d}ms.wav"
            out = wav_dir / fid
            if not out.exists():
                sf.write(out, fragment, sr, subtype="PCM_16")
            written += 1
    return written


def resolve_wav(row: dict, wav_dirs: list[Path]) -> Path | None:
    audio_path = (row.get("audio_path") or "").strip()
    if audio_path:
        path = Path(audio_path)
        if not path.is_absolute():
            path = REPO / path
        if path.exists():
            return path
    fid = row["fragment_id"]
    for folder in wav_dirs:
        cand = folder / fid
        if cand.exists():
            return cand
    # дубль практики, записанный под каноническим именем rec72 / Sound sample
    source = row["source_file"]
    start = int(float(row["start_ms"]))
    aliases = {
        "Varakushka": "варакушка",
        "Sorokoput-zhulan": "жулан_обыкновенный",
        "Krapivnik": "крапивник",
        "Skvorec": "скворец",
        "b_trjaso": "белая_трясогузка",
        "berkut": "беркут",
        "bolshoy_pestr_dyatel": "большой_пестрый_дятел",
        "voron": "ворон",
        "grus_grus_f": "журавль_серый",
    }
    if source in aliases:
        prak = wav_dirs[-1] / f"praktika_{aliases[source]}__{start:07d}ms.wav"
        if prak.exists():
            return prak
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="ML-011: wav и спектрограммы")
    ap.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_orn003.csv")
    ap.add_argument("--queue", type=Path, default=REPO / "data/annotation/orn_queue_all.csv")
    ap.add_argument("--praktika", type=Path, default=REPO / "data/fragments/manifest_praktika_zvyagintsev.csv")
    ap.add_argument("--raw", type=Path, default=REPO / "Source/Praktika_Zvyagintsev_V_V_TPMm-26-3/raw")
    ap.add_argument("--praktika-wav", type=Path, default=REPO / "data/work_tmp/praktika_zvyagintsev/wav")
    ap.add_argument("--spec-out", type=Path, default=REPO / "data/work_tmp/nn1_orn003/spec")
    ap.add_argument(
        "--spec-existing",
        type=Path,
        nargs="*",
        default=[REPO / "data/work_tmp/nn1_nes_fieldnorm/spec"],
    )
    args = ap.parse_args()

    cfg = load_window_config()
    manifest = read_rows(args.manifest)
    queue = read_rows(args.queue)
    praktika = read_rows(args.praktika)

    extra: dict[str, set[int]] = {}
    for row in queue:
        if row["fragment_id"].startswith("praktika_"):
            extra.setdefault(row["source_file"], set()).add(int(row["start_ms"]))
    for row in praktika:
        extra.setdefault(row["source_file"], set()).add(int(row["start_ms"]))

    n_wav = cut_praktika(args.raw, args.praktika_wav, cfg, extra)
    print("praktika wav slots", n_wav)

    wav_dirs = [
        REPO / "data/fragments/l1_ml005",
        REPO / "data/work_tmp/nn1_nes_fieldnorm/wav",
        REPO / "data/work_tmp/nn1_zenodo_nes/wav",
        REPO / "data/fragments/colab_labeled_500/wav",
        args.praktika_wav,
    ]
    args.spec_out.mkdir(parents=True, exist_ok=True)

    needed = [r for r in manifest if r.get("label") in {"bird", "no_bird"} and r.get("split") in {"train", "val", "test"}]
    # окна шести трудных записей для отдельной оценки, даже если запись исключена из обучения
    holdout = {
        "аист_белый",
        "большой_пестрый_дятел",
        "коростель",
        "свиристель",
        "ворон",
        "кукушка",
        "bolshoy_pestr_dyatel",
        "voron",
    }
    seen = {r["fragment_id"] for r in needed}
    for row in queue:
        if row["source_file"] in holdout or row["fragment_id"].startswith("praktika_"):
            if row["source_file"] in holdout or any(
                row["fragment_id"].startswith(f"praktika_{name}__") for name in holdout
            ):
                if row["fragment_id"] not in seen:
                    needed.append(row)
                    seen.add(row["fragment_id"])

    missing_wav = []
    built = 0
    reused = 0
    for row in needed:
        fid = row["fragment_id"]
        npy_name = fid.replace(".wav", ".npy")
        if any((folder / npy_name).exists() for folder in list(args.spec_existing) + [args.spec_out]):
            reused += 1
            continue
        wav = resolve_wav(row, wav_dirs)
        if wav is None:
            missing_wav.append(fid)
            continue
        spec = wav_to_log_mel(str(wav), cfg, mix_channels=True)
        np.save(args.spec_out / npy_name, spec)
        built += 1
    print(f"specs reused {reused} built {built} missing_wav {len(missing_wav)}")
    if missing_wav:
        print("missing examples", missing_wav[:12])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
