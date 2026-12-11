"""
Разбор метрик NN1 по сплиту, origin, записи и типу помехи.

Нормализация и подгонка кадров — как в train_nn1.BirdSpectrogramDataset.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from train_nn1 import NN1_DS_CNN
from window_config import load_window_config


def load_spec(path: Path, frames: int) -> np.ndarray:
    spec = np.load(path).astype(np.float32)
    if spec.ndim == 3 and spec.shape[0] == 1:
        spec = spec[0]
    if spec.shape[-1] < frames:
        pad = frames - spec.shape[-1]
        spec = np.pad(spec, ((0, 0), (0, pad)), constant_values=float(spec.min()))
    spec = spec[..., :frames]
    std = spec.std()
    return (spec - spec.mean()) / std if std > 1e-8 else spec - spec.mean()


def summarize(y: np.ndarray, p: np.ndarray) -> dict:
    tp = int(((y == 1) & (p == 1)).sum())
    fp = int(((y == 0) & (p == 1)).sum())
    tn = int(((y == 0) & (p == 0)).sum())
    fn = int(((y == 1) & (p == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "n": int(len(y)), "bird": int((y == 1).sum()), "no_bird": int((y == 0).sum()),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
        "fp_rate": round(fp / (fp + tn), 3) if fp + tn else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Метрики NN1 по группам")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--spectro", required=True)
    parser.add_argument("--weights", required=True)
    parser.add_argument("--output", required=True, help="JSON с разбором")
    args = parser.parse_args()

    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1

    df = pd.read_csv(args.manifest, keep_default_na=False)
    df = df[df["split"].isin(["train", "val", "test"])].reset_index(drop=True)

    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    model.eval()

    preds = []
    spectro = Path(args.spectro)
    with torch.no_grad():
        for start in range(0, len(df), 64):
            chunk = df.iloc[start : start + 64]
            batch = np.stack(
                [load_spec(spectro / fid.replace(".wav", ".npy"), frames) for fid in chunk["fragment_id"]]
            )
            logits = model(torch.from_numpy(batch[:, np.newaxis]))
            preds.extend(logits.argmax(1).tolist())
    df["pred"] = preds
    df["y"] = (df["label"] == "bird").astype(int)

    def group(keys: list[str]) -> dict:
        out = {}
        for key, part in df.groupby(keys):
            name = "/".join(map(str, key)) if isinstance(key, tuple) else str(key)
            out[name] = summarize(part["y"].to_numpy(), part["pred"].to_numpy())
        return out

    hn = df[df["fragment_type"].astype(str).str.startswith("hn_")]
    report = {
        "by_split": group(["split"]),
        "by_split_origin": group(["split", "origin"]),
        "test_by_record": {
            k: v for k, v in group(["split", "source_file"]).items() if k.startswith("test/")
        },
        "hn_by_split_type": defaultdict(dict),
    }
    for (split, ftype), part in hn.groupby(["split", "fragment_type"]):
        report["hn_by_split_type"][f"{split}/{ftype}"] = summarize(
            part["y"].to_numpy(), part["pred"].to_numpy()
        )

    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for section in ("by_split", "by_split_origin", "hn_by_split_type", "test_by_record"):
        print(f"== {section}")
        for name, row in report[section].items():
            print(f"  {name}: {row}")


if __name__ == "__main__":
    main()
