"""
Добавить hard-negatives из Source/Sample в test манифеста NN1.

Ожидает уже нарезанный манифест data/work_tmp/manifest_fragments.csv
(после cut_fragments по staged Sample). XC-птиц и короткие клипы не включает —
в staging кладут только помехи.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]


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
    parser = argparse.ArgumentParser(description="Sample HN → test split")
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
        added.append(
            {
                "fragment_id": row["fragment_id"],
                "source_file": row["source_file"],
                "start_ms": row["start_ms"],
                "duration_sec": row["duration_sec"],
                "rms": row["rms"],
                "label": "no_bird",
                "fragment_type": category(row["source_file"]),
                "split": "test",
                "window_config": window_json,
                "origin": "sample_hn",
            }
        )

    train_val = {row["source_file"] for row in rows if row["split"] in {"train", "val"}}
    leak = train_val & {row["source_file"] for row in added}
    if leak:
        raise SystemExit(f"утечка source_file: {sorted(leak)}")

    combined = rows + added
    fieldnames = list(rows[0].keys())
    with args.manifest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(combined)

    print(f"added {len(added)} → {args.manifest} total={len(combined)}")
    print("types", dict(Counter(row["fragment_type"] for row in added)))
    print(
        "test",
        sum(1 for row in combined if row["split"] == "test"),
        dict(Counter(row["label"] for row in combined if row["split"] == "test")),
    )


if __name__ == "__main__":
    main()
