"""
ML-010: нарезка записей практики Звягинцева и единая очередь для орнитолога.

Окна 2.5 с берутся из config/window_config.yaml. Шаг нарезки равен длине окна:
соседние окна не перекрываются. Тихие окна сохраняются, потому что окна
с нулевой энергией входят в очередь орнитолога.

Метка автора по имени файла записывается в author_label как предварительная.
Колонка label, проверенная метка L1, остаётся пустой.
Обучение NN1 этот скрипт не выполняет.

Аудио и спектрограммы пишутся в локальный каталог data/work_tmp/ и в git не входят.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cut_fragments import load_audio  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]

ORIGIN = "praktika_zvyagintsev"
LICENSE = "Open Source: решение CEO 2026-12-21, записи практики Звягинцева взяты из интернета с открытой лицензией"
LOW_ENERGY = 0.01
SAMPLE_PER_RECORDING = 2

# Побайтные совпадения с Sound sample и совпадения с записями rec72.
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

MANIFEST_FIELDS = [
    "fragment_id", "source_file", "start_ms", "duration_sec", "rms",
    "label", "fragment_type", "planned_split", "origin",
    "author_label", "author_label_status", "species_weak",
    "source_sr", "resampled_to_sr", "band_above_11khz", "channels",
    "recording_key", "duplicate_of", "holdout_nn1",
    "license", "audio_path", "window_config",
]

QUEUE_FIELDS = [
    "queue_id", "task_source", "fragment_id", "source_file", "audio_path",
    "start_ms", "source_label", "planned_split",
    "label_orn", "fragment_type_orn", "species_orn", "comment",
]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


PATH_ROOTS = [REPO]


def rel(path: Path) -> str:
    """Путь относительно корня репозитория, где лежит локальное аудио."""
    resolved = path.resolve()
    for root in PATH_ROOTS:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return resolved.as_posix()


def rms_of(fragment: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.asarray(fragment, dtype=np.float64) ** 2)))


def recording_key(stem: str) -> tuple[str, str]:
    if stem in SOUND_SAMPLE:
        return f"sound_sample:{SOUND_SAMPLE[stem]}", f"Sound sample/{SOUND_SAMPLE[stem]}.mp3"
    if stem in REC72:
        return f"rec72:{REC72[stem]}", f"rec72:{REC72[stem]}"
    return f"{ORIGIN}:{stem}", ""


def existing_rec72_splits(manifest: Path) -> dict[str, str]:
    splits: dict[str, set[str]] = defaultdict(set)
    for row in read_csv(manifest):
        if row.get("origin") == "rec72" and row["source_file"] in REC72.values():
            if row["split"] in {"train", "val", "test"}:
                splits[row["source_file"]].add(row["split"])
    result = {}
    for name, values in splits.items():
        if len(values) != 1:
            raise SystemExit(f"у записи rec72 {name} несколько split: {sorted(values)}")
        result[name] = values.pop()
    return result


def planned_split(stem: str, rec72_splits: dict[str, str], val_names: set[str]) -> str:
    if stem in SOUND_SAMPLE or stem in HOLDOUT:
        return "test"
    if stem in REC72:
        return rec72_splits[REC72[stem]]
    if stem in val_names:
        return "val"
    return "train"


def choose_val(stems: list[str]) -> set[str]:
    """Каждая шестая из оставшихся записей, по порядку имени, идёт в val."""
    free = sorted(
        s for s in stems
        if s not in SOUND_SAMPLE and s not in REC72 and s not in HOLDOUT
    )
    return {s for i, s in enumerate(free) if i % 6 == 5}


def cut_recordings(args, cfg: dict) -> tuple[list[dict], dict[str, np.ndarray], list[dict]]:
    sr = int(cfg["sample_rate"])
    win = int(round(float(cfg["window_length_sec"]) * sr))
    hop = win  # без перекрытия
    window_json = json.dumps(cfg, ensure_ascii=False)

    files = sorted(p for p in args.raw.iterdir() if p.suffix.lower() == ".mp3")
    if len(files) != 55:
        raise SystemExit(f"ожидалось 55 MP3 в {args.raw}, найдено {len(files)}")

    sound_hashes = {}
    if args.sound_sample.exists():
        for p in args.sound_sample.iterdir():
            if p.suffix.lower() in {".mp3", ".wav"}:
                sound_hashes[md5(p)] = p.name
    for stem, known in SOUND_SAMPLE.items():
        src = args.raw / f"{stem}.mp3"
        target = args.sound_sample / f"{known}.mp3"
        if not target.exists() or md5(src) != md5(target):
            raise SystemExit(f"{src.name} не совпадает побайтно с Sound sample/{known}.mp3")

    rec72_splits = existing_rec72_splits(args.nn1_manifest)
    val_names = choose_val([p.stem for p in files])

    args.wav_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    audio_by_stem: dict[str, np.ndarray] = {}
    file_info: list[dict] = []

    for path in files:
        stem = path.stem
        info = sf.info(str(path))
        audio = np.asarray(load_audio(str(path), sr, mix_channels=True), dtype=np.float32)
        if audio.ndim != 1:
            raise SystemExit(f"{path.name}: ожидалось моно после сведения каналов")
        audio_by_stem[stem] = audio
        key, duplicate_of = recording_key(stem)
        author_label = "no_bird" if stem.startswith("noise_") else "bird"
        species = "" if stem.startswith("noise_") else stem.replace("_", " ")
        split = planned_split(stem, rec72_splits, val_names)
        band = "empty" if info.samplerate == 22050 else "present"
        file_info.append({
            "source_file": stem,
            "source_sr": info.samplerate,
            "channels": info.channels,
            "duration_sec": round(info.duration, 3),
            "planned_split": split,
            "recording_key": key,
            "duplicate_of": duplicate_of,
            "md5": md5(path),
            "byte_match_sound_sample": sound_hashes.get(md5(path), ""),
        })

        idx = 0
        for begin in range(0, len(audio) - win + 1, hop):
            fragment = audio[begin : begin + win]
            start_ms = int(round(begin / sr * 1000))
            fid = f"praktika_{stem}__{start_ms:07d}ms.wav"
            wav_path = args.wav_dir / fid
            sf.write(wav_path, fragment, sr, subtype="PCM_16")
            rows.append({
                "fragment_id": fid,
                "source_file": stem,
                "start_ms": start_ms,
                "duration_sec": cfg["window_length_sec"],
                "rms": round(rms_of(fragment), 6),
                "label": "",
                "fragment_type": "",
                "planned_split": split,
                "origin": ORIGIN,
                "author_label": author_label,
                "author_label_status": "preliminary_by_filename",
                "species_weak": species,
                "source_sr": info.samplerate,
                "resampled_to_sr": sr,
                "band_above_11khz": band,
                "channels": info.channels,
                "recording_key": key,
                "duplicate_of": duplicate_of,
                "holdout_nn1": "yes" if stem in HOLDOUT else "no",
                "license": LICENSE,
                "audio_path": rel(wav_path),
                "window_config": window_json,
                "_grid": "nonoverlap",
            })
            idx += 1
    return rows, audio_by_stem, file_info


def author_zero_windows(args, cfg, audio_by_stem, rows) -> list[dict]:
    """Окна автора с нулевой энергией, которых нет на сетке без перекрытия."""
    sr = int(cfg["sample_rate"])
    win = int(round(float(cfg["window_length_sec"]) * sr))
    present = {(r["source_file"], int(r["start_ms"])) for r in rows}
    by_key = {r["source_file"]: r for r in rows}
    extra = []
    for item in read_csv(args.author_dataset):
        if float(item["energy"]) != 0.0:
            continue
        stem = Path(item["origin"]).stem
        start_ms = int(item["start_ms"])
        if (stem, start_ms) in present:
            continue
        audio = audio_by_stem[stem]
        begin = int(round(start_ms / 1000 * sr))
        fragment = audio[begin : begin + win]
        if len(fragment) != win:
            raise SystemExit(f"окно автора {item['piece_id']} выходит за конец записи")
        fid = f"praktika_{stem}__{start_ms:07d}ms.wav"
        wav_path = args.wav_dir / fid
        sf.write(wav_path, fragment, sr, subtype="PCM_16")
        base = dict(by_key[stem])
        base.update({
            "fragment_id": fid,
            "start_ms": start_ms,
            "rms": round(rms_of(fragment), 6),
            "audio_path": rel(wav_path),
            "author_label": item["class"],
            "_grid": "author_zero_energy",
        })
        extra.append(base)
    return extra


def spectrograms(args) -> None:
    cmd = [
        sys.executable,
        str(REPO / "ml" / "generate_spectrograms.py"),
        "--input", str(args.wav_dir),
        "--output", str(args.spec_dir),
        "--manifest", str(args.manifest),
        "--window-config", str(args.window_config),
        "--mix-channels",
    ]
    subprocess.run(cmd, check=True, cwd=REPO / "ml")


def nes_selected(row: dict) -> str:
    if not row["label_orn"].strip():
        return "ORN-002:empty_label_orn"
    comment = row["comment"].lower()
    if "borderline" in comment or "truncated спорно" in comment or "сомнительный truncated" in comment:
        return "ORN-002:borderline_or_truncated_disputed"
    return ""


def conflict_split(record: str, manifest_rows: list[dict], test_records: set[str]) -> str:
    found = {
        r["split"] for r in manifest_rows
        if r.get("origin") == "rec72" and r["source_file"] == record and r["split"] in {"train", "val", "test"}
    }
    if len(found) == 1:
        return found.pop()
    if record in test_records:
        return "test"
    return "train"


def build_queue(args, praktika_rows: list[dict], extra_zero: list[dict]) -> tuple[list[dict], dict]:
    entries: dict[tuple[str, int], dict] = {}
    source_counts: Counter = Counter()
    merged = 0

    def add(key, source, row):
        nonlocal merged
        source_counts[source.split(":")[0]] += 1
        if key in entries:
            prev = entries[key]
            sources = prev["task_source"].split(";")
            if source not in sources:
                sources.append(source)
            prev["task_source"] = ";".join(sources)
            if row["source_label"] and row["source_label"] not in prev["source_label"]:
                prev["source_label"] = "; ".join(x for x in (prev["source_label"], row["source_label"]) if x)
            merged += 1
            return
        entries[key] = {
            "task_source": source,
            "fragment_id": row["fragment_id"],
            "source_file": row["source_file"],
            "audio_path": row["audio_path"],
            "start_ms": row["start_ms"],
            "source_label": row["source_label"],
            "planned_split": row["planned_split"],
            "label_orn": "",
            "fragment_type_orn": "",
            "species_orn": "",
            "comment": "",
            "_order": len(entries),
        }

    manifest_rows = read_csv(args.nn1_manifest)
    sys.path.insert(0, str(REPO / "ml"))
    from build_nn1_recording_split import TEST_RECORDS_72  # noqa: E402

    colab = {
        (Path(r["source_file"]).stem, int(float(r["start_ms"]))): r
        for r in read_csv(args.colab_manifest)
    }
    for row in read_csv(args.conflicts):
        start = int(row["start_ms"])
        hit = colab.get((row["record"], start))
        if hit is None:
            raise SystemExit(f"нет аудио конфликта {row['record']} {start}")
        audio = args.colab_manifest.parent / hit["path"]
        add(
            (f"rec72:{row['record']}", start),
            "ORN-001",
            {
                "fragment_id": hit["fragment_id"],
                "source_file": row["record"],
                "audio_path": rel(audio),
                "start_ms": start,
                "source_label": f"colab={row['label_colab']}; bird_practic={row['label_bird_practic']}",
                "planned_split": conflict_split(row["record"], manifest_rows, TEST_RECORDS_72),
            },
        )

    for row in read_csv(args.nes_audit):
        reason = nes_selected(row)
        if not reason:
            continue
        wav = args.nes_wav / row["fragment_id"]
        if not wav.exists():
            wav = args.nes_wav_alt / row["fragment_id"]
        if not wav.exists():
            raise SystemExit(f"нет аудио NES {row['fragment_id']}")
        add(
            (f"zenodo_nes:{row['source_file']}", int(row["start_ms"])),
            reason,
            {
                "fragment_id": row["fragment_id"],
                "source_file": row["source_file"],
                "audio_path": rel(wav),
                "start_ms": int(row["start_ms"]),
                "source_label": (
                    f"label={row['label']}; fragment_type={row['fragment_type']}; "
                    f"label_orn_audit={row['label_orn']}; fragment_type_orn_audit={row['fragment_type_orn']}; "
                    f"comment_audit={row['comment']}"
                ),
                "planned_split": row["split"],
            },
        )

    for row in read_csv(args.ml005):
        source_file = row["source_file"]
        if row["queue_pool"] == "sound_sample":
            key_rec = f"sound_sample:{source_file}"
        elif row["queue_pool"] in {"rec72_unlabeled", "hn_human_voice"}:
            key_rec = f"rec72:{source_file}"
        else:
            key_rec = f"{row['queue_pool']}:{source_file}"
        add(
            (key_rec, int(row["start_ms"])),
            f"ML-005:{row['queue_pool']}",
            {
                "fragment_id": row["fragment_id"],
                "source_file": source_file,
                "audio_path": rel(args.ml005_wav / row["fragment_id"]),
                "start_ms": int(row["start_ms"]),
                "source_label": row["label"],
                "planned_split": row["planned_split"],
            },
        )

    selected: list[tuple[str, dict]] = []
    chosen_ids: set[str] = set()
    by_recording: dict[str, list[dict]] = defaultdict(list)
    for row in praktika_rows:
        by_recording[row["source_file"]].append(row)
        if row["author_label"] == "bird" and float(row["rms"]) < LOW_ENERGY:
            selected.append(("praktika_zvyagintsev:bird_low_energy", row))
            chosen_ids.add(row["fragment_id"])
        elif row["author_label"] == "no_bird" and float(row["rms"]) == 0.0:
            selected.append(("praktika_zvyagintsev:noise_zero_energy", row))
            chosen_ids.add(row["fragment_id"])

    for row in extra_zero:
        tag = (
            "praktika_zvyagintsev:bird_zero_energy"
            if row["author_label"] == "bird"
            else "praktika_zvyagintsev:noise_zero_energy"
        )
        selected.append((tag, row))
        chosen_ids.add(row["fragment_id"])

    for stem in sorted(by_recording):
        rest = [r for r in sorted(by_recording[stem], key=lambda x: int(x["start_ms"])) if r["fragment_id"] not in chosen_ids]
        if not rest:
            continue
        k = min(SAMPLE_PER_RECORDING, len(rest))
        positions = sorted({int(round(i * (len(rest) - 1) / max(1, k - 1))) for i in range(k)})
        for pos in positions:
            selected.append(("praktika_zvyagintsev:sample", rest[pos]))
            chosen_ids.add(rest[pos]["fragment_id"])

    for source, row in selected:
        key, _ = recording_key(row["source_file"])
        add(
            (key, int(row["start_ms"])),
            source,
            {
                "fragment_id": row["fragment_id"],
                "source_file": row["source_file"],
                "audio_path": row["audio_path"],
                "start_ms": int(row["start_ms"]),
                "source_label": f"author_preliminary={row['author_label']}; rms={row['rms']}",
                "planned_split": row["planned_split"],
            },
        )

    queue = sorted(entries.values(), key=lambda r: r["_order"])
    for i, row in enumerate(queue, start=1):
        row["queue_id"] = f"Q{i:04d}"
        row.pop("_order", None)

    stats = {
        "source_rows_before_dedup": dict(source_counts),
        "merged_duplicates": merged,
        "rows": len(queue),
        "extra_zero_windows": len(extra_zero),
    }
    return queue, stats


def main() -> None:
    parser = argparse.ArgumentParser(description="ML-010: практика Звягинцева и единая очередь")
    parser.add_argument("--source-root", type=Path, default=REPO)
    parser.add_argument("--raw", type=Path, default=None)
    parser.add_argument("--author-dataset", type=Path, default=None)
    parser.add_argument("--sound-sample", type=Path, default=None)
    parser.add_argument("--window-config", type=Path, default=REPO / "config/window_config.yaml")
    parser.add_argument("--work-dir", type=Path, default=REPO / "data/work_tmp/praktika_zvyagintsev")
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_praktika_zvyagintsev.csv")
    parser.add_argument("--recordings", type=Path, default=REPO / "data/fragments/praktika_zvyagintsev_recordings.csv")
    parser.add_argument("--queue", type=Path, default=REPO / "data/annotation/orn_queue_all.csv")
    parser.add_argument("--nn1-manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    parser.add_argument("--conflicts", type=Path, default=REPO / "data/fragments/conflicts_colab_ls.csv")
    parser.add_argument("--nes-audit", type=Path, default=REPO / "data/annotation/nes_l1_audit.csv")
    parser.add_argument("--ml005", type=Path, default=REPO / "data/fragments/manifest_l1_ml005_candidates.csv")
    parser.add_argument("--ml005-wav", type=Path, default=REPO / "data/fragments/l1_ml005")
    parser.add_argument("--colab-manifest", type=Path, default=REPO / "data/fragments/colab_labeled_500/manifest.csv")
    parser.add_argument("--nes-wav", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/wav")
    parser.add_argument("--nes-wav-alt", type=Path, default=REPO / "data/work_tmp/nn1_zenodo_nes/wav")
    parser.add_argument("--skip-spectrograms", action="store_true")
    args = parser.parse_args()

    root = args.source_root
    PATH_ROOTS.append(root)
    args.raw = args.raw or root / "Source/Praktika_Zvyagintsev_V_V_TPMm-26-3/raw"
    args.author_dataset = args.author_dataset or root / "Source/Praktika_Zvyagintsev_V_V_TPMm-26-3/dataset.csv"
    args.sound_sample = args.sound_sample or root / "Sound sample"
    if args.source_root != REPO:
        for name in ("ml005_wav", "colab_manifest", "nes_wav", "nes_wav_alt"):
            value = getattr(args, name)
            try:
                setattr(args, name, root / value.relative_to(REPO))
            except ValueError:
                pass
    args.wav_dir = args.work_dir / "wav"
    args.spec_dir = args.work_dir / "spec"

    cfg = load_window_config(args.window_config)
    rows, audio_by_stem, file_info = cut_recordings(args, cfg)
    extra_zero = author_zero_windows(args, cfg, audio_by_stem, rows)

    write_csv(args.manifest, rows, MANIFEST_FIELDS)
    write_csv(
        args.recordings,
        file_info,
        ["source_file", "source_sr", "channels", "duration_sec", "planned_split", "recording_key",
         "duplicate_of", "md5", "byte_match_sound_sample"],
    )
    # Спектрограммы строятся и для дополнительных окон с нулевой энергией.
    spec_manifest = args.work_dir / "manifest_for_spectrograms.csv"
    write_csv(spec_manifest, rows + extra_zero, MANIFEST_FIELDS)
    if not args.skip_spectrograms:
        saved = args.manifest
        args.manifest = spec_manifest
        spectrograms(args)
        args.manifest = saved

    queue, stats = build_queue(args, rows, extra_zero)
    write_csv(args.queue, queue, QUEUE_FIELDS)
    (args.work_dir / "queue_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"записей: {len(file_info)}, окон без перекрытия: {len(rows)}, дополнительных окон с нулевой энергией: {len(extra_zero)}")
    print("split:", dict(Counter(r["planned_split"] for r in file_info)))
    print("22.05 кГц:", sum(1 for r in file_info if r["source_sr"] == 22050))
    print("очередь:", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
