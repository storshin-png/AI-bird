"""
Полный набор NN1: старый train (пул FINAL) + материал Source со сплитом по записи.

База — manifest_nn1_recording_split.csv (72 записи, BirdAudioProject, HN).
К нему добавляются окна FINAL со спектрами нашего пайплайна. Копии одной
записи сводятся в одну группу, чтобы train и val не делили запись.
Test не меняется: FINAL идёт только в train / val.
"""

from __future__ import annotations

import argparse
import csv
import random
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Совпадение спектров окон с одинаковым start_ms = 1.000.
FINAL_ALIASES = {
    "035_Сорока": "XC1039731 - Eurasian Magpie - Pica pica pica",
    "010_Дрозд-рябинник": "XC1014924 - Fieldfare - Turdus pilaris",
    "005_Длиннохвостая_синица_v2": "05_Длиннохвостая_синица",
    "022_Обыкновенная_зеленушка_v2": "22_Обыкновенная_зеленушка",
    "007_Обыкновенная_пищуха_v2": "07_Обыкновенная_пищуха",
}


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    parser = argparse.ArgumentParser(description="NN1: FINAL + Source, сплит по записи")
    parser.add_argument(
        "--base", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_recording_split.csv"
    )
    parser.add_argument(
        "--final", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_field_ls.csv"
    )
    parser.add_argument("--final-spectro", type=Path, default=REPO / "data" / "work_tmp" / "spectrograms")
    parser.add_argument(
        "--output", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_full.csv"
    )
    parser.add_argument("--val-share", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    base = read_csv(args.base)
    fields = list(base[0].keys())
    if "orig_source" not in fields:
        fields.append("orig_source")
    for row in base:
        row["orig_source"] = row["source_file"]

    split_of_record = {}
    for row in base:
        if row["split"] in {"train", "val", "test"}:
            split_of_record[row["source_file"]] = row["split"]
    taken = {(row["source_file"], int(row["start_ms"])) for row in base}

    added, dropped = [], Counter()
    for row in read_csv(args.final):
        if row["origin"] != "final":
            continue
        if row["label"] not in {"bird", "no_bird"}:
            dropped["unsure"] += 1
            continue
        if not (args.final_spectro / row["fragment_id"].replace(".wav", ".npy")).exists():
            dropped["no_audio"] += 1
            continue
        group = FINAL_ALIASES.get(row["source_file"], row["source_file"])
        key = (group, int(row["start_ms"]))
        if key in taken:
            dropped["duplicate_window"] += 1
            continue
        taken.add(key)
        added.append(
            {
                "fragment_id": row["fragment_id"],
                "source_file": group,
                "start_ms": row["start_ms"],
                "duration_sec": row["duration_sec"],
                "rms": row["rms"],
                "label": row["label"],
                "fragment_type": row["fragment_type"] if row["label"] == "bird" else "",
                "split": split_of_record.get(group, ""),
                "window_config": row["window_config"],
                "origin": "final",
                "label_source": "final",
                "source_sr": "",
                "orig_source": row["source_file"],
            }
        )

    if any(row["split"] == "test" for row in added):
        raise SystemExit("окна FINAL попали в группу test-записи")

    pending: dict[str, list[dict]] = defaultdict(list)
    for row in added:
        if row["split"] == "":
            pending[row["source_file"]].append(row)
    target = int(round(sum(len(v) for v in pending.values()) * args.val_share))
    order = sorted(pending)
    random.Random(args.seed).shuffle(order)
    count = 0
    for group in order:
        split = "val" if count < target else "train"
        for row in pending[group]:
            row["split"] = split
        if split == "val":
            count += len(pending[group])

    rows = base + added
    by_split: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        by_split[row["split"]].add(row["source_file"])
    leak = {
        "train∩test": by_split["train"] & by_split["test"],
        "val∩test": by_split["val"] & by_split["test"],
        "train∩val": by_split["train"] & by_split["val"],
    }
    if any(leak.values()):
        raise SystemExit(f"утечка по записи: {leak}")

    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    print(f"manifest {args.output} rows={len(rows)} final_added={len(added)} dropped={dict(dropped)}")
    for split in ("train", "val", "test", "skip"):
        part = [r for r in rows if r["split"] == split]
        print(split, len(part), dict(Counter(r["label"] for r in part)),
              dict(Counter(r["origin"] for r in part)), "records", len({r["source_file"] for r in part}))
    print("leak", {k: sorted(v) for k, v in leak.items()})


if __name__ == "__main__":
    main()
