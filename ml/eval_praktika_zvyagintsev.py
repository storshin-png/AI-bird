"""
ML-010: проверка текущей NN1 field-norm на окнах практики Звягинцева.

Веса FP32 — data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth, из них выгружен
ml/models/nn1_fieldnorm/nn1_fieldnorm.espdl. Вход проходит field-norm из карточки модели.
Метки сравнения — предварительные метки автора по имени файла.
Обучение не выполняется.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from train_nn1 import NN1_DS_CNN  # noqa: E402
from train_nn1_fieldnorm import field_norm, load_raw  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def predict(model, rows, spec_dir: Path, frames: int) -> np.ndarray:
    out = []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(rows), 64):
            chunk = rows[i : i + 64]
            batch = np.stack([
                field_norm(load_raw(spec_dir / r["fragment_id"].replace(".wav", ".npy"), frames))
                for r in chunk
            ])
            logits = model(torch.from_numpy(batch[:, None]))
            out.append(torch.softmax(logits, 1)[:, 1].numpy())
    return np.concatenate(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="ML-010: NN1 field-norm на практике Звягинцева")
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_praktika_zvyagintsev.csv")
    parser.add_argument("--spec-dir", type=Path, default=REPO / "data/work_tmp/praktika_zvyagintsev/spec")
    parser.add_argument("--weights", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth")
    parser.add_argument("--output", type=Path, default=REPO / "ml/praktika_zvyagintsev_nn1_predictions.csv")
    parser.add_argument("--window-config", type=Path, default=REPO / "config/window_config.yaml")
    args = parser.parse_args()

    cfg = load_window_config(args.window_config)
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    rows = read_csv(args.manifest)

    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    prob = predict(model, rows, args.spec_dir, frames)

    fields = [
        "fragment_id", "source_file", "start_ms", "rms", "author_label",
        "planned_split", "holdout_nn1", "source_sr", "p_bird",
        "pred_0.5", "pred_0.39", "pred_0.85",
    ]
    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row, p in zip(rows, prob):
            writer.writerow({
                "fragment_id": row["fragment_id"],
                "source_file": row["source_file"],
                "start_ms": row["start_ms"],
                "rms": row["rms"],
                "author_label": row["author_label"],
                "planned_split": row["planned_split"],
                "holdout_nn1": row["holdout_nn1"],
                "source_sr": row["source_sr"],
                "p_bird": f"{float(p):.6f}",
                "pred_0.5": "bird" if p >= 0.5 else "no_bird",
                "pred_0.39": "bird" if p >= 0.39 else "no_bird",
                "pred_0.85": "bird" if p >= 0.85 else "no_bird",
            })

    groups = defaultdict(list)
    for row, p in zip(rows, prob):
        groups[row["source_file"]].append((row, float(p)))
    for name in sorted(groups):
        items = groups[name]
        share = np.mean([p >= 0.5 for _, p in items])
        print(f"{name}\t{items[0][0]['author_label']}\t{len(items)}\t{share:.3f}\t{items[0][0]['planned_split']}")
    print(f"predictions: {args.output}")


if __name__ == "__main__":
    main()
