"""
ML-011: обучение NN1 field-norm, протокол S1 → S2 как в ML-009.

Прогон A — эталон orn_heard и прежние метки ML-009.
Прогон B — дополнительно метки агента: no_bird с весом 1, bird с пониженным весом.
Порог выбирается на val. Архитектура NN1_DS_CNN и окно анализа не меняются.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

sys.path.insert(0, str(Path(__file__).resolve().parent))

from train_nn1 import NN1_DS_CNN  # noqa: E402
from train_nn1_fieldnorm import best_thr, cap_final, field_norm, load_raw, metrics_at  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
AGENT_BIRD_WEIGHT = 0.5
S1_ORIGINS = {"final", "rec72", "bap", "sample_hn", "praktika_zvyagintsev"}
S1_VAL_ORIGINS = {"final", "rec72", "bap", "praktika_zvyagintsev"}


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def find_spec(fragment_id: str, spectro_dirs: list[Path]) -> Path:
    name = fragment_id.replace(".wav", ".npy")
    for folder in spectro_dirs:
        path = folder / name
        if path.exists():
            return path
    raise FileNotFoundError(fragment_id)


def sample_weight(row: pd.Series, run: str) -> float:
    source = str(row.get("label_weight_source", "ml009"))
    if run == "A" and source == "agent_spectrogram":
        return 0.0
    if source == "agent_spectrogram" and row["label"] == "bird":
        return AGENT_BIRD_WEIGHT
    return 1.0


class FieldNormWeightedDS(Dataset):
    def __init__(self, rows: pd.DataFrame, spectro_dirs: list[Path], frames: int, augment: bool = False):
        self.rows = rows.reset_index(drop=True)
        self.spectro_dirs = spectro_dirs
        self.frames = frames
        self.augment = augment

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows.iloc[i]
        raw = load_raw(find_spec(r.fragment_id, self.spectro_dirs), self.frames)
        x = field_norm(raw)
        if self.augment and np.random.rand() < 0.5:
            t0 = np.random.randint(0, max(1, x.shape[1] - 20))
            x = x.copy()
            x[:, t0 : t0 + 20] = x.min()
        y = 1 if r.label == "bird" else 0
        w = float(r.sample_weight)
        return torch.from_numpy(x[None]), y, w


def probs(model, rows, spectro_dirs, frames, device):
    out = []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(rows), 64):
            chunk = rows.iloc[i : i + 64]
            batch = np.stack(
                [field_norm(load_raw(find_spec(f, spectro_dirs), frames)) for f in chunk.fragment_id]
            )
            logits = model(torch.from_numpy(batch[:, None]).to(device))
            out.append(torch.softmax(logits, 1)[:, 1].cpu().numpy())
    return np.concatenate(out) if len(rows) else np.zeros(0, np.float32)


def f1_on(model, rows, spectro_dirs, frames, device):
    if len(rows) == 0:
        return 0.0
    p = probs(model, rows, spectro_dirs, frames, device)
    y = (rows.label == "bird").astype(int).to_numpy()
    return float(f1_score(y, (p >= 0.5).astype(int), zero_division=0))


def train_phase(model, train_rows, select_rows, spectro_dirs, frames, device, epochs, lr, patience, tag, out, use_type_weights=False):
    ds = FieldNormWeightedDS(train_rows, spectro_dirs, frames, augment=True)
    weights = train_rows.sample_weight.astype(float).to_numpy().copy()
    if use_type_weights:
        tw = {"dense": 1.0, "sparse": 2.2, "truncated": 2.5, "": 1.0}
        type_w = train_rows.fragment_type.map(lambda t: tw.get(str(t), 1.0)).astype(float).to_numpy()
        weights = weights * type_w
    sampler = WeightedRandomSampler(torch.as_tensor(weights, dtype=torch.double), len(weights), replacement=True)
    loader = DataLoader(ds, batch_size=32, sampler=sampler)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    crit = nn.CrossEntropyLoss(reduction="none")
    best, pat = -1.0, 0
    path = out / f"{tag}_best.pth"
    hist = []
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        ys, ps = [], []
        for x, y, w in loader:
            x = x.to(device)
            y = torch.as_tensor(y, device=device)
            w = torch.as_tensor(w, dtype=torch.float32, device=device)
            opt.zero_grad()
            logits = model(x)
            loss = (crit(logits, y) * w).mean()
            loss.backward()
            opt.step()
            ys.extend(y.cpu().tolist())
            ps.extend(logits.argmax(1).cpu().tolist())
        score = f1_on(model, select_rows, spectro_dirs, frames, device)
        tf1 = float(f1_score(ys, ps, zero_division=0))
        sched.step()
        hist.append({"epoch": ep, "train_f1": tf1, "select": score, "time": time.time() - t0})
        print(f"[{tag} E{ep:02d}] train={tf1:.3f} select={score:.3f} {hist[-1]['time']:.0f}s", flush=True)
        if score > best:
            best, pat = score, 0
            torch.save(model.state_dict(), path)
            print("  saved", best, flush=True)
        else:
            pat += 1
            if pat >= patience:
                print(f"[{tag}] early stop", flush=True)
                break
    pd.DataFrame(hist).to_csv(out / f"{tag}_log.csv", index=False)
    model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return model, best, path


def filter_run(df: pd.DataFrame, run: str) -> pd.DataFrame:
    out = df[df.label.isin(["bird", "no_bird"])].copy()
    out["sample_weight"] = out.apply(lambda r: sample_weight(r, run), axis=1)
    return out[out.sample_weight > 0].copy()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_orn003.csv")
    ap.add_argument("--spectro", type=Path, nargs="+", default=[
        REPO / "data/work_tmp/nn1_orn003/spec",
        REPO / "data/work_tmp/nn1_nes_fieldnorm/spec",
    ])
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--init", type=Path, default=REPO / "data/work_tmp/nn1_full/model/nn1_best.pth")
    ap.add_argument("--run", choices=["A", "B"], required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--final-share", type=float, default=0.22)
    ap.add_argument("--resume-s1", action="store_true")
    args = ap.parse_args()

    set_seed(args.seed)
    device = torch.device(args.device)
    args.output.mkdir(parents=True, exist_ok=True)
    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    df = pd.read_csv(args.manifest, keep_default_na=False)
    df = filter_run(df, args.run)

    model = NN1_DS_CNN().to(device)
    if args.init.exists():
        model.load_state_dict(torch.load(args.init, map_location="cpu", weights_only=True))
        print("init", args.init, flush=True)

    s1_pool = df[df.origin.isin(S1_ORIGINS)]
    s1_train = cap_final(s1_pool, args.final_share, args.seed)
    s1_train = s1_train[s1_train.split == "train"].reset_index(drop=True)
    s1_val = df[(df.split == "val") & (df.origin.isin(S1_VAL_ORIGINS))].reset_index(drop=True)
    print("S1 train", s1_train.origin.value_counts().to_dict(), "n", len(s1_train), flush=True)
    s2_train = df[(df.split == "train") & (df.origin == "zenodo_nes")].reset_index(drop=True)
    s2_val = df[(df.split == "val") & (df.origin == "zenodo_nes")].reset_index(drop=True)
    print("S2 train", len(s2_train), s2_train.fragment_type.value_counts().to_dict(), flush=True)
    if (args.output / "S1_best.pth").exists() and args.resume_s1:
        model.load_state_dict(torch.load(args.output / "S1_best.pth", map_location="cpu", weights_only=True))
        print("resume S1", args.output / "S1_best.pth", flush=True)
        b1, p1 = None, args.output / "S1_best.pth"
    else:
        model, b1, p1 = train_phase(
            model, s1_train, s1_val, args.spectro, frames, device, 25, 1e-3, 7, "S1", args.output
        )
    print("start S2", flush=True)
    model, b2, p2 = train_phase(
        model, s2_train, s2_val, args.spectro, frames, device, 30, 2e-4, 10, "S2", args.output, use_type_weights=True
    )

    nes_val = s2_val
    nes_test = df[(df.origin == "zenodo_nes") & (df.split == "test")].reset_index(drop=True)
    src_val = df[(df.split == "val") & (df.origin.isin(["final", "rec72", "bap"]))].reset_index(drop=True)
    src_test = df[(df.origin.isin(["rec72", "sample_hn"])) & (df.split == "test")].reset_index(drop=True)
    pv = probs(model, nes_val, args.spectro, frames, device)
    pt = probs(model, nes_test, args.spectro, frames, device)
    psv = probs(model, src_val, args.spectro, frames, device)
    ps = probs(model, src_test, args.spectro, frames, device)
    yv = (nes_val.label == "bird").astype(int).to_numpy()
    yt = (nes_test.label == "bird").astype(int).to_numpy()
    ysv = (src_val.label == "bird").astype(int).to_numpy()
    ys = (src_test.label == "bird").astype(int).to_numpy()
    thr_nes = best_thr(yv, pv)
    thr_src = best_thr(ysv, psv)
    report = {
        "run": args.run,
        "agent_bird_weight": AGENT_BIRD_WEIGHT if args.run == "B" else None,
        "s1_best": b1 if b1 is not None else "resumed",
        "s2_best": b2,
        "weights_s2": str(p2),
        "n_train_used": int(len(df[df.split == "train"])),
        "nes_val_thr": thr_nes,
        "source_val_thr": thr_src,
        "nes_test@0.5": metrics_at(yt, pt, 0.5),
        "nes_test@nes_thr": metrics_at(yt, pt, thr_nes),
        "source_test@0.5": metrics_at(ys, ps, 0.5),
        "source_test@source_val_thr": metrics_at(ys, ps, thr_src),
        "norm": "field_per_band_mean/10_clip",
    }
    (args.output / "nn1_best.pth").write_bytes(p2.read_bytes())
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
