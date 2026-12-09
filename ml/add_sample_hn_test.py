"""
Добавить hard-negatives из Source/Sample в манифест NN1.

Часть источников — в train (дообучение), часть — holdout в test.
Сплит строго по целому source_file. Ожидает нарезанный
data/work_tmp/manifest_fragments.csv после cut_fragments.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]

# Дообучение на трудных помехах.
TRAIN_SOURCES = {
    "forest-stream-3d-surround-sound",
    "Звук цикад ночью в лесу",
    "Звук сверчка в лесу темной ночью",
    "pleasant-summer-morning-forest-noise",
    "Две такие пчелы летают в саду",
    "Мотоцикл не хочет заводиться",
}

# Holdout: другой ручей, ветер, проезд мотоцикла, crack.
TEST_SOURCES = {
    "forest-stream",
    "wind-noise-in-the-forest-forest-wind-sways-the-trees",
    "Мотоцикл проезжает мимо по дороге",
    "crackling-sonorous-forest",
}


def category(source: str) -> str:
    s = source.lower()
    if "stream" in s:
        return "hn_stream"
    if "wind" in s:
        return "hn_wind"
    if "цикад" in s:
        return "hn_cicada"
    if "сверч" in s:
        return "hn_cricket"
    if "пчел" in s:
        return "hn_bee"
    if "мотоцикл" in s:
        return "hn_motorcycle"
    if "crackling" in s or "broke" in s:
        return "hn_crack"
    if "pleasant-summer" in s:
        return "hn_forest_noise"
    return "hn_other"


def main() -> None:
    parser = argparse.ArgumentParser(description="Sample HN → train/test")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=REPO / "data" / "fragments" / "manifest_nn1_field_ls.csv",
    )
    parser.add_argument(
        "--cut-manifest",
        type=Path,
        default=REPO / "data" / "work_tmp" / "manifest_fragments.csv",
    )
    args = parser.parse_args()

    cfg = load_window_config()
    window_json = json.dumps(cfg, ensure_ascii=False)

    with args.manifest.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    rows = [row for row in rows if row.get("origin") != "sample_hn"]
    existing_ids = {row["fragment_id"] for row in rows}

    with args.cut_manifest.open(encoding="utf-8", newline="") as fh:
        cut_rows = list(csv.DictReader(fh))

    added = []
    for row in cut_rows:
        if row["fragment_id"] in existing_ids:
            continue
        src = row["source_file"]
        if src in TRAIN_SOURCES:
            split = "train"
        elif src in TEST_SOURCES:
            split = "test"
        else:
            raise SystemExit(f"source не в TRAIN/TEST списках: {src}")
        added.append(
            {
                "fragment_id": row["fragment_id"],
                "source_file": src,
                "start_ms": row["start_ms"],
                "duration_sec": row["duration_sec"],
                "rms": row["rms"],
                "label": "no_bird",
                "fragment_type": category(src),
                "split": split,
                "window_config": window_json,
                "origin": "sample_hn",
            }
        )

    train_val = {row["source_file"] for row in rows if row["split"] in {"train", "val"}}
    leak = train_val & {row["source_file"] for row in added if row["split"] == "test"}
    if leak:
        raise SystemExit(f"утечка source_file: {sorted(leak)}")

    combined = rows + added
    fieldnames = list(rows[0].keys())
    with args.manifest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(combined)

    print(f"added {len(added)} → {args.manifest} total={len(combined)}")
    print("sample_hn split", dict(Counter(row["split"] for row in added)))
    print("types", dict(Counter(row["fragment_type"] for row in added)))
    print(
        "test",
        sum(1 for row in combined if row["split"] == "test"),
        dict(Counter(row["label"] for row in combined if row["split"] == "test")),
    )


if __name__ == "__main__":
    main()
