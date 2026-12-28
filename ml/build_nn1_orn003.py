"""
ML-011: манифест NN1 field-norm на разметке единой очереди ORN-003.

Исходный манифест ML-009 не меняется. Новый файл:
data/fragments/manifest_nn1_orn003.csv

- окна nes_l1_audit.csv получают label и fragment_type по решению ORN-003;
- добавляются окна очереди из частей ML-005 и практики с меткой bird/no_bird;
- пять unsure в манифест не входят;
- 16 записей практики с несовпавшим звуком исключаются;
- дубли Sound sample и rec72 второй раз не добавляются;
- деление по целым записям; NES-test, Source-test и holdout практики только в test;
- test практики — только окна, прослушанные орнитологом.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]

UNSURE_IDS = {"Q0215", "Q0376", "Q0656", "Q0671", "Q0903"}
MISMATCH_PRAKTIKA = {
    "аист_белый",
    "ворон",
    "грач",
    "журавль_серый",
    "канюк",
    "коростель",
    "кукушка",
    "лысуха",
    "московка",
    "орлан_белохвост",
    "перепел",
    "поползень",
    "пустельга",
    "серый_гусь",
    "снегирь",
    "сорока",
}
SOUND_SAMPLE = {
    "белая_трясогузка": "b_trjaso",
    "беркут": "berkut",
    "большой_пестрый_дятел": "bolshoy_pestr_dyatel",
    "ворон": "voron",
    "журавль_серый": "grus_grus_f",
}
REC72 = {
    "варакушка": "Varakushka",
    "жулан_обыкновенный": "Sorokoput-zhulan",
    "крапивник": "Krapivnik",
    "скворец": "Skvorec",
}
HOLDOUT = {
    "аист_белый",
    "большой_пестрый_дятел",
    "коростель",
    "свиристель",
    "ворон",
    "кукушка",
}
MISMATCH_SOUND_SAMPLE = {SOUND_SAMPLE[name] for name in MISMATCH_PRAKTIKA if name in SOUND_SAMPLE}
POOL_ORIGIN = {
    "rec72_unlabeled": "rec72",
    "hn_human_voice": "sample_hn",
    "sound_sample": "sound_sample",
    "sample_test": "sample_test",
}

MANIFEST_FIELDS = [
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
    "label_source",
    "source_sr",
    "orig_source",
    "label_weight_source",
    "queue_id",
    "audio_path",
]


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_rows(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def heard(row: dict) -> bool:
    return row.get("comment", "").startswith("прослушано орнитологом")


def agent_label(row: dict) -> bool:
    return row.get("comment", "").startswith("повторный разбор агента по спектрограмме")


def weight_source(row: dict) -> str:
    if heard(row):
        return "orn_heard"
    if agent_label(row):
        return "agent_spectrogram"
    raise SystemExit(f"{row.get('queue_id')}: неизвестный источник метки")


def orn_type(label: str, fragment_type: str) -> str:
    if label == "no_bird":
        return ""
    kind = (fragment_type or "").strip()
    if kind not in {"dense", "sparse", "truncated"}:
        raise SystemExit(f"bird без типа: {label!r} {fragment_type!r}")
    return kind


def recording_key(source_file: str, origin: str) -> str:
    if origin == "praktika_zvyagintsev":
        if source_file in SOUND_SAMPLE:
            return f"sound_sample:{SOUND_SAMPLE[source_file]}"
        if source_file in REC72:
            return f"rec72:{REC72[source_file]}"
        return f"praktika:{source_file}"
    if origin == "rec72":
        return f"rec72:{source_file}"
    if origin == "sound_sample":
        return f"sound_sample:{source_file}"
    if origin == "zenodo_nes":
        return f"nes:{source_file}"
    return f"{origin}:{source_file}"


def split_leaks(rows: list[dict]) -> dict[str, list[str]]:
    by_key: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["split"] not in {"train", "val", "test"}:
            continue
        if row["label"] not in {"bird", "no_bird"}:
            continue
        by_key[recording_key(row["source_file"], row["origin"])].add(row["split"])
    mixed = {k: sorted(v) for k, v in by_key.items() if len(v) > 1}
    return mixed


def rec72_splits(rows: list[dict]) -> dict[str, str]:
    found: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["origin"] == "rec72" and row["split"] in {"train", "val", "test"}:
            found[row["source_file"]].add(row["split"])
    out = {}
    for name, values in found.items():
        if len(values) != 1:
            raise SystemExit(f"rec72 {name}: несколько split {sorted(values)}")
        out[name] = values.pop()
    return out


def queue_part(task_source: str) -> str:
    if "ML-005" in task_source:
        return "ML-005"
    if "praktika_zvyagintsev" in task_source:
        return "praktika"
    if task_source.startswith("ORN-002"):
        return "ORN-002"
    if task_source == "ORN-001":
        return "ORN-001"
    return task_source


def ml005_pool(task_source: str) -> str:
    for part in task_source.split(";"):
        if part.startswith("ML-005:"):
            return part.split(":", 1)[1]
    raise SystemExit(f"нет пула ML-005 в {task_source}")


def praktika_name(task_source: str, source_file: str, prak_by_id: dict, fragment_id: str) -> str:
    if fragment_id in prak_by_id:
        return prak_by_id[fragment_id]["source_file"]
    if source_file in SOUND_SAMPLE.values():
        for prak, sample in SOUND_SAMPLE.items():
            if sample == source_file:
                return prak
    if source_file in REC72.values():
        for prak, rec in REC72.items():
            if rec == source_file:
                return prak
    return source_file


def main() -> None:
    ap = argparse.ArgumentParser(description="ML-011: манифест NN1 на разметке ORN-003")
    ap.add_argument("--base", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    ap.add_argument("--audit", type=Path, default=REPO / "data/annotation/nes_l1_audit.csv")
    ap.add_argument("--queue", type=Path, default=REPO / "data/annotation/orn_queue_all.csv")
    ap.add_argument("--praktika", type=Path, default=REPO / "data/fragments/manifest_praktika_zvyagintsev.csv")
    ap.add_argument("--ml005", type=Path, default=REPO / "data/fragments/manifest_l1_ml005_candidates.csv")
    ap.add_argument("--species-map", type=Path, default=REPO / "data/annotation/source_species_map.csv")
    ap.add_argument("--output", type=Path, default=REPO / "data/fragments/manifest_nn1_orn003.csv")
    ap.add_argument("--stats", type=Path, default=REPO / "data/work_tmp/nn1_orn003/manifest_stats.json")
    args = ap.parse_args()

    base = read_rows(args.base)
    audit = read_rows(args.audit)
    queue = read_rows(args.queue)
    praktika = read_rows(args.praktika)
    ml005 = {r["fragment_id"]: r for r in read_rows(args.ml005)}
    species = read_rows(args.species_map)
    cfg = load_window_config()
    window_config = base[0]["window_config"]
    duration_sec = str(cfg["window_length_sec"])

    mismatch_map = {
        r["original_name"]
        for r in species
        if r["source"] == "praktika_zvyagintsev" and "не совпадает" in r["comment"]
    }
    if mismatch_map != MISMATCH_PRAKTIKA:
        raise SystemExit(f"список несовпавших записей разошёлся с пакетом: {sorted(mismatch_map)}")

    prak_by_id = {r["fragment_id"]: r for r in praktika}
    prak_split = {}
    prak_dup = {}
    prak_holdout = {}
    for row in praktika:
        prak_split[row["source_file"]] = row["planned_split"]
        prak_dup[row["source_file"]] = row["duplicate_of"]
        prak_holdout[row["source_file"]] = row["holdout_nn1"]

    rows = []
    for src in base:
        row = {k: src.get(k, "") for k in MANIFEST_FIELDS}
        row["label_weight_source"] = "ml009"
        row["queue_id"] = ""
        row["audio_path"] = ""
        rows.append(row)
    index = {r["fragment_id"]: i for i, r in enumerate(rows)}
    if len(index) != len(rows):
        raise SystemExit("fragment_id в манифесте ML-009 повторяются")

    stats: dict = {
        "base_rows": len(base),
        "audit_windows": len(audit),
        "nes_label_changed": 0,
        "nes_type_changed": 0,
        "nes_bird_to_no_bird": 0,
        "nes_no_bird_to_bird": 0,
        "queue_rows": len(queue),
        "skipped_unsure": [],
        "skipped_mismatch_praktika": 0,
        "skipped_praktika_test_not_heard": 0,
        "skipped_duplicate_praktika": 0,
        "added_ml005": 0,
        "added_praktika": 0,
        "updated_existing_from_queue": 0,
        "duplicate_label_conflicts": 0,
        "duplicate_conflict_ids": [],
        "added_by_weight": Counter(),
        "added_by_split": Counter(),
        "added_by_origin": Counter(),
    }

    rec_split = rec72_splits(base)

    for item in audit:
        fid = item["fragment_id"]
        if fid not in index:
            raise SystemExit(f"окно аудита нет в манифесте ML-009: {fid}")
        row = rows[index[fid]]
        if item["split"] != row["split"]:
            raise SystemExit(f"{fid}: split аудита {item['split']} != {row['split']}")
        label = item["label_orn"].strip()
        if label not in {"bird", "no_bird"}:
            raise SystemExit(f"{fid}: пустой или неизвестный label_orn {label!r}")
        new_type = orn_type(label, item.get("fragment_type_orn", ""))
        if row["label"] != label:
            stats["nes_label_changed"] += 1
            if row["label"] == "bird" and label == "no_bird":
                stats["nes_bird_to_no_bird"] += 1
            elif row["label"] == "no_bird" and label == "bird":
                stats["nes_no_bird_to_bird"] += 1
        if row["fragment_type"] != new_type:
            stats["nes_type_changed"] += 1
        row["label"] = label
        row["fragment_type"] = new_type
        row["label_weight_source"] = "orn_heard"
        row["label_source"] = "orn003_nes_audit"
        qmatch = next((q for q in queue if q["fragment_id"] == fid), None)
        if qmatch:
            row["queue_id"] = qmatch["queue_id"]
            row["audio_path"] = qmatch["audio_path"]

    queue_by_id = {r["fragment_id"]: r for r in queue}

    def apply_queue_to_existing(existing: dict, qrow: dict) -> None:
        label = qrow["label_orn"]
        new_type = orn_type(label, qrow.get("fragment_type_orn", ""))
        if existing["label"] != label:
            stats["duplicate_label_conflicts"] += 1
            stats["duplicate_conflict_ids"].append(qrow["queue_id"])
        existing["label"] = label
        existing["fragment_type"] = new_type
        existing["label_weight_source"] = weight_source(qrow)
        existing["queue_id"] = qrow["queue_id"]
        existing["label_source"] = "orn003_queue"
        existing["audio_path"] = qrow.get("audio_path", existing.get("audio_path", ""))
        if existing["split"] not in {"train", "val", "test"}:
            if existing["origin"] == "rec72" and existing["source_file"] in rec_split:
                existing["split"] = rec_split[existing["source_file"]]
            else:
                raise SystemExit(f"{qrow['queue_id']}: нельзя вернуть skip-окно {existing['fragment_id']} в деление")
        stats["updated_existing_from_queue"] += 1

    added_ids: set[str] = set()

    for qrow in queue:
        qid = qrow["queue_id"]
        label = qrow["label_orn"].strip()
        part = queue_part(qrow["task_source"])
        if qid in UNSURE_IDS or label == "unsure":
            stats["skipped_unsure"].append(qid)
            continue
        if label not in {"bird", "no_bird"}:
            raise SystemExit(f"{qid}: неизвестная метка {label!r}")
        if part in {"ORN-001", "ORN-002"}:
            continue
        if part not in {"ML-005", "praktika"}:
            raise SystemExit(f"{qid}: неожиданная часть очереди {qrow['task_source']}")

        prak_name = praktika_name(qrow["task_source"], qrow["source_file"], prak_by_id, qrow["fragment_id"])
        is_praktika = "praktika_zvyagintsev" in qrow["task_source"] or qrow["fragment_id"] in prak_by_id
        if prak_name in MISMATCH_PRAKTIKA or qrow["source_file"] in MISMATCH_SOUND_SAMPLE:
            stats["skipped_mismatch_praktika"] += 1
            continue

        if qrow["fragment_id"] in index:
            apply_queue_to_existing(rows[index[qrow["fragment_id"]]], qrow)
            continue

        mapped_id = ""
        if qrow["fragment_id"].startswith("praktika_") and prak_name in REC72:
            mapped_id = f"{REC72[prak_name]}__{int(qrow['start_ms']):07d}ms.wav"
        elif qrow["fragment_id"].startswith("praktika_") and prak_name in SOUND_SAMPLE:
            mapped_id = f"{SOUND_SAMPLE[prak_name]}__{int(qrow['start_ms']):07d}ms.wav"
        if mapped_id:
            stats["skipped_duplicate_praktika"] += 1
            if mapped_id in index:
                apply_queue_to_existing(rows[index[mapped_id]], qrow)
                continue
            qrow = dict(qrow)
            qrow["fragment_id"] = mapped_id
            qrow["source_file"] = mapped_id.split("__", 1)[0]
            if mapped_id in ml005:
                qrow["task_source"] = "ML-005:rec72_unlabeled" if prak_name in REC72 else "ML-005:sound_sample"
            # иначе окно добавляется ниже уже под каноническим fragment_id записи

        split = ""
        origin = ""
        source_file = qrow["source_file"]
        rms = ""
        source_sr = ""
        audio_path = qrow["audio_path"]
        start_ms = qrow["start_ms"]

        if mapped_id and mapped_id not in ml005:
            if prak_name in REC72:
                origin = "rec72"
                source_file = REC72[prak_name]
                split = rec_split[source_file]
            else:
                origin = "sound_sample"
                source_file = SOUND_SAMPLE[prak_name]
                split = "test"
            start_ms = qrow["start_ms"]
            audio_path = qrow["audio_path"]
            part = "ML-005"
        elif part == "ML-005" or "ML-005" in qrow["task_source"]:
            pool = ml005_pool(qrow["task_source"])
            cand = ml005.get(qrow["fragment_id"])
            if cand is None:
                raise SystemExit(f"{qid}: нет кандидата ML-005 {qrow['fragment_id']}")
            origin = POOL_ORIGIN[pool]
            source_file = cand["source_file"]
            rms = cand["rms"]
            source_sr = cand["source_sr"]
            start_ms = cand["start_ms"]
            if origin == "rec72":
                if source_file not in rec_split:
                    raise SystemExit(f"{qid}: запись rec72 {source_file} нет в манифесте ML-009")
                split = rec_split[source_file]
            else:
                split = cand["planned_split"]
        else:
            origin = "praktika_zvyagintsev"
            meta = prak_by_id.get(qrow["fragment_id"])
            source_file = prak_name
            if meta:
                split = meta["planned_split"]
                rms = meta["rms"]
                source_sr = meta["source_sr"]
                start_ms = meta["start_ms"]
                audio_path = meta["audio_path"]
            else:
                split = prak_split.get(source_file, qrow["planned_split"])
                source_sr = ""
            if prak_holdout.get(source_file) == "yes" or source_file in HOLDOUT:
                split = "test"

        praktika_test = is_praktika and (
            prak_holdout.get(prak_name) == "yes"
            or prak_name in HOLDOUT
            or prak_split.get(prak_name) == "test"
            or split == "test" and origin == "praktika_zvyagintsev"
        )
        if praktika_test:
            split = "test"
            if not heard(qrow):
                stats["skipped_praktika_test_not_heard"] += 1
                continue

        if split not in {"train", "val", "test"}:
            raise SystemExit(f"{qid}: плохой split {split!r}")

        new_row = {
            "fragment_id": qrow["fragment_id"],
            "source_file": source_file,
            "start_ms": start_ms,
            "duration_sec": duration_sec,
            "rms": rms,
            "label": label,
            "fragment_type": orn_type(label, qrow.get("fragment_type_orn", "")),
            "split": split,
            "window_config": window_config,
            "origin": origin,
            "label_source": "orn003_queue",
            "source_sr": source_sr,
            "orig_source": source_file,
            "label_weight_source": weight_source(qrow),
            "queue_id": qid,
            "audio_path": audio_path,
        }
        if new_row["fragment_id"] in added_ids:
            raise SystemExit(f"повтор fragment_id {new_row['fragment_id']}")
        rows.append(new_row)
        added_ids.add(new_row["fragment_id"])
        index[new_row["fragment_id"]] = len(rows) - 1
        stats["added_by_weight"][new_row["label_weight_source"]] += 1
        stats["added_by_split"][split] += 1
        stats["added_by_origin"][origin] += 1
        if origin == "praktika_zvyagintsev":
            stats["added_praktika"] += 1
        else:
            stats["added_ml005"] += 1

    # NES-test и Source-test записи не должны оказаться в train/val
    nes_test_recs = {r["source_file"] for r in base if r["origin"] == "zenodo_nes" and r["split"] == "test"}
    source_test_recs = {
        r["source_file"]
        for r in base
        if r["origin"] in {"rec72", "sample_hn"} and r["split"] == "test"
    }
    for row in rows:
        if row["origin"] == "zenodo_nes" and row["source_file"] in nes_test_recs and row["split"] != "test":
            raise SystemExit(f"NES-test запись попала не в test: {row['fragment_id']}")
        if row["origin"] in {"rec72", "sample_hn"} and row["source_file"] in source_test_recs and row["split"] != "test":
            raise SystemExit(f"Source-test запись попала не в test: {row['fragment_id']}")
        if row["origin"] == "praktika_zvyagintsev" and row["source_file"] in HOLDOUT and row["split"] != "test":
            raise SystemExit(f"holdout практики не в test: {row['fragment_id']}")

    mixed = split_leaks(rows)
    if mixed:
        raise SystemExit(f"окна одной записи в разных split: {mixed}")

    labels = Counter(r["label"] for r in rows)
    if any(r["label"] == "unsure" and r["queue_id"] for r in rows):
        raise SystemExit("unsure очереди попал в манифест")
    if any(r["source_file"] in MISMATCH_PRAKTIKA and r["origin"] == "praktika_zvyagintsev" for r in rows):
        raise SystemExit("в манифесте остались записи практики с несовпавшим звуком")
    if any(r["source_file"] in MISMATCH_SOUND_SAMPLE for r in rows):
        raise SystemExit("в манифесте остались дубли Sound sample записей с несовпавшим звуком")
    for qid in UNSURE_IDS:
        if any(r["queue_id"] == qid for r in rows):
            raise SystemExit(f"{qid} попал в манифест")

    stats["added_by_weight"] = dict(stats["added_by_weight"])
    stats["added_by_split"] = dict(stats["added_by_split"])
    stats["added_by_origin"] = dict(stats["added_by_origin"])
    stats["rows"] = len(rows)
    stats["labels"] = dict(labels)
    stats["weight_source"] = dict(Counter(r["label_weight_source"] for r in rows))
    stats["split_leaks"] = mixed
    stats["skipped_unsure"] = sorted(set(stats["skipped_unsure"]))
    stats["by_origin_split_label"] = {}
    grouped: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        if row["label"] not in {"bird", "no_bird"}:
            continue
        grouped[f"{row['origin']}|{row['split']}"][row["label"]] += 1
    stats["by_origin_split_label"] = {k: dict(v) for k, v in sorted(grouped.items())}

    write_rows(args.output, rows, MANIFEST_FIELDS)
    args.stats.parent.mkdir(parents=True, exist_ok=True)
    args.stats.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
