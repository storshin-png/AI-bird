"""
ML-005 §4: кандидаты на разметку L1 — окна 2.5 с без перекрытия.

Пулы:
- неразмеченные участки 72 записей (окна, не пересекающие уже размеченные);
- запись с речью учителя — hard negative «голос человека»;
- `Sound sample` — независимый test;
- `Sample`: 3 записи XC и 2 «утренний лес» — test.

Метки не ставятся. Колонка planned_split фиксирует, куда окно пойдёт после
разметки: окна test-записей не должны попасть в train.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from build_nn1_recording_split import TEST_RECORDS_72
from cut_fragments import load_audio
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "Source" / "Sample"

TEACHER = "zvuk-gde-uchitelnica-govorit-frazu-vy-samyy-hudshiy-klass(zvukovmir.com)"
SAMPLE_TEST = {
    "XC1188278 - _____ ______ - Parus cinereus",
    "XC376517 - _______-________ - Phylloscopus trochilus",
    "XC684334 - _____ ______ - Curruca leucomelaena leucomelaena",
    "living-summer-morning-forest",
    "pleasant-summer-morning-forest-noise",
}

FIELDS = [
    "fragment_id", "source_file", "start_ms", "duration_sec", "rms", "label", "fragment_type",
    "planned_split", "queue_pool", "source_sr", "window_config",
]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    parser = argparse.ArgumentParser(description="Кандидаты L1 для ML-005")
    parser.add_argument("--sample-root", type=Path, default=SAMPLE)
    parser.add_argument("--sound-sample", type=Path, default=REPO / "Sound sample")
    parser.add_argument(
        "--colab-manifest", type=Path,
        default=REPO / "data" / "fragments" / "colab_labeled_500" / "manifest.csv",
    )
    parser.add_argument(
        "--ls-csv", type=Path, default=REPO / "Source" / "Bird_practic" / "final_dataset.csv"
    )
    parser.add_argument("--wav-dir", type=Path, default=REPO / "data" / "fragments" / "l1_ml005")
    parser.add_argument(
        "--output", type=Path,
        default=REPO / "data" / "fragments" / "manifest_l1_ml005_candidates.csv",
    )
    args = parser.parse_args()

    cfg = load_window_config()
    sr = cfg["sample_rate"]
    win = int(round(cfg["window_length_sec"] * sr))
    win_ms = int(round(cfg["window_length_sec"] * 1000))
    window_json = json.dumps(cfg, ensure_ascii=False)

    index = read_csv(args.sample_root / "index.csv")
    raw_72: dict[str, Path] = {}
    field_to_rec: dict[str, str] = {}
    raw_root: dict[str, Path] = {}
    for row in index:
        path = args.sample_root / row["path"].replace("\\", "/")
        rec = Path(row["original_name"]).stem
        if row["project"].startswith("Bird_practic"):
            raw_72[rec] = path
            field_to_rec[path.stem] = rec
        elif row["project"].startswith("("):
            raw_root[rec] = path

    labeled: dict[str, list[int]] = {}
    for row in read_csv(args.colab_manifest):
        labeled.setdefault(Path(row["source_file"]).stem, []).append(int(row["start_ms"]))
    for row in read_csv(args.ls_csv):
        rec = field_to_rec[Path(row["source_file"]).stem]
        labeled.setdefault(rec, []).append(int(row["start_ms"]))

    sources: list[tuple[str, Path, str, str]] = []
    for rec, path in sorted(raw_72.items()):
        if rec == TEACHER:
            sources.append((rec, path, "hn_human_voice", "train"))
        else:
            sources.append((rec, path, "rec72_unlabeled", "test" if rec in TEST_RECORDS_72 else "train"))
    for rec in sorted(SAMPLE_TEST):
        sources.append((rec, raw_root[rec], "sample_test", "test"))
    for path in sorted(args.sound_sample.iterdir()):
        if path.suffix.lower() in {".mp3", ".wav", ".flac", ".ogg"}:
            sources.append((path.stem, path, "sound_sample", "test"))

    args.wav_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for rec, path, pool, planned in sources:
        audio = load_audio(str(path), sr, mix_channels=True)
        rec_sr = sf.info(str(path)).samplerate
        taken = sorted(labeled.get(rec, [])) if pool == "rec72_unlabeled" else []
        for begin in range(0, len(audio) - win + 1, win):
            start_ms = int(round(begin / sr * 1000))
            if any(start_ms < s + win_ms and s < start_ms + win_ms for s in taken):
                continue
            frag = audio[begin : begin + win]
            rms = float(np.sqrt(np.mean(np.asarray(frag, dtype=np.float64) ** 2)))
            if rms < 1e-4:
                continue
            fid = f"{rec}__{start_ms:07d}ms.wav"
            sf.write(args.wav_dir / fid, frag, sr, subtype="PCM_16")
            rows.append({
                "fragment_id": fid, "source_file": rec, "start_ms": start_ms,
                "duration_sec": cfg["window_length_sec"], "rms": round(rms, 6),
                "label": "", "fragment_type": "", "planned_split": planned, "queue_pool": pool,
                "source_sr": rec_sr, "window_config": window_json,
            })

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"candidates {args.output} rows={len(rows)}")
    for pool in ("rec72_unlabeled", "hn_human_voice", "sound_sample", "sample_test"):
        part = [r for r in rows if r["queue_pool"] == pool]
        print(pool, len(part), "planned", dict(Counter(r["planned_split"] for r in part)),
              "records", len({r["source_file"] for r in part}))


if __name__ == "__main__":
    main()
