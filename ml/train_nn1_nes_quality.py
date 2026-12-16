"""
ML-008: прогоны качества NN1 на NES (B = NES-only, C = Source→NES fine-tune).

Архитектура и окно без изменений. Метрики NES-test / Source-test раздельно.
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
from torch.utils.data import DataLoader, Subset

from eval_nn1_breakdown import load_spec, summarize
from train_nn1 import NN1_DS_CNN, BirdSpectrogramDataset, train_one_epoch, validate
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
NES_TEST = {
    "NES_016_S01_20191110_170000",
    "NES_029_S02_20191004_063001",
    "NES_030_S02_20191004_160000",
}


def frames_from_cfg() -> int:
    cfg = load_window_config()
    return int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1


def bird_probs(model, df: pd.DataFrame, spectro: Path, frames: int, device) -> np.ndarray:
    out = []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(df), 64):
            chunk = df.iloc[i : i + 64]
            batch = np.stack(
                [load_spec(spectro / f.replace(".wav", ".npy"), frames) for f in chunk["fragment_id"]]
            )
            logits = model(torch.from_numpy(batch[:, None]).to(device))
            out.append(torch.softmax(logits, 1)[:, 1].cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def metrics_at(y: np.ndarray, p: np.ndarray, thr: float) -> dict:
    return summarize(y, (p >= thr).astype(int))


def best_thr(y: np.ndarray, p: np.ndarray) -> float:
    grid = np.linspace(0.05, 0.95, 91)
    return float(max(grid, key=lambda t: (metrics_at(y, p, t)["f1"], -abs(t - 0.5))))


def eval_suite(model, df: pd.DataFrame, spectro: Path, frames: int, device) -> dict:
    nes_val = df[(df.origin == "zenodo_nes") & (df.split == "val")].reset_index(drop=True)
    nes_test = df[(df.origin == "zenodo_nes") & (df.split == "test")].reset_index(drop=True)
    src_test = df[(df.origin.isin(["rec72", "sample_hn"])) & (df.split == "test")].reset_index(drop=True)

    pv, pt, ps = (
        bird_probs(model, nes_val, spectro, frames, device),
        bird_probs(model, nes_test, spectro, frames, device),
        bird_probs(model, src_test, spectro, frames, device),
    )
    yv = (nes_val.label == "bird").astype(int).to_numpy()
    yt = (nes_test.label == "bird").astype(int).to_numpy()
    ys = (src_test.label == "bird").astype(int).to_numpy()
    thr = best_thr(yv, pv)

    nes_test = nes_test.copy()
    nes_test["p"] = pt
    nes_test["y"] = yt
    by_type = {}
    for name, g in nes_test.groupby(nes_test["fragment_type"].replace("", "no_bird_gap")):
        by_type[str(name)] = metrics_at(g["y"].to_numpy(), g["p"].to_numpy(), 0.5)

    bird_recs = set(src_test.loc[src_test.label == "bird", "source_file"])
    clean_mask = ~src_test["source_file"].isin(bird_recs).to_numpy()
    return {
        "nes_val@0.5": metrics_at(yv, pv, 0.5),
        "nes_val_best_thr": thr,
        "nes_val@best": metrics_at(yv, pv, thr),
        "nes_test@0.5": metrics_at(yt, pt, 0.5),
        "nes_test@best": metrics_at(yt, pt, thr),
        "nes_test_by_type@0.5": by_type,
        "nes_test_fp_no_bird@0.5": int(((yt == 0) & (pt >= 0.5)).sum()),
        "source_test@0.5": metrics_at(ys, ps, 0.5),
        "source_test@best_nes_thr": metrics_at(ys, ps, thr),
        "source_clean_noise_fp@0.5": int((ps[clean_mask] >= 0.5).sum()),
        "source_clean_noise_n": int(clean_mask.sum()),
        "params": int(sum(p.numel() for p in model.parameters())),
    }


def filtered_dataset(manifest: Path, spectro: Path, split: str, origins: set[str] | None, final_cap: float | None, seed: int):
    ds = BirdSpectrogramDataset(manifest, spectro, split, augment=(split == "train"))
    df = ds.df
    mask = np.ones(len(df), dtype=bool)
    if origins is not None:
        mask &= df["origin"].isin(origins).to_numpy()
    if final_cap is not None and split == "train" and "final" in set(df.loc[mask, "origin"]):
        idx = np.where(mask)[0]
        final_idx = [i for i in idx if df.iloc[i]["origin"] == "final"]
        other_idx = [i for i in idx if df.iloc[i]["origin"] != "final"]
        rng = np.random.default_rng(seed)
        n_final = int(len(other_idx) * final_cap / max(1e-9, 1 - final_cap))
        n_final = min(n_final, len(final_idx))
        keep_final = rng.choice(final_idx, size=n_final, replace=False).tolist() if n_final else []
        keep = set(other_idx + keep_final)
        mask = np.array([i in keep for i in range(len(df))])
    indices = np.where(mask)[0].tolist()
    return Subset(ds, indices), df.iloc[indices].reset_index(drop=True)


def train_loop(
    model,
    train_loader,
    val_loader,
    device,
    epochs: int,
    lr: float,
    patience: int,
    select_fn,
    out_dir: Path,
    tag: str,
):
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    crit = nn.CrossEntropyLoss()
    best, pat, hist = -1.0, 0, []
    best_path = out_dir / f"{tag}_best.pth"
    for epoch in range(1, epochs + 1):
        t0 = time.time()
        tr = train_one_epoch(model, train_loader, opt, crit, device)
        va = validate(model, val_loader, crit, device)
        score = select_fn(model)
        sched.step()
        row = {
            "epoch": epoch,
            "train_f1": tr["f1"],
            "val_f1": va["f1"],
            "select": score,
            "time_sec": time.time() - t0,
        }
        hist.append(row)
        print(f"[{tag} E{epoch:02d}] train={tr['f1']:.3f} val={va['f1']:.3f} select={score:.3f} {row['time_sec']:.0f}s")
        if score > best:
            best, pat = score, 0
            torch.save(model.state_dict(), best_path)
            print("  saved", best)
        else:
            pat += 1
            if pat >= patience:
                print(f"[{tag}] early stop")
                break
    pd.DataFrame(hist).to_csv(out_dir / f"{tag}_log.csv", index=False)
    model.load_state_dict(torch.load(best_path, map_location="cpu", weights_only=True))
    return model, best, best_path


def nes_val_f1(model, df, spectro, frames, device) -> float:
    sub = df[(df.origin == "zenodo_nes") & (df.split == "val")].reset_index(drop=True)
    p = bird_probs(model, sub, spectro, frames, device)
    y = (sub.label == "bird").astype(int).to_numpy()
    return float(f1_score(y, (p >= 0.5).astype(int), zero_division=0))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", choices=["B", "C", "D"], required=True)
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_zenodo_nes.csv")
    parser.add_argument("--spectro", type=Path, default=REPO / "data/work_tmp/nn1_zenodo_nes/spec")
    parser.add_argument("--output", type=Path, default=REPO / "data/work_tmp/nn1_nes_quality")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--init-weights", type=Path, default=None, help="для C этап 1 можно стартовать с ML-005")
    args = parser.parse_args()

    device = torch.device(args.device)
    frames = frames_from_cfg()
    args.output.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(args.manifest, keep_default_na=False)
    # leakage guard
    by = {s: set(df.loc[df.split == s, "source_file"]) for s in ("train", "val", "test")}
    if by["train"] & by["test"] or by["val"] & by["test"]:
        raise SystemExit("leakage")
    if set(df.loc[(df.origin == "zenodo_nes") & (df.split == "test"), "source_file"]) != NES_TEST:
        raise SystemExit("NES-test records changed")

    model = NN1_DS_CNN().to(device)

    if args.run == "B":
        train_sub, _ = filtered_dataset(args.manifest, args.spectro, "train", {"zenodo_nes"}, None, args.seed)
        val_sub, _ = filtered_dataset(args.manifest, args.spectro, "val", {"zenodo_nes"}, None, args.seed)
        train_loader = DataLoader(train_sub, batch_size=32, shuffle=True, num_workers=0)
        val_loader = DataLoader(val_sub, batch_size=32, shuffle=False, num_workers=0)
        model, best, path = train_loop(
            model,
            train_loader,
            val_loader,
            device,
            epochs=40,
            lr=1e-3,
            patience=12,
            select_fn=lambda m: nes_val_f1(m, df, args.spectro, frames, device),
            out_dir=args.output,
            tag="B",
        )
        report = {"run": "B", "train": "zenodo_nes only", "select": "NES-val F1", "best_select": best, "weights": str(path)}

    elif args.run == "C":
        # stage 1: Source with final ≤ 30% of train windows
        if args.init_weights and args.init_weights.exists():
            model.load_state_dict(torch.load(args.init_weights, map_location="cpu", weights_only=True))
            print("init from", args.init_weights)
        train_sub, train_df = filtered_dataset(
            args.manifest, args.spectro, "train", {"final", "rec72", "bap", "sample_hn"}, 0.30, args.seed
        )
        val_sub, _ = filtered_dataset(
            args.manifest, args.spectro, "val", {"final", "rec72", "bap", "sample_hn"}, None, args.seed
        )
        print("C stage1 train origins:", train_df.origin.value_counts().to_dict())
        train_loader = DataLoader(train_sub, batch_size=32, shuffle=True, num_workers=0)
        val_loader = DataLoader(val_sub, batch_size=32, shuffle=False, num_workers=0)

        def src_val_f1(m):
            sub = df[(df.split == "val") & (df.origin.isin(["final", "rec72", "bap"]))].reset_index(drop=True)
            p = bird_probs(m, sub, args.spectro, frames, device)
            y = (sub.label == "bird").astype(int).to_numpy()
            return float(f1_score(y, (p >= 0.5).astype(int), zero_division=0))

        model, best1, path1 = train_loop(
            model, train_loader, val_loader, device, 30, 1e-3, 8, src_val_f1, args.output, "C1"
        )
        # stage 2: fine-tune NES only, small LR
        train_sub, _ = filtered_dataset(args.manifest, args.spectro, "train", {"zenodo_nes"}, None, args.seed)
        val_sub, _ = filtered_dataset(args.manifest, args.spectro, "val", {"zenodo_nes"}, None, args.seed)
        train_loader = DataLoader(train_sub, batch_size=32, shuffle=True, num_workers=0)
        val_loader = DataLoader(val_sub, batch_size=32, shuffle=False, num_workers=0)
        model, best2, path2 = train_loop(
            model,
            train_loader,
            val_loader,
            device,
            epochs=25,
            lr=2e-4,
            patience=10,
            select_fn=lambda m: nes_val_f1(m, df, args.spectro, frames, device),
            out_dir=args.output,
            tag="C2",
        )
        report = {
            "run": "C",
            "train": "stage1 Source final<=30%; stage2 NES fine-tune lr=2e-4",
            "select": "C1 source-val F1; C2 NES-val F1",
            "best_select_c1": best1,
            "best_select_c2": best2,
            "weights_c1": str(path1),
            "weights": str(path2),
        }

    else:  # D: NES-only + class weight sparse/truncated upweight via sampler
        from torch.utils.data import WeightedRandomSampler

        train_sub, train_df = filtered_dataset(args.manifest, args.spectro, "train", {"zenodo_nes"}, None, args.seed)
        val_sub, _ = filtered_dataset(args.manifest, args.spectro, "val", {"zenodo_nes"}, None, args.seed)
        type_w = {"dense": 1.0, "sparse": 2.0, "truncated": 2.5, "": 1.0, "nan": 1.0}
        w = train_df["fragment_type"].map(lambda t: type_w.get(str(t), 1.0)).astype(float).to_numpy().copy()
        sampler = WeightedRandomSampler(torch.as_tensor(w, dtype=torch.double), num_samples=len(w), replacement=True)
        train_loader = DataLoader(train_sub, batch_size=32, sampler=sampler, num_workers=0)
        val_loader = DataLoader(val_sub, batch_size=32, shuffle=False, num_workers=0)
        model, best, path = train_loop(
            model,
            train_loader,
            val_loader,
            device,
            epochs=40,
            lr=1e-3,
            patience=12,
            select_fn=lambda m: nes_val_f1(m, df, args.spectro, frames, device),
            out_dir=args.output,
            tag="D",
        )
        report = {
            "run": "D",
            "train": "zenodo_nes only, upweight sparse/truncated",
            "select": "NES-val F1",
            "best_select": best,
            "weights": str(path),
        }

    suite = eval_suite(model, df, args.spectro, frames, device)
    report["metrics"] = suite
    out_json = args.output / f"report_{args.run}.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
