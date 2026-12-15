"""
ML-007: обучение NN1 на объединённом манифесте с отбором чекпоинта по NES-val F1.

Архитектура и окно — как в train_nn1. WeightedRandomSampler поднимает долю zenodo_nes.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.metrics import f1_score, precision_score, recall_score
from torch.utils.data import DataLoader, WeightedRandomSampler

from eval_nn1_breakdown import load_spec
from train_nn1 import NN1_DS_CNN, BirdSpectrogramDataset, train_one_epoch, validate
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]


def subset_metrics(model, manifest, spectro, split_name, origins, device, frames):
    df = pd.read_csv(manifest, keep_default_na=False)
    df = df[(df["split"] == split_name) & (df["origin"].isin(origins))].reset_index(drop=True)
    if len(df) == 0:
        return {"f1": 0.0, "precision": 0.0, "recall": 0.0, "n": 0, "fp": 0, "no_bird": 0}
    ys, ps = [], []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(df), 64):
            chunk = df.iloc[i : i + 64]
            batch = np.stack(
                [load_spec(spectro / f.replace(".wav", ".npy"), frames) for f in chunk["fragment_id"]]
            )
            logits = model(torch.from_numpy(batch[:, None]).to(device))
            ps.extend(logits.argmax(1).cpu().tolist())
            ys.extend((chunk["label"] == "bird").astype(int).tolist())
    y = np.asarray(ys)
    p = np.asarray(ps)
    fp = int(((y == 0) & (p == 1)).sum())
    return {
        "f1": float(f1_score(y, p, zero_division=0)),
        "precision": float(precision_score(y, p, zero_division=0)),
        "recall": float(recall_score(y, p, zero_division=0)),
        "n": int(len(y)),
        "fp": fp,
        "no_bird": int((y == 0).sum()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_zenodo_nes.csv")
    parser.add_argument("--spectro", type=Path, default=REPO / "data/work_tmp/nn1_zenodo_nes/spec")
    parser.add_argument("--output", type=Path, default=REPO / "data/work_tmp/nn1_zenodo_nes/model_nes_select")
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--patience", type=int, default=12)
    parser.add_argument("--nes-weight", type=float, default=2.0)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    device = torch.device(args.device)
    args.output.mkdir(parents=True, exist_ok=True)
    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1

    train_ds = BirdSpectrogramDataset(args.manifest, args.spectro, "train", augment=True)
    val_ds = BirdSpectrogramDataset(args.manifest, args.spectro, "val", augment=False)
    origin_w = {
        "zenodo_nes": args.nes_weight,
        "final": 0.7,
        "rec72": 1.2,
        "bap": 1.5,
        "sample_hn": 1.5,
    }
    w = train_ds.df["origin"].map(lambda o: origin_w.get(o, 1.0)).astype(float).to_numpy()
    sampler = WeightedRandomSampler(torch.as_tensor(w, dtype=torch.double), num_samples=len(w), replacement=True)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, sampler=sampler, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=0)

    model = NN1_DS_CNN().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    crit = nn.CrossEntropyLoss()

    best, pat, hist = -1.0, 0, []
    best_path = args.output / "nn1_best.pth"
    for epoch in range(1, args.epochs + 1):
        t0 = time.time()
        tr = train_one_epoch(model, train_loader, opt, crit, device)
        va = validate(model, val_loader, crit, device)
        nes = subset_metrics(model, args.manifest, args.spectro, "val", ["zenodo_nes"], device, frames)
        src = subset_metrics(
            model, args.manifest, args.spectro, "val", ["final", "rec72", "bap"], device, frames
        )
        sched.step()
        row = {
            "epoch": epoch,
            "train_f1": tr["f1"],
            "val_f1": va["f1"],
            "nes_val_f1": nes["f1"],
            "nes_val_p": nes["precision"],
            "nes_val_r": nes["recall"],
            "src_val_f1": src["f1"],
            "time_sec": time.time() - t0,
        }
        hist.append(row)
        print(
            f"[E{epoch:02d}] train={tr['f1']:.3f} val={va['f1']:.3f} "
            f"NES-val={nes['f1']:.3f}(P{nes['precision']:.2f} R{nes['recall']:.2f}) "
            f"src-val={src['f1']:.3f} {row['time_sec']:.0f}s"
        )
        if nes["f1"] > best:
            best, pat = nes["f1"], 0
            torch.save(model.state_dict(), best_path)
            print("  saved", best)
        else:
            pat += 1
            if pat >= args.patience:
                print("early stop")
                break

    pd.DataFrame(hist).to_csv(args.output / "training_log.csv", index=False)
    model.load_state_dict(torch.load(best_path, map_location="cpu", weights_only=True))
    report = {
        "best_nes_val_f1": best,
        "test_zenodo_nes": subset_metrics(
            model, args.manifest, args.spectro, "test", ["zenodo_nes"], device, frames
        ),
        "test_source": subset_metrics(
            model, args.manifest, args.spectro, "test", ["rec72", "sample_hn"], device, frames
        ),
        "test_rec72": subset_metrics(
            model, args.manifest, args.spectro, "test", ["rec72"], device, frames
        ),
        "test_sample_hn": subset_metrics(
            model, args.manifest, args.spectro, "test", ["sample_hn"], device, frames
        ),
        "params": sum(p.numel() for p in model.parameters()),
        "epochs": len(hist),
        "nes_weight": args.nes_weight,
        "selection": "max zenodo_nes val F1",
    }
    (args.output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
