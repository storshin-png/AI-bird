"""
ML-009: манифест field-norm с метками орнитолога.

Берёт data/fragments/manifest_nn1_nes_fieldnorm.csv и для окон из
data/annotation/nes_l1_audit.csv с заполненным label_orn ставит label и
fragment_type по решению ORN. Окна с пустым label_orn не меняются.
Split не меняется: записи NES-test остаются только в test.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def read_rows(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def source_overlap(rows: list[dict]) -> dict:
    nes = [r for r in rows if r["origin"] == "zenodo_nes"]
    by = {s: {r["source_file"] for r in nes if r["split"] == s} for s in ("train", "val", "test")}
    return {
        "train_val": len(by["train"] & by["val"]),
        "train_test": len(by["train"] & by["test"]),
        "val_test": len(by["val"] & by["test"]),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Манифест NN1 field-norm с метками ORN")
    ap.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm.csv")
    ap.add_argument("--audit", type=Path, default=REPO / "data/annotation/nes_l1_audit.csv")
    ap.add_argument("--output", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    ap.add_argument("--stats", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/label_changes.json")
    args = ap.parse_args()

    fields, rows = read_rows(args.manifest)
    _, audit = read_rows(args.audit)
    index = {r["fragment_id"]: i for i, r in enumerate(rows)}
    if len(index) != len(rows):
        raise SystemExit("fragment_id в манифесте повторяются")

    split_before = [r["split"] for r in rows]
    stats: dict = {
        "audit_windows": len(audit),
        "orn_filled": 0,
        "orn_empty_untouched": 0,
        "label_bird_to_no_bird": 0,
        "label_no_bird_to_bird": 0,
        "label_unchanged": 0,
        "fragment_type_changed": 0,
        "fragment_type_changed_same_bird_label": 0,
        "by_split": {},
    }
    by_split: dict[str, Counter] = {}
    missing = []
    for a in audit:
        fid = a["fragment_id"]
        if fid not in index:
            missing.append(fid)
            continue
        row = rows[index[fid]]
        if a["split"] != row["split"]:
            raise SystemExit(f"{fid}: split в аудите {a['split']} != {row['split']} в манифесте")
        orn = a["label_orn"].strip()
        if not orn:
            stats["orn_empty_untouched"] += 1
            continue
        if orn not in ("bird", "no_bird"):
            raise SystemExit(f"{fid}: неизвестный label_orn {orn!r}")
        orn_type = a["fragment_type_orn"].strip()
        if orn == "bird" and orn_type not in ("dense", "sparse", "truncated"):
            raise SystemExit(f"{fid}: bird без типа ORN")
        if orn == "no_bird":
            orn_type = ""

        stats["orn_filled"] += 1
        c = by_split.setdefault(row["split"], Counter())
        old_label, old_type = row["label"], row["fragment_type"]
        if old_label == "bird" and orn == "no_bird":
            stats["label_bird_to_no_bird"] += 1
            c["bird_to_no_bird"] += 1
        elif old_label == "no_bird" and orn == "bird":
            stats["label_no_bird_to_bird"] += 1
            c["no_bird_to_bird"] += 1
        else:
            stats["label_unchanged"] += 1
            c["label_unchanged"] += 1
        if old_type != orn_type:
            stats["fragment_type_changed"] += 1
            c["fragment_type_changed"] += 1
            if old_label == "bird" and orn == "bird":
                stats["fragment_type_changed_same_bird_label"] += 1
        row["label"] = orn
        row["fragment_type"] = orn_type

    if missing:
        raise SystemExit(f"окна аудита отсутствуют в манифесте: {missing[:5]}")
    if [r["split"] for r in rows] != split_before:
        raise SystemExit("split изменился")

    stats["by_split"] = {k: dict(v) for k, v in sorted(by_split.items())}
    stats["nes_source_file_overlap"] = source_overlap(rows)
    if any(stats["nes_source_file_overlap"].values()):
        raise SystemExit(f"утечка source_file: {stats['nes_source_file_overlap']}")
    nes = [r for r in rows if r["origin"] == "zenodo_nes"]
    stats["nes_label_counts"] = {
        s: dict(Counter(r["label"] for r in nes if r["split"] == s)) for s in ("train", "val", "test")
    }
    stats["rows"] = len(rows)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    args.stats.parent.mkdir(parents=True, exist_ok=True)
    args.stats.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
