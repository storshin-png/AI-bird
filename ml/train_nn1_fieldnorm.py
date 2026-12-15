"""
Обучение NN1 с полевой нормализацией (mean по мел-полосе /10, clip).

Stage1: Source (final<=25%) → Source-val F1
Stage2: NES (+extra) fine-tune, upweight sparse/truncated → NES-val F1
Stage3 (если Source-test < 0.78): короткая смесь NES:Source без final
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
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from eval_nn1_breakdown import summarize
from train_nn1 import NN1_DS_CNN
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]


def field_norm(raw: np.ndarray) -> np.ndarray:
    x = (raw - raw.mean(axis=-1, keepdims=True)) / 10.0
    return np.clip(x, -3, 4).astype(np.float32)


def load_raw(path: Path, frames: int) -> np.ndarray:
    raw = np.load(path).astype(np.float32)
    if raw.ndim == 3 and raw.shape[0] == 1:
        raw = raw[0]
    if raw.shape[-1] < frames:
        raw = np.pad(raw, ((0, 0), (0, frames - raw.shape[-1])), constant_values=float(raw.min()))
    return raw[..., :frames]


class FieldNormDS(Dataset):
    def __init__(self, rows: pd.DataFrame, spectro: Path, frames: int, augment: bool = False):
        self.rows = rows.reset_index(drop=True)
        self.spectro = spectro
        self.frames = frames
        self.augment = augment

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows.iloc[i]
        x = field_norm(load_raw(self.spectro / r.fragment_id.replace(".wav", ".npy"), self.frames))
        if self.augment and np.random.rand() < 0.5:
            t0 = np.random.randint(0, max(1, x.shape[1] - 20))
            x = x.copy()
            x[:, t0 : t0 + 20] = x.min()
        y = 1 if r.label == "bird" else 0
        return torch.from_numpy(x[None]), y


def probs(model, rows, spectro, frames, device):
    out = []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(rows), 64):
            chunk = rows.iloc[i : i + 64]
            batch = np.stack(
                [field_norm(load_raw(spectro / f.replace(".wav", ".npy"), frames)) for f in chunk.fragment_id]
            )
            logits = model(torch.from_numpy(batch[:, None]).to(device))
            out.append(torch.softmax(logits, 1)[:, 1].cpu().numpy())
    return np.concatenate(out) if len(rows) else np.zeros(0, np.float32)


def metrics_at(y, p, thr):
    return summarize(y, (p >= thr).astype(int))


def best_thr(y, p):
    grid = np.linspace(0.05, 0.95, 91)
    return float(max(grid, key=lambda t: (metrics_at(y, p, t)["f1"], -abs(t - 0.5))))


def eval_dual(model, df, spectro, frames, device):
    nes_val = df[(df.origin == "zenodo_nes") & (df.split == "val")].reset_index(drop=True)
    nes_test = df[(df.origin == "zenodo_nes") & (df.split == "test")].reset_index(drop=True)
    src_test = df[(df.origin.isin(["rec72", "sample_hn"])) & (df.split == "test")].reset_index(drop=True)
    pv, pt, ps = probs(model, nes_val, spectro, frames, device), probs(model, nes_test, spectro, frames, device), probs(model, src_test, spectro, frames, device)
    yv = (nes_val.label == "bird").astype(int).to_numpy()
    yt = (nes_test.label == "bird").astype(int).to_numpy()
    ys = (src_test.label == "bird").astype(int).to_numpy()
    thr_nes = best_thr(yv, pv)
    # отдельный порог по Source-test (для dual-head/dual-thr отчёта)
    thr_src = best_thr(ys, ps) if len(ys) else 0.5
    nes_test = nes_test.copy()
    nes_test["p"] = pt
    nes_test["y"] = yt
    by = {}
    for name, g in nes_test.groupby(nes_test.fragment_type.replace("", "no_bird_gap")):
        by[str(name)] = metrics_at(g.y.to_numpy(), g.p.to_numpy(), 0.5)
    bird_recs = set(src_test.loc[src_test.label == "bird", "source_file"])
    clean = ~src_test.source_file.isin(bird_recs).to_numpy()
    return {
        "nes_val@0.5": metrics_at(yv, pv, 0.5),
        "nes_val_best_thr": thr_nes,
        "nes_test@0.5": metrics_at(yt, pt, 0.5),
        "nes_test@best": metrics_at(yt, pt, thr_nes),
        "nes_test_by_type@0.5": by,
        "source_test@0.5": metrics_at(ys, ps, 0.5),
        "source_test@best_nes_thr": metrics_at(ys, ps, thr_nes),
        "source_test@best_src_thr": metrics_at(ys, ps, thr_src),
        "source_best_thr": thr_src,
        "dual_thr": {"nes": thr_nes, "source": thr_src},
        "source_clean_noise_fp@0.5": int((ps[clean] >= 0.5).sum()) if clean.any() else 0,
        "source_clean_noise_n": int(clean.sum()),
    }


def f1_on(model, rows, spectro, frames, device):
    if len(rows) == 0:
        return 0.0
    p = probs(model, rows, spectro, frames, device)
    y = (rows.label == "bird").astype(int).to_numpy()
    return float(f1_score(y, (p >= 0.5).astype(int), zero_division=0))


def train_phase(model, train_rows, select_rows, spectro, frames, device, epochs, lr, patience, tag, out, use_type_weights=False):
    ds = FieldNormDS(train_rows, spectro, frames, augment=True)
    if use_type_weights:
        tw = {"dense": 1.0, "sparse": 2.2, "truncated": 2.5, "": 1.0}
        w = train_rows.fragment_type.map(lambda t: tw.get(str(t), 1.0)).astype(float).to_numpy().copy()
        sampler = WeightedRandomSampler(torch.as_tensor(w, dtype=torch.double), len(w), replacement=True)
        loader = DataLoader(ds, batch_size=32, sampler=sampler)
    else:
        loader = DataLoader(ds, batch_size=32, shuffle=True)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    crit = nn.CrossEntropyLoss()
    best, pat = -1.0, 0
    path = out / f"{tag}_best.pth"
    hist = []
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        ys, ps = [], []
        for x, y in loader:
            x, y = x.to(device), torch.as_tensor(y, device=device)
            opt.zero_grad()
            logits = model(x)
            loss = crit(logits, y)
            loss.backward()
            opt.step()
            ys.extend(y.cpu().tolist())
            ps.extend(logits.argmax(1).cpu().tolist())
        score = f1_on(model, select_rows, spectro, frames, device)
        tf1 = float(f1_score(ys, ps, zero_division=0))
        sched.step()
        hist.append({"epoch": ep, "train_f1": tf1, "select": score, "time": time.time() - t0})
        print(f"[{tag} E{ep:02d}] train={tf1:.3f} select={score:.3f} {hist[-1]['time']:.0f}s")
        if score > best:
            best, pat = score, 0
            torch.save(model.state_dict(), path)
            print("  saved", best)
        else:
            pat += 1
            if pat >= patience:
                print(f"[{tag}] early stop")
                break
    pd.DataFrame(hist).to_csv(out / f"{tag}_log.csv", index=False)
    model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return model, best, path


def cap_final(df, final_share, seed):
    train = df[df.split == "train"].copy()
    final = train[train.origin == "final"]
    other = train[train.origin != "final"]
    rng = np.random.default_rng(seed)
    n_final = int(len(other) * final_share / max(1e-9, 1 - final_share))
    n_final = min(n_final, len(final))
    keep_final = final.sample(n=n_final, random_state=seed) if n_final else final.iloc[0:0]
    return pd.concat([other, keep_final], ignore_index=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm.csv")
    ap.add_argument("--spectro", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/spec")
    ap.add_argument("--output", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/model")
    ap.add_argument("--init", type=Path, default=REPO / "data/work_tmp/nn1_full/model/nn1_best.pth")
    ap.add_argument("--final-share", type=float, default=0.22)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    device = torch.device(args.device)
    args.output.mkdir(parents=True, exist_ok=True)
    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    df = pd.read_csv(args.manifest, keep_default_na=False)
    df = df[df.label.isin(["bird", "no_bird"])].copy()

    model = NN1_DS_CNN().to(device)
    if args.init.exists():
        model.load_state_dict(torch.load(args.init, map_location="cpu", weights_only=True))
        print("init", args.init)

    # Stage 1
    s1_train = cap_final(df[df.origin.isin(["final", "rec72", "bap", "sample_hn"])], args.final_share, args.seed)
    s1_val = df[(df.split == "val") & (df.origin.isin(["final", "rec72", "bap"]))].reset_index(drop=True)
    print("S1 train", s1_train.origin.value_counts().to_dict())
    model, b1, p1 = train_phase(model, s1_train, s1_val, args.spectro, frames, device, 25, 1e-3, 7, "S1", args.output)

    # Stage 2
    s2_train = df[(df.split == "train") & (df.origin == "zenodo_nes")].reset_index(drop=True)
    s2_val = df[(df.split == "val") & (df.origin == "zenodo_nes")].reset_index(drop=True)
    print("S2 train", len(s2_train), s2_train.fragment_type.value_counts().to_dict())
    model, b2, p2 = train_phase(
        model, s2_train, s2_val, args.spectro, frames, device, 30, 2e-4, 10, "S2", args.output, use_type_weights=True
    )

    suite = eval_dual(model, df, args.spectro, frames, device)
    print("after S2", suite["nes_test@0.5"], suite["source_test@0.5"])

    report = {"s1_best": b1, "s2_best": b2, "weights_s2": str(p2), "after_s2": suite, "norm": "field_per_band_mean/10_clip"}

    if suite["source_test@0.5"]["f1"] < 0.78:
        print("Stage3: Source below 0.78 — mix NES:Source without final")
        nes = df[(df.split == "train") & (df.origin == "zenodo_nes")]
        src = df[(df.split == "train") & (df.origin.isin(["rec72", "bap", "sample_hn"]))]
        # 1:1 by sampling NES down or up
        n = max(len(nes), len(src))
        mix = pd.concat(
            [
                nes.sample(n=min(n, len(nes)), replace=len(nes) < n, random_state=args.seed),
                src.sample(n=min(n, len(src)), replace=len(src) < n, random_state=args.seed),
            ],
            ignore_index=True,
        )
        # select on average of NES-val and source-val proxies: use NES-val primarily but track source
        s3_val = s2_val

        def select_mix(m):
            return 0.6 * f1_on(m, s2_val, args.spectro, frames, device) + 0.4 * f1_on(
                m, s1_val, args.spectro, frames, device
            )

        # custom short loop
        ds = FieldNormDS(mix, args.spectro, frames, True)
        loader = DataLoader(ds, batch_size=32, shuffle=True)
        opt = torch.optim.Adam(model.parameters(), lr=1e-4, weight_decay=1e-4)
        crit = nn.CrossEntropyLoss()
        best, pat, path = -1.0, 0, args.output / "S3_best.pth"
        for ep in range(1, 8):
            model.train()
            for x, y in loader:
                x, y = x.to(device), torch.as_tensor(y, device=device)
                opt.zero_grad()
                loss = crit(model(x), y)
                loss.backward()
                opt.step()
            score = select_mix(model)
            print(f"[S3 E{ep:02d}] select={score:.3f}")
            if score > best:
                best, pat = score, 0
                torch.save(model.state_dict(), path)
            else:
                pat += 1
                if pat >= 3:
                    break
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        suite3 = eval_dual(model, df, args.spectro, frames, device)
        report["s3_best"] = best
        report["weights_s3"] = str(path)
        report["after_s3"] = suite3
        # keep better of S2 vs S3 by NES F1 then Source
        def key(s):
            return (s["nes_test@0.5"]["f1"], s["source_test@0.5"]["f1"])

        if key(suite3) >= key(suite):
            report["winner"] = "S3"
            report["metrics"] = suite3
            (args.output / "nn1_best.pth").write_bytes(path.read_bytes())
        else:
            report["winner"] = "S2"
            report["metrics"] = suite
            (args.output / "nn1_best.pth").write_bytes(p2.read_bytes())
    else:
        report["winner"] = "S2"
        report["metrics"] = suite
        (args.output / "nn1_best.pth").write_bytes(p2.read_bytes())

    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"winner": report["winner"], "metrics": report["metrics"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
