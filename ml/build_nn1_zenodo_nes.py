"""
ML-007: манифест NN1 = пулы ML-005 (manifest_nn1_full) + Zenodo NES.

origin=zenodo_nes. Их group-split train/val/test сохраняется.
unsure → skip. Утечка по source_file между train и test = 0.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd

from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
NES_TEST_RECORDS = {
    "NES_016_S01_20191110_170000",
    "NES_029_S02_20191004_063001",
    "NES_030_S02_20191004_160000",
}


def leak_pairs(df: pd.DataFrame) -> dict[str, int]:
    by_split = {
        s: set(df.loc[df["split"] == s, "source_file"].astype(str))
        for s in ("train", "val", "test")
    }
    return {
        "train∩test": len(by_split["train"] & by_split["test"]),
        "val∩test": len(by_split["val"] & by_split["test"]),
        "train∩val": len(by_split["train"] & by_split["val"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Сборка манифеста NN1 + Zenodo NES")
    parser.add_argument(
        "--base", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_full.csv"
    )
    parser.add_argument(
        "--nes-manifest",
        type=Path,
        default=REPO
        / "Source"
        / "drive-download-20261215T082147Z-1-003"
        / "Project"
        / "data"
        / "manifest_fragments.csv",
    )
    parser.add_argument(
        "--nes-wav-src",
        type=Path,
        default=REPO / "data" / "work_tmp" / "nn1_zenodo_nes" / "restore" / "data" / "fragments",
    )
    parser.add_argument(
        "--nes-wav-dst",
        type=Path,
        default=REPO / "data" / "work_tmp" / "nn1_zenodo_nes" / "wav",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO / "data" / "fragments" / "manifest_nn1_zenodo_nes.csv",
    )
    parser.add_argument(
        "--attribution",
        type=Path,
        default=REPO / "data" / "fragments" / "ATTRIBUTION_zenodo_nes.md",
    )
    args = parser.parse_args()

    cfg = load_window_config()
    window_json = json.dumps(cfg, ensure_ascii=False)

    base = pd.read_csv(args.base, keep_default_na=False)
    nes_raw = pd.read_csv(args.nes_manifest, keep_default_na=False)

    dropped = Counter()
    rows = []
    for _, r in nes_raw.iterrows():
        label = str(r["label"]).strip()
        split = str(r["split"]).strip()
        if label == "unsure" or split in {"", "nan", "None"}:
            dropped["unsure_or_empty_split"] += 1
            continue
        if label not in {"bird", "no_bird"}:
            dropped["bad_label"] += 1
            continue
        if split not in {"train", "val", "test"}:
            dropped["bad_split"] += 1
            continue
        fid = str(r["fragment_id"])
        src = args.nes_wav_src / fid
        if not src.exists():
            dropped["missing_wav"] += 1
            continue
        rows.append(
            {
                "fragment_id": fid,
                "source_file": str(r["source_file"]),
                "start_ms": int(r["start_ms"]),
                "duration_sec": float(r["duration_sec"]) if r["duration_sec"] != "" else 2.5,
                "rms": float(r["rms"]) if r["rms"] != "" else "",
                "label": label,
                "fragment_type": str(r["fragment_type"]) if r["fragment_type"] not in {"", "nan"} else "",
                "split": split,
                "window_config": window_json,
                "origin": "zenodo_nes",
                "label_source": str(r.get("annotation_origin", "nes_interval")),
                "source_sr": 44100,
                "orig_source": str(r["source_file"]),
            }
        )

    nes = pd.DataFrame(rows)
    if set(nes.loc[nes["split"] == "test", "source_file"]) != NES_TEST_RECORDS:
        raise SystemExit(
            f"test-записи NES неожиданны: {sorted(nes.loc[nes['split']=='test','source_file'].unique())}"
        )

    args.nes_wav_dst.mkdir(parents=True, exist_ok=True)
    linked = 0
    for fid in nes["fragment_id"]:
        dst = args.nes_wav_dst / fid
        if not dst.exists():
            dst.hardlink_to(args.nes_wav_src / fid)
            linked += 1

    for col in base.columns:
        if col not in nes.columns:
            nes[col] = ""
    nes = nes[list(base.columns)]
    out = pd.concat([base, nes], ignore_index=True)

    leaks = leak_pairs(out[out["split"].isin(["train", "val", "test"])])
    if leaks["train∩test"] or leaks["val∩test"]:
        raise SystemExit(f"утечка по записи: {leaks}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output, index=False)

    args.attribution.write_text(
        "# Attribution: Zenodo NES soundscapes (CC BY 4.0)\n\n"
        "Álvaro Vega-Hidalgo, Stefan Kahl, Laurel B. Symes, Viviana Ruiz-Gutiérrez,\n"
        "Ingrid Molina-Mora, Fernando Cediel, Luis Sandoval, Holger Klinck.\n"
        "A collection of fully-annotated soundscape recordings from neotropical coffee\n"
        "farms in Colombia and Costa Rica.\n"
        "DOI: https://doi.org/10.5281/zenodo.7525349\n"
        "License: CC BY 4.0 — https://creativecommons.org/licenses/by/4.0/\n\n"
        "Окна `origin=zenodo_nes` в `manifest_nn1_zenodo_nes.csv` нарезаны из 16 часовых\n"
        "FLAC этого корпуса. Метки окон выведены автоматически из экспертных интервалов\n"
        "Raven; исходные авторы метки окон не подтверждали.\n",
        encoding="utf-8",
    )

    counts = out.groupby(["origin", "split", "label"]).size().unstack(fill_value=0)
    print("dropped:", dict(dropped))
    print("linked_wav:", linked)
    print("leaks:", leaks)
    print("rows:", len(out))
    print(counts.to_string())
    print("wrote", args.output)
    print("wrote", args.attribution)


if __name__ == "__main__":
    main()
