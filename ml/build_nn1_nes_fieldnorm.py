"""
Сборка расширенного манифеста NN1 под полевую нормализацию (CEO 2026-12-15).

База: manifest_nn1_zenodo_nes.csv.
Донарезка с 16 FLAC: no_bird / sparse / truncated только в train/val
(записи NES-test не трогаем). Спектры — ml/generate_spectrograms.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import soundfile as sf

from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
NES_TEST = {
    "NES_016_S01_20191110_170000",
    "NES_029_S02_20191004_063001",
    "NES_030_S02_20191004_160000",
}
# group_id → split как у помощника
VAL_GROUPS = {"S02_20190901", "S02_20191009"}
TEST_GROUPS = {"S02_20191004", "S01_20191110"}


def group_id(source_file: str) -> str:
    # NES_003_S01_20190914_053000 → S01_20190914
    parts = source_file.split("_")
    return f"{parts[2]}_{parts[3]}"


def split_of(source_file: str) -> str:
    g = group_id(source_file)
    if g in TEST_GROUPS:
        return "test"
    if g in VAL_GROUPS:
        return "val"
    return "train"


def load_events(ann_path: Path, allowed_stems: set[str]):
    files = defaultdict(list)
    with ann_path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            stem = Path(r["Filename"]).stem
            if stem not in allowed_stems:
                continue
            files[stem].append(
                (float(r["Start Time (s)"]), float(r["End Time (s)"]), r["Species eBird Code"])
            )
    return files


def classify_window(events, t: float) -> tuple[str, float]:
    spans = sorted((a, b, c) for a, b, c in events if a < t + 2.5 and b > t)
    end = t
    d = 0.0
    for a, b, c in spans:
        d += max(0.0, min(t + 2.5, b) - max(end, a))
        end = max(end, b)
    if not spans:
        if any(a < t + 3 and b > t - 0.5 for a, b, c in events):
            return "skip_near", 0.0
        return "noise", 0.0
    if d < 0.12 or all(c == "????" for a, b, c in spans):
        return "unsure", d
    if d >= 1.5:
        return "dense", d
    if any((a < t or b > t + 2.5) and b - a >= 1.5 for a, b, c in spans):
        return "truncated", d
    return "sparse", d


def cut_wav(flac: Path, start_ms: int, out_wav: Path, sr: int = 44100) -> float:
    import librosa
    start = start_ms / 1000.0
    # исходные FLAC Zenodo — 32 кГц; ресемпл до контракта 44.1
    audio, _ = librosa.load(flac, sr=sr, mono=True, offset=start, duration=2.5)
    need = int(2.5 * sr)
    if len(audio) < need:
        audio = np.pad(audio, (0, need - len(audio)))
    audio = audio[:need].astype(np.float32)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_wav, audio, sr)
    return float(np.sqrt(np.mean(np.square(audio.astype(np.float64)))))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, default=REPO / "data/fragments/manifest_nn1_zenodo_nes.csv")
    parser.add_argument("--annotations", type=Path,
                        default=REPO / "Source/drive-download-20261215T082147Z-1-003/Project/annotations.csv")
    parser.add_argument("--raw-dir", type=Path,
                        default=REPO / "data/work_tmp/nn1_nes_fieldnorm/restore_raw/raw")
    parser.add_argument("--wav-dst", type=Path,
                        default=REPO / "data/work_tmp/nn1_nes_fieldnorm/wav")
    parser.add_argument("--link-existing-wav", type=Path,
                        default=REPO / "data/work_tmp/nn1_zenodo_nes/wav")
    parser.add_argument("--output", type=Path,
                        default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm.csv")
    parser.add_argument("--extra-noise", type=int, default=5000)
    parser.add_argument("--extra-sparse", type=int, default=2500)
    parser.add_argument("--extra-truncated", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    cfg = load_window_config()
    window_json = json.dumps(cfg, ensure_ascii=False)
    base = pd.read_csv(args.base, keep_default_na=False)
    taken = {(r.source_file, int(r.start_ms)) for r in base.itertuples()}

    flacs = {p.stem: p for p in args.raw_dir.glob("*.flac")}
    # любые FLAC в raw; окна с group_id ∈ TEST_GROUPS не режем (holdout дни)
    expand_stems = {s for s in flacs if split_of(s) != "test"}
    events = load_events(args.annotations, set(flacs))
    print(
        "flac",
        len(flacs),
        "expand",
        len(expand_stems),
        "skipped_test_group",
        sorted(s for s in flacs if s not in expand_stems),
    )

    pool = {"noise": [], "sparse": [], "truncated": [], "dense": []}
    for stem, ev in events.items():
        if stem not in expand_stems:
            continue
        for t in range(0, 3598, 2):
            start_ms = t * 1000
            if (stem, start_ms) in taken:
                continue
            kind, cov = classify_window(ev, float(t))
            if kind in {"unsure", "skip_near"}:
                continue
            pool[kind].append({"source_file": stem, "start_ms": start_ms, "kind": kind, "coverage_s": cov})

    rng = random.Random(args.seed)
    quotas = {"noise": args.extra_noise, "sparse": args.extra_sparse, "truncated": args.extra_truncated}
    chosen = []
    for kind, n in quotas.items():
        opts = pool[kind][:]
        rng.shuffle(opts)
        # balance across recordings
        by_rec = defaultdict(list)
        for r in opts:
            by_rec[r["source_file"]].append(r)
        picks = []
        while len(picks) < n and any(by_rec.values()):
            for stem in list(by_rec.keys()):
                if not by_rec[stem]:
                    by_rec.pop(stem, None)
                    continue
                picks.append(by_rec[stem].pop())
                if len(picks) >= n:
                    break
        chosen.extend(picks[:n])

    args.wav_dst.mkdir(parents=True, exist_ok=True)
    # hardlink existing NES wavs
    linked = 0
    if args.link_existing_wav.exists():
        for wav in args.link_existing_wav.glob("*.wav"):
            dst = args.wav_dst / wav.name
            if not dst.exists():
                dst.hardlink_to(wav)
                linked += 1

    rows = []
    cut_ok = cut_fail = 0
    for r in chosen:
        stem, start_ms, kind = r["source_file"], r["start_ms"], r["kind"]
        fid = f"{stem}_{start_ms:09d}ms.wav"
        out_wav = args.wav_dst / fid
        try:
            if not out_wav.exists():
                rms = cut_wav(flacs[stem], start_ms, out_wav, cfg["sample_rate"])
            else:
                audio, _ = sf.read(out_wav, dtype="float32")
                rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float64)))))
            cut_ok += 1
        except Exception as e:
            cut_fail += 1
            print("cut fail", fid, e)
            continue
        label = "no_bird" if kind == "noise" else "bird"
        ftype = "" if kind == "noise" else kind
        rows.append(
            {
                "fragment_id": fid,
                "source_file": stem,
                "start_ms": start_ms,
                "duration_sec": 2.5,
                "rms": round(rms, 6),
                "label": label,
                "fragment_type": ftype,
                "split": split_of(stem),
                "window_config": window_json,
                "origin": "zenodo_nes",
                "label_source": "nes_extra_interval",
                "source_sr": 44100,
                "orig_source": stem,
            }
        )

    extra = pd.DataFrame(rows)
    # ensure columns
    for c in base.columns:
        if c not in extra.columns:
            extra[c] = ""
    extra = extra[list(base.columns)]
    out = pd.concat([base, extra], ignore_index=True)

    # починить split у NES-окон (в т.ч. прошлые extras с битым group_id)
    nes_mask = out["origin"].astype(str) == "zenodo_nes"
    out.loc[nes_mask, "split"] = out.loc[nes_mask, "source_file"].astype(str).map(split_of)

    # leakage check: train/val/test не делят source_file
    by = {s: set(out.loc[out.split == s, "source_file"].astype(str)) for s in ("train", "val", "test")}
    leak = (by["train"] & by["test"]) | (by["val"] & by["test"]) | (by["train"] & by["val"])
    if leak:
        raise SystemExit(f"leakage stems={sorted(leak)} by={ {k: sorted(v) for k, v in by.items()} }")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output, index=False)
    print("linked_existing_wav", linked)
    print("pool_available", {k: len(v) for k, v in pool.items()})
    print("cut_ok", cut_ok, "cut_fail", cut_fail)
    print("extra", len(extra), Counter(zip(extra.split, extra.label, extra.fragment_type)))
    print("total", len(out))
    print(out.groupby(["origin", "split", "label"]).size().unstack(fill_value=0).to_string())
    print("wrote", args.output)


if __name__ == "__main__":
    main()
