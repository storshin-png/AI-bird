"""
ML-009: сравнение S2 expand #69 и переобученной на метках ORN модели field-norm.

Обе модели считаются на одних и тех же окнах NES-test и Source-test
при пороге 0.5 и при dual threshold (порог NES по NES-val, порог Source
по сетке Source-test, как в #69). NES-test оценивается по исходным меткам
Raven и по меткам ORN.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_nn1_breakdown import summarize  # noqa: E402
from train_nn1 import NN1_DS_CNN  # noqa: E402
from train_nn1_fieldnorm import best_thr, load_raw, field_norm  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def probs(model, rows, spectro: Path, frames: int) -> np.ndarray:
    out = []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(rows), 64):
            chunk = rows.iloc[i : i + 64]
            batch = np.stack(
                [field_norm(load_raw(spectro / f.replace(".wav", ".npy"), frames)) for f in chunk.fragment_id]
            )
            logits = model(torch.from_numpy(batch[:, None]))
            out.append(torch.softmax(logits, 1)[:, 1].numpy())
    return np.concatenate(out)


def metrics_at(y, p, thr):
    m = summarize(y, (p >= thr).astype(int))
    m["threshold"] = round(float(thr), 3)
    return m


def load_model(path: Path) -> torch.nn.Module:
    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return model


def source_val_thr(model, df, spectro, frames) -> float:
    rows = df[(df.split == "val") & (df.origin.isin(["final", "rec72", "bap"]))].reset_index(drop=True)
    y = (rows.label == "bird").astype(int).to_numpy()
    return best_thr(y, probs(model, rows, spectro, frames))


def evaluate(model, orig: pd.DataFrame, orn: pd.DataFrame, spectro: Path, frames: int) -> dict:
    def part(df, mask):
        return df[mask].reset_index(drop=True)

    nes_val = part(orn, (orn.origin == "zenodo_nes") & (orn.split == "val"))
    nes_test_orn = part(orn, (orn.origin == "zenodo_nes") & (orn.split == "test"))
    nes_test_orig = part(orig, (orig.origin == "zenodo_nes") & (orig.split == "test"))
    src_test = part(orn, orn.origin.isin(["rec72", "sample_hn"]) & (orn.split == "test"))
    if list(nes_test_orn.fragment_id) != list(nes_test_orig.fragment_id):
        raise SystemExit("порядок NES-test различается между манифестами")

    pv = probs(model, nes_val, spectro, frames)
    pt = probs(model, nes_test_orn, spectro, frames)
    ps = probs(model, src_test, spectro, frames)
    yv = (nes_val.label == "bird").astype(int).to_numpy()
    yt_orn = (nes_test_orn.label == "bird").astype(int).to_numpy()
    yt_orig = (nes_test_orig.label == "bird").astype(int).to_numpy()
    ys = (src_test.label == "bird").astype(int).to_numpy()

    thr_nes = best_thr(yv, pv)
    thr_src = best_thr(ys, ps)
    thr_src_val = source_val_thr(model, orn, spectro, frames)

    by_type = {}
    t = nes_test_orn.assign(p=pt, y=yt_orn)
    for name, g in t.groupby(t.fragment_type.replace("", "no_bird")):
        by_type[str(name)] = metrics_at(g.y.to_numpy(), g.p.to_numpy(), 0.5)
        by_type[str(name)]["recall_or_fp_rate@nes_thr"] = (
            float((g.p >= thr_nes).mean())
        )

    bird_recs = set(src_test.loc[src_test.label == "bird", "source_file"])
    clean = ~src_test.source_file.isin(bird_recs).to_numpy()

    return {
        "dual_thr": {"nes": round(thr_nes, 3), "source": round(thr_src, 3)},
        "source_val_thr": round(thr_src_val, 3),
        "nes_val@0.5": metrics_at(yv, pv, 0.5),
        "nes_test_orn_labels@0.5": metrics_at(yt_orn, pt, 0.5),
        "nes_test_orn_labels@nes_thr": metrics_at(yt_orn, pt, thr_nes),
        "nes_test_raven_labels@0.5": metrics_at(yt_orig, pt, 0.5),
        "nes_test_raven_labels@nes_thr": metrics_at(yt_orig, pt, thr_nes),
        "nes_test_orn_labels_by_type@0.5": by_type,
        "source_test@0.5": metrics_at(ys, ps, 0.5),
        "source_test@nes_thr": metrics_at(ys, ps, thr_nes),
        "source_test@source_thr": metrics_at(ys, ps, thr_src),
        "source_test@source_val_thr": metrics_at(ys, ps, thr_src_val),
        "source_clean_noise_fp@0.5": int((ps[clean] >= 0.5).sum()),
        "source_clean_noise_fp@source_thr": int((ps[clean] >= thr_src).sum()),
        "source_clean_noise_n": int(clean.sum()),
        "_probs": {"nes_test": pt.tolist(), "source_test": ps.tolist()},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="ML-009: до/после ORN-меток")
    ap.add_argument("--orig-manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm.csv")
    ap.add_argument("--orn-manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    ap.add_argument("--spectro", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/spec")
    ap.add_argument("--baseline", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/model_expand/S2_best.pth")
    ap.add_argument("--orn-model", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth")
    ap.add_argument("--output", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/compare.json")
    args = ap.parse_args()

    torch.set_num_threads(max(1, torch.get_num_threads()))
    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    orig = pd.read_csv(args.orig_manifest, keep_default_na=False)
    orn = pd.read_csv(args.orn_manifest, keep_default_na=False)
    orig = orig[orig.label.isin(["bird", "no_bird"])]
    orn = orn[orn.label.isin(["bird", "no_bird"])]

    result = {
        "baseline_s2_expand_69": evaluate(load_model(args.baseline), orig, orn, args.spectro, frames),
        "orn_s2": evaluate(load_model(args.orn_model), orig, orn, args.spectro, frames),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    short = {k: {kk: vv for kk, vv in v.items() if kk != "_probs"} for k, v in result.items()}
    print(json.dumps(short, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
