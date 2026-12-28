"""
ML-011: сравнение ML-009, прогона A и прогона B на одних test.

Порог NES — лучший F1 на NES-val. Порог Source — лучший F1 на Source-val.
Test в выборе порога не участвует.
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
from train_nn1_fieldnorm import best_thr, field_norm, load_raw  # noqa: E402
from train_nn1_orn003 import find_spec, probs  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
HOLDOUT = {
    "аист_белый": ["аист_белый"],
    "большой_пестрый_дятел": ["большой_пестрый_дятел", "bolshoy_pestr_dyatel"],
    "коростель": ["коростель"],
    "свиристель": ["свиристель"],
    "ворон": ["ворон", "voron"],
    "кукушка": ["кукушка"],
}


def metrics_at(y, p, thr):
    m = summarize(y, (p >= thr).astype(int))
    m["threshold"] = round(float(thr), 3)
    return m


def load_model(path: Path):
    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return model


def bird_share(rows: pd.DataFrame, p: np.ndarray, thr: float) -> dict:
    bird = rows.label == "bird"
    n = int(bird.sum())
    hit = int(((p >= thr) & bird.to_numpy()).sum()) if n else 0
    return {"n_bird": n, "called_bird": hit, "share": round(hit / n, 3) if n else None}


def evaluate(model, man: pd.DataFrame, base_ids: dict, spectro, frames, queue: pd.DataFrame) -> dict:
    nes_val = man[(man.origin == "zenodo_nes") & (man.split == "val")].reset_index(drop=True)
    nes_test = man[man.fragment_id.isin(base_ids["nes_test"])].reset_index(drop=True)
    src_val = man[(man.split == "val") & (man.origin.isin(["final", "rec72", "bap"]))].reset_index(drop=True)
    src_test = man[man.fragment_id.isin(base_ids["source_test"])].reset_index(drop=True)

    pv = probs(model, nes_val, spectro, frames, torch.device("cpu"))
    pt = probs(model, nes_test, spectro, frames, torch.device("cpu"))
    psv = probs(model, src_val, spectro, frames, torch.device("cpu"))
    ps = probs(model, src_test, spectro, frames, torch.device("cpu"))
    yv = (nes_val.label == "bird").astype(int).to_numpy()
    yt = (nes_test.label == "bird").astype(int).to_numpy()
    ysv = (src_val.label == "bird").astype(int).to_numpy()
    ys = (src_test.label == "bird").astype(int).to_numpy()
    thr_nes = best_thr(yv, pv)
    thr_src = best_thr(ysv, psv)

    # test практики: только окна, прослушанные орнитологом.
    # Дубли Sound sample лежат в манифесте под именами b_trjaso / berkut / bolshoy_pestr_dyatel.
    prak_test_sources = {
        "b_trjaso",
        "berkut",
        "bolshoy_pestr_dyatel",
        "свиристель",
        "белая_трясогузка",
        "беркут",
        "большой_пестрый_дятел",
    }
    prak_heard_queue = set(
        queue.loc[
            queue.comment.str.startswith("прослушано орнитологом")
            & queue.label_orn.isin(["bird", "no_bird"]),
            "queue_id",
        ]
    )
    prak_test = man[
        (man.split == "test")
        & (man.label_weight_source == "orn_heard")
        & (man.queue_id.isin(prak_heard_queue))
        & (
            (man.origin == "praktika_zvyagintsev")
            | man.source_file.isin(prak_test_sources)
        )
    ].reset_index(drop=True)

    prak_metrics = None
    if len(prak_test):
        pp = probs(model, prak_test, spectro, frames, torch.device("cpu"))
        yp = (prak_test.label == "bird").astype(int).to_numpy()
        prak_metrics = {
            "n": int(len(prak_test)),
            "@0.5": metrics_at(yp, pp, 0.5),
            "@nes_thr": metrics_at(yp, pp, thr_nes),
            "bird_share@0.5": bird_share(prak_test, pp, 0.5),
            "bird_share@nes_thr": bird_share(prak_test, pp, thr_nes),
        }

    holdout = {}
    for name, aliases in HOLDOUT.items():
        qrows = queue[queue.source_file.isin(aliases) | queue.fragment_id.str.contains("|".join(aliases))].copy()
        # окна очереди этой записи
        part = qrows[qrows.label_orn.isin(["bird", "no_bird"])].reset_index(drop=True)
        heard = part[part.comment.str.startswith("прослушано орнитологом")].reset_index(drop=True)
        use = heard if len(heard) else part
        if len(use) == 0:
            holdout[name] = {"n": 0, "note": "нет окон очереди"}
            continue
        # спектрограммы могли быть сохранены под fragment_id очереди
        tmp = use.rename(columns={"label_orn": "label"}).copy()
        tmp["fragment_id"] = use["fragment_id"]
        try:
            hp = probs(model, tmp, spectro, frames, torch.device("cpu"))
        except FileNotFoundError:
            holdout[name] = {"n": int(len(use)), "note": "нет спектрограммы"}
            continue
        holdout[name] = {
            "n": int(len(use)),
            "heard_only": bool(len(heard)),
            "bird_share@0.5": bird_share(tmp, hp, 0.5),
            "bird_share@nes_thr": bird_share(tmp, hp, thr_nes),
        }

    return {
        "nes_val_thr": round(float(thr_nes), 3),
        "source_val_thr": round(float(thr_src), 3),
        "nes_test@0.5": metrics_at(yt, pt, 0.5),
        "nes_test@nes_thr": metrics_at(yt, pt, thr_nes),
        "source_test@0.5": metrics_at(ys, ps, 0.5),
        "source_test@source_val_thr": metrics_at(ys, ps, thr_src),
        "praktika_test_heard": prak_metrics,
        "holdout_hard": holdout,
        "n_nes_test": int(len(nes_test)),
        "n_source_test": int(len(src_test)),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_orn003.csv")
    ap.add_argument("--base", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    ap.add_argument("--queue", type=Path, default=REPO / "data/annotation/orn_queue_all.csv")
    ap.add_argument("--spectro", type=Path, nargs="+", default=[
        REPO / "data/work_tmp/nn1_orn003/spec",
        REPO / "data/work_tmp/nn1_nes_fieldnorm/spec",
    ])
    ap.add_argument("--ml009", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth")
    ap.add_argument("--run-a", type=Path, default=REPO / "data/work_tmp/nn1_orn003/run_A/S2_best.pth")
    ap.add_argument("--run-b", type=Path, default=REPO / "data/work_tmp/nn1_orn003/run_B/S2_best.pth")
    ap.add_argument("--output", type=Path, default=REPO / "data/work_tmp/nn1_orn003/compare.json")
    args = ap.parse_args()

    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    man = pd.read_csv(args.manifest, keep_default_na=False)
    base = pd.read_csv(args.base, keep_default_na=False)
    queue = pd.read_csv(args.queue, keep_default_na=False)
    base_ids = {
        "nes_test": set(base.loc[(base.origin == "zenodo_nes") & (base.split == "test"), "fragment_id"]),
        "source_test": set(
            base.loc[(base.origin.isin(["rec72", "sample_hn"])) & (base.split == "test"), "fragment_id"]
        ),
    }
    result = {}
    for name, path in [("ml009", args.ml009), ("run_A", args.run_a), ("run_B", args.run_b)]:
        if not path.exists():
            result[name] = {"missing": str(path)}
            continue
        print("eval", name, path, flush=True)
        result[name] = evaluate(load_model(path), man, base_ids, args.spectro, frames, queue)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
