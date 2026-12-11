"""
ML-005: манифест NN1 со сплитом по исходной записи.

Colab и Bird_practic (Label Studio) — одни и те же 72 записи. Ключ окна —
исходная запись (`original_name` из Source/Sample/index.csv) + start_ms.
Метка Label Studio выше Colab; расхождения bird/no_bird уходят в
conflicts_colab_ls.csv и в обучение не идут.

Окна заново вырезаются из сырья на sample_rate из config/window_config.yaml.
Чужие фрагменты 22.05 кГц и их npy не используются.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

from cut_fragments import load_audio
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "Source" / "Sample"

# Тест: записи из 72 целиком — с обоими классами и разные шумы.
TEST_RECORDS_72 = {
    "dolphins_underwater_song_clicks_noise_caribbean_mexico",
    "Zjablik",
    "Rechnoi_sverchok",
    "robin-bird-song",
    "Moskovka",
    "Bormotushka",
    "loon",
    "Malaja_muholovka",
    "Лесоповал_ бензопила, распиловка бревна на части",
    "chelovek-nervnichaet-ego-serdce-bystro-betsya(zvukovmir.com)",
    "plavanie-v-basseyne-na-otkrytom-vozduhe(zvukovmir.com)",
    "Звук ветра в природе пустыня степь",
}

# Hard negatives корня Sample (ML-004): train и holdout.
HN_TRAIN = {
    "forest-stream-3d-surround-sound",
    "Звук цикад ночью в лесу",
    "Звук сверчка в лесу темной ночью",
    "Две такие пчелы летают в саду",
    "Мотоцикл не хочет заводиться",
}
HN_TEST = {
    "forest-stream",
    "wind-noise-in-the-forest-forest-wind-sways-the-trees",
    "Мотоцикл проезжает мимо по дороге",
    "crackling-sonorous-forest",
}

HN_TYPE = {
    "forest-stream-3d-surround-sound": "hn_stream",
    "forest-stream": "hn_stream",
    "wind-noise-in-the-forest-forest-wind-sways-the-trees": "hn_wind",
    "Звук цикад ночью в лесу": "hn_cicada",
    "Звук сверчка в лесу темной ночью": "hn_cricket",
    "Две такие пчелы летают в саду": "hn_bee",
    "Мотоцикл не хочет заводиться": "hn_motorcycle",
    "Мотоцикл проезжает мимо по дороге": "hn_motorcycle",
    "crackling-sonorous-forest": "hn_crack",
}

FIELDS = [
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
]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    parser = argparse.ArgumentParser(description="NN1: сплит по исходной записи (ML-005)")
    parser.add_argument("--sample-root", type=Path, default=SAMPLE)
    parser.add_argument(
        "--colab-manifest",
        type=Path,
        default=REPO / "data" / "fragments" / "colab_labeled_500" / "manifest.csv",
    )
    parser.add_argument(
        "--ls-csv", type=Path, default=REPO / "Source" / "Bird_practic" / "final_dataset.csv"
    )
    parser.add_argument(
        "--bap-manifest",
        type=Path,
        default=REPO
        / "Source"
        / "Bird_project"
        / "BirdAudioProject_for_review"
        / "data"
        / "manifest_all_44100_128_split.csv",
    )
    parser.add_argument("--wav-dir", type=Path, default=REPO / "data" / "work_tmp" / "nn1_rs" / "wav")
    parser.add_argument(
        "--output", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_recording_split.csv"
    )
    parser.add_argument(
        "--conflicts", type=Path, default=REPO / "data" / "fragments" / "conflicts_colab_ls.csv"
    )
    parser.add_argument("--val-share", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    cfg = load_window_config()
    sr = cfg["sample_rate"]
    win = int(round(cfg["window_length_sec"] * sr))
    window_json = json.dumps(cfg, ensure_ascii=False)

    index = read_csv(args.sample_root / "index.csv")
    raw_72: dict[str, Path] = {}
    field_to_rec: dict[str, str] = {}
    raw_other: dict[str, Path] = {}
    for row in index:
        path = args.sample_root / row["path"].replace("\\", "/")
        rec = Path(row["original_name"]).stem
        if row["project"].startswith("Bird_practic"):
            raw_72[rec] = path
            field_to_rec[path.stem] = rec
        else:
            raw_other[rec] = path

    # --- 72 записи: Colab + Label Studio ---
    colab: dict[tuple[str, int], str] = {}
    for row in read_csv(args.colab_manifest):
        colab[(Path(row["source_file"]).stem, int(row["start_ms"]))] = row["label"].strip()

    ls: dict[tuple[str, int], tuple[str, str]] = {}
    ls_dup_conflict: set[tuple[str, int]] = set()
    for row in read_csv(args.ls_csv):
        key = (field_to_rec[Path(row["source_file"]).stem], int(row["start_ms"]))
        value = (row["label"].strip(), (row.get("fragment_type") or "").strip())
        if key in ls and ls[key][0] != value[0]:
            ls_dup_conflict.add(key)
        ls[key] = value

    unknown = {rec for rec, _ in list(colab) + list(ls) if rec not in raw_72}
    if unknown:
        raise SystemExit(f"записи без сырья в index.csv: {sorted(unknown)}")

    conflicts = []
    items: list[dict] = []
    for key in sorted(set(colab) | set(ls)):
        rec, start = key
        c_label = colab.get(key, "")
        l_label, l_type = ls.get(key, ("", ""))
        is_conflict = key in ls_dup_conflict or (
            c_label in {"bird", "no_bird"} and l_label in {"bird", "no_bird"} and c_label != l_label
        )
        if is_conflict:
            conflicts.append(
                {"record": rec, "start_ms": start, "label_colab": c_label, "label_bird_practic": l_label}
            )
            continue
        if l_label in {"bird", "no_bird"}:
            label, ftype, source = l_label, l_type if l_label == "bird" else "", "ls"
        elif c_label in {"bird", "no_bird"}:
            label, ftype, source = c_label, "", "colab"
        else:
            label, ftype, source = "unsure", "", "colab"
        items.append(
            {"record": rec, "start_ms": start, "label": label, "fragment_type": ftype,
             "origin": "rec72", "label_source": source, "raw": raw_72[rec]}
        )

    # --- BirdAudioProject ---
    for row in read_csv(args.bap_manifest):
        rec = Path(row["source_file"]).stem
        if rec not in raw_other:
            raise SystemExit(f"BirdAudioProject: нет сырья для {rec}")
        items.append(
            {"record": rec, "start_ms": int(float(row["start_ms"])), "label": row["label_l1"].strip(),
             "fragment_type": (row.get("fragment_type") or "").strip() if row["label_l1"] == "bird" else "",
             "origin": "bap", "label_source": "bap_ls", "raw": raw_other[rec]}
        )

    # --- Hard negatives корня Sample: окна 2.5 с без перекрытия ---
    hn_records = sorted(HN_TRAIN | HN_TEST)
    for rec in hn_records:
        if rec not in raw_other:
            raise SystemExit(f"HN: нет сырья для {rec}")

    # --- Нарезка из сырья ---
    args.wav_dir.mkdir(parents=True, exist_ok=True)
    by_raw: dict[Path, list[dict]] = defaultdict(list)
    for item in items:
        by_raw[item["raw"]].append(item)

    rows: list[dict] = []
    source_sr: dict[str, int] = {}
    dropped_short = Counter()

    def emit(item: dict, audio: np.ndarray, rec_sr: int) -> None:
        begin = int(round(item["start_ms"] / 1000 * sr))
        frag = audio[begin : begin + win]
        if len(frag) < win:
            dropped_short[item["origin"]] += 1
            return
        fid = f"{item['record']}__{item['start_ms']:07d}ms.wav"
        sf.write(args.wav_dir / fid, frag, sr, subtype="PCM_16")
        rms = float(np.sqrt(np.mean(np.asarray(frag, dtype=np.float64) ** 2)))
        rows.append(
            {
                "fragment_id": fid,
                "source_file": item["record"],
                "start_ms": item["start_ms"],
                "duration_sec": cfg["window_length_sec"],
                "rms": round(rms, 6),
                "label": item["label"],
                "fragment_type": item["fragment_type"],
                "split": "",
                "window_config": window_json,
                "origin": item["origin"],
                "label_source": item["label_source"],
                "source_sr": rec_sr,
            }
        )

    for raw, group in sorted(by_raw.items(), key=lambda kv: str(kv[0])):
        rec_sr = sf.info(str(raw)).samplerate
        audio = load_audio(str(raw), sr, mix_channels=True)
        source_sr[group[0]["record"]] = rec_sr
        for item in group:
            emit(item, audio, rec_sr)

    for rec in hn_records:
        raw = raw_other[rec]
        rec_sr = sf.info(str(raw)).samplerate
        audio = load_audio(str(raw), sr, mix_channels=True)
        source_sr[rec] = rec_sr
        step = win
        for begin in range(0, len(audio) - win + 1, step):
            frag = audio[begin : begin + win]
            if float(np.sqrt(np.mean(np.asarray(frag, dtype=np.float64) ** 2))) < 1e-4:
                continue
            emit(
                {"record": rec, "start_ms": int(round(begin / sr * 1000)), "label": "no_bird",
                 "fragment_type": HN_TYPE[rec], "origin": "sample_hn", "label_source": "file_name"},
                audio,
                rec_sr,
            )

    # --- Сплит по записи ---
    for row in rows:
        rec = row["source_file"]
        if row["label"] not in {"bird", "no_bird"}:
            row["split"] = "skip"
        elif row["origin"] == "sample_hn":
            row["split"] = "train" if rec in HN_TRAIN else "test"
        elif row["origin"] == "rec72" and rec in TEST_RECORDS_72:
            row["split"] = "test"

    pending: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["split"] == "":
            pending[row["source_file"]].append(row)
    usable = sum(len(v) for v in pending.values())
    target_val = int(round(usable * args.val_share))
    order = sorted(pending)
    random.Random(args.seed).shuffle(order)
    val_count = 0
    for rec in order:
        split = "val" if val_count < target_val else "train"
        for row in pending[rec]:
            row["split"] = split
        if split == "val":
            val_count += len(pending[rec])

    records_by_split: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        records_by_split[row["split"]].add(row["source_file"])
    leak = {
        "train∩test": records_by_split["train"] & records_by_split["test"],
        "val∩test": records_by_split["val"] & records_by_split["test"],
        "train∩val": records_by_split["train"] & records_by_split["val"],
    }
    if any(leak.values()):
        raise SystemExit(f"утечка по записи: {leak}")

    keys = Counter((row["source_file"], row["start_ms"]) for row in rows)
    dups = [k for k, n in keys.items() if n > 1]
    if dups:
        raise SystemExit(f"дубли окон запись+start_ms: {dups[:5]}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    with args.conflicts.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["record", "start_ms", "label_colab", "label_bird_practic"]
        )
        writer.writeheader()
        writer.writerows(conflicts)

    print(f"manifest {args.output} rows={len(rows)}")
    print(f"conflicts {args.conflicts} rows={len(conflicts)}")
    print("dropped (окно за концом записи)", dict(dropped_short))
    print("origin", dict(Counter(r["origin"] for r in rows)))
    print("label_source", dict(Counter(r["label_source"] for r in rows)))
    for split in ("train", "val", "test", "skip"):
        part = [r for r in rows if r["split"] == split]
        print(
            split, len(part),
            "labels", dict(Counter(r["label"] for r in part)),
            "origins", dict(Counter(r["origin"] for r in part)),
            "records", len({r["source_file"] for r in part}),
        )
    print("source_sr по записям", dict(Counter(source_sr.values())))
    print("не 44.1 кГц:", sorted(rec for rec, value in source_sr.items() if value != sr))
    print("leak", {k: sorted(v) for k, v in leak.items()})


if __name__ == "__main__":
    main()
