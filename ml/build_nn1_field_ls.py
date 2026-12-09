"""
Сборка манифеста NN1 яруса 2: expanded + field_ls из Source/Bird_practic.

Правила ML-004 §5: origin=field_ls, сплит по source_file, test полевой
с обоими классами, Colab/for_review не в test. Чужие npy 22 кГц не трогаем.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
DEFAULT_EXPANDED = REPO / "data" / "fragments" / "manifest_nn1_expanded.csv"
DEFAULT_FIELD = REPO / "Source" / "Bird_practic" / "final_dataset.csv"
DEFAULT_OUT = REPO / "data" / "fragments" / "manifest_nn1_field_ls.csv"

# Полевой test: оба класса в заметном числе (по целым source_file).
TEST_SOURCES = {
    "field_036",
    "field_042",
    "field_047",
    "field_025",
    "field_028",
    "field_031",
    "field_033",
    "field_049",
    "field_051",
    "field_040",
}


def norm_source(value: str) -> str:
    name = Path(str(value)).name
    for suffix in (".mp3", ".wav", ".flac", ".ogg"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name


def main() -> None:
    parser = argparse.ArgumentParser(description="Манифест NN1 + field_ls")
    parser.add_argument("--expanded", type=Path, default=DEFAULT_EXPANDED)
    parser.add_argument("--field-csv", type=Path, default=DEFAULT_FIELD)
    parser.add_argument("--field-wav-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    cfg = load_window_config()
    window_json = json.dumps(cfg, ensure_ascii=False)
    wav_dir = args.field_wav_dir or (args.field_csv.parent / "fragments")

    with args.expanded.open(newline="", encoding="utf-8") as fh:
        expanded = list(csv.DictReader(fh))
    with args.field_csv.open(newline="", encoding="utf-8") as fh:
        field_rows = list(csv.DictReader(fh))

    existing_ids = {row["fragment_id"] for row in expanded}
    field_ids = {row["fragment_id"] for row in field_rows}
    overlap_ids = existing_ids & field_ids
    if overlap_ids:
        raise SystemExit(f"fragment_id пересекаются с expanded: {len(overlap_ids)}")

    wav_names = {path.name for path in wav_dir.glob("*.wav")}
    missing_wav = [row["fragment_id"] for row in field_rows if row["fragment_id"] not in wav_names]
    if missing_wav:
        raise SystemExit(f"нет wav для field_ls: {len(missing_wav)} eg={missing_wav[:3]}")

    new_rows: list[dict] = []
    for row in field_rows:
        label = row["label"].strip()
        if label not in {"bird", "no_bird"}:
            split = "skip"
        elif norm_source(row["source_file"]) in TEST_SOURCES:
            split = "test"
        else:
            split = ""  # train/val later
        new_rows.append(
            {
                "fragment_id": row["fragment_id"],
                "source_file": norm_source(row["source_file"]),
                "start_ms": row["start_ms"],
                "duration_sec": row.get("duration_sec") or "2.5",
                "rms": row.get("rms") or "",
                "label": label,
                "fragment_type": row.get("fragment_type") or "",
                "split": split,
                "window_config": window_json,
                "origin": "field_ls",
            }
        )

    # База expanded: нормализуем source_file, сбрасываем split у бывших field test.
    base_rows: list[dict] = []
    for row in expanded:
        item = dict(row)
        item["source_file"] = norm_source(item["source_file"])
        src = item["source_file"]
        label = item["label"].strip()
        if label not in {"bird", "no_bird"}:
            item["split"] = "skip"
        elif item.get("origin") == "final" and item["split"] == "skip":
            pass
        elif src in TEST_SOURCES:
            # На всякий случай: если тот же source всплывёт в expanded.
            item["split"] = "test"
        elif src.startswith("field_"):
            # Бывший полевой test FINAL (002/004/008 и пр.) уходит в train/val —
            # иначе снова зальёт test no_bird.
            item["split"] = ""
        elif item.get("origin") in {"colab", "for_review"} and item["split"] == "test":
            item["split"] = ""
        base_rows.append(item)

    combined = base_rows + new_rows

    # Train/val по целым source_file среди строк с пустым split.
    pending_sources: dict[str, list[dict]] = defaultdict(list)
    for row in combined:
        if row["split"] == "":
            pending_sources[row["source_file"]].append(row)

    rng = random.Random(args.seed)
    source_list = sorted(pending_sources)
    rng.shuffle(source_list)

    usable_total = sum(
        1
        for row in combined
        if row["label"] in {"bird", "no_bird"} and row["split"] != "skip"
    )
    # Уже назначенный test
    test_count = sum(1 for row in combined if row["split"] == "test")
    target_val = max(1, int(round(usable_total * 0.15)))
    val_count = 0
    for src in source_list:
        rows = pending_sources[src]
        # Colab/for_review не в test (уже не в TEST_SOURCES).
        if val_count < target_val:
            for row in rows:
                row["split"] = "val"
            val_count += len(rows)
        else:
            for row in rows:
                row["split"] = "train"

    # Контроль утечки
    by_split: dict[str, set[str]] = defaultdict(set)
    for row in combined:
        if row["split"] in {"train", "val", "test"}:
            by_split[row["split"]].add(row["source_file"])
    leak_train_test = by_split["train"] & by_split["test"]
    leak_val_test = by_split["val"] & by_split["test"]
    if leak_train_test or leak_val_test:
        raise SystemExit(
            f"утечка source_file: train∩test={leak_train_test} val∩test={leak_val_test}"
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "fragment_id",
        "source_file",
        "start_ms",
        "duration_sec",
        "rms",
        "label",
        "fragment_type",
        "split",
        "window_config",
        "origin",
    ]
    with args.output.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in combined:
            writer.writerow({key: row.get(key, "") for key in fieldnames})

    # Сводка
    print(f"wrote {args.output} rows={len(combined)}")
    print("origin", dict(Counter(row["origin"] for row in combined)))
    print("split", dict(Counter(row["split"] for row in combined)))
    for split in ("train", "val", "test"):
        part = [row for row in combined if row["split"] == split]
        print(
            split,
            "n=",
            len(part),
            "labels=",
            dict(Counter(row["label"] for row in part)),
            "origins=",
            dict(Counter(row["origin"] for row in part)),
        )
    test_sources = sorted({row["source_file"] for row in combined if row["split"] == "test"})
    print("test sources", test_sources)
    print("leak train∩test", sorted(leak_train_test))
    print("field_ls audio", len(new_rows), "missing_wav", len(missing_wav))


if __name__ == "__main__":
    main()
