"""
ML-006: NN1 → ONNX → ESP-DL INT8 (esp-ppq, post-training quantization).

Калибровка только из train/val. Проверка FP32 / ONNX / INT8 на test ML-005.
Нормализация входа — как в train_nn1.BirdSpectrogramDataset: z-score окна.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from train_nn1 import NN1_DS_CNN
from window_config import load_window_config

REPO = Path(__file__).resolve().parents[1]
INPUT_SHAPE = [1, 1, 128, 216]


def load_window(path: Path, frames: int) -> tuple[np.ndarray, np.ndarray]:
    raw = np.load(path).astype(np.float32)
    if raw.ndim == 3 and raw.shape[0] == 1:
        raw = raw[0]
    if raw.shape[-1] < frames:
        raw = np.pad(raw, ((0, 0), (0, frames - raw.shape[-1])), constant_values=float(raw.min()))
    raw = raw[..., :frames]
    std = raw.std()
    norm = (raw - raw.mean()) / std if std > 1e-8 else raw - raw.mean()
    return raw, norm.astype(np.float32)


def metrics(y: np.ndarray, prob: np.ndarray, thr: float) -> dict:
    p = (prob >= thr).astype(int)
    tp = int(((y == 1) & (p == 1)).sum())
    fp = int(((y == 0) & (p == 1)).sum())
    tn = int(((y == 0) & (p == 0)).sum())
    fn = int(((y == 1) & (p == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"threshold": round(thr, 3), "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4), "fp": fp, "no_bird": fp + tn, "tp": tp, "fn": fn}


def best_threshold(y: np.ndarray, prob: np.ndarray) -> float:
    grid = np.linspace(0.05, 0.95, 91)
    return float(max(grid, key=lambda t: (metrics(y, prob, t)["f1"], -abs(t - 0.5))))


def softmax_bird(logits: np.ndarray) -> np.ndarray:
    z = logits - logits.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e[:, 1] / e.sum(axis=1)


def pick_calibration(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    pool = df[df["split"].isin(["train", "val"])].copy()
    pool["stratum"] = np.where(
        pool["fragment_type"].astype(str).str.startswith("hn_"),
        pool["fragment_type"].astype(str),
        pool["origin"] + "/" + pool["label"],
    )
    rng = random.Random(seed)
    strata = sorted(pool["stratum"].unique())
    per = max(1, n // len(strata))
    picked = []
    for s in strata:
        idx = list(pool.index[pool["stratum"] == s])
        rng.shuffle(idx)
        picked.extend(idx[:per])
    rest = [i for i in pool.index if i not in set(picked)]
    rng.shuffle(rest)
    picked.extend(rest[: max(0, n - len(picked))])
    return pool.loc[picked]


def quantize(x: np.ndarray, q: dict) -> np.ndarray:
    """INT8 по правилу ESP-DL: round half up, затем насыщение."""
    return np.clip(np.floor(x / q["scale"] + 0.5) + q["zero_point"], q["qmin"], q["qmax"]).astype(np.int8)


def count_macs(model: torch.nn.Module) -> dict:
    per_layer: dict[str, int] = {}

    def hook(name: str):
        def fn(mod, inp, out):
            if isinstance(mod, torch.nn.Conv2d):
                k = mod.kernel_size[0] * mod.kernel_size[1] * mod.in_channels // mod.groups
                per_layer[name] = int(out.numel() * k)
            else:
                per_layer[name] = int(mod.in_features * mod.out_features)
        return fn

    handles = [m.register_forward_hook(hook(n)) for n, m in model.named_modules()
               if isinstance(m, (torch.nn.Conv2d, torch.nn.Linear))]
    with torch.no_grad():
        model(torch.zeros(INPUT_SHAPE))
    for h in handles:
        h.remove()
    return {"total_macs": sum(per_layer.values()), "per_layer": per_layer}


def main() -> None:
    parser = argparse.ArgumentParser(description="NN1 → ESP-DL INT8")
    parser.add_argument("--manifest", type=Path, default=REPO / "data" / "fragments" / "manifest_nn1_full.csv")
    parser.add_argument("--spectro", type=Path, default=REPO / "data" / "work_tmp" / "nn1_full" / "spec")
    parser.add_argument("--weights", type=Path, default=REPO / "data" / "work_tmp" / "nn1_full" / "model" / "nn1_best.pth")
    parser.add_argument("--out-dir", type=Path, default=REPO / "ml" / "models" / "nn1_int8")
    parser.add_argument("--work-dir", type=Path, default=REPO / "data" / "work_tmp" / "nn1_int8")
    parser.add_argument("--calib", type=int, default=400)
    parser.add_argument("--target", default="esp32s3")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--calib-algo", default="percentile", choices=["kl", "minmax", "percentile", "mse"])
    parser.add_argument("--equalization", action="store_true")
    parser.add_argument("--tqt-steps", type=int, default=0, help=">0 — донастройка шагов квантования (TQT) на калибровке")
    args = parser.parse_args()

    from esp_ppq.api import QuantizationSettingFactory, espdl_quantize_onnx
    from esp_ppq.executor import TorchExecutor
    import onnxruntime as ort

    cfg = load_window_config()
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    if [128, frames] != INPUT_SHAPE[2:]:
        raise SystemExit(f"вход {frames} кадров не совпадает с {INPUT_SHAPE}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(args.manifest, keep_default_na=False)
    df = df[df["split"].isin(["train", "val", "test"])].reset_index(drop=True)

    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    model.eval()

    # --- ONNX ---
    onnx_path = args.work_dir / "nn1_fp32.onnx"
    torch.onnx.export(
        model, torch.zeros(INPUT_SHAPE), str(onnx_path), input_names=["input"], output_names=["logits"],
        opset_version=13, dynamo=False,
    )

    # --- Калибровка ---
    calib = pick_calibration(df, args.calib, args.seed)
    calib_inputs = [
        torch.from_numpy(load_window(args.spectro / f.replace(".wav", ".npy"), frames)[1][None, None])
        for f in calib["fragment_id"]
    ]

    setting = QuantizationSettingFactory.espdl_setting(8)
    setting.quantize_activation_setting.calib_algorithm = args.calib_algo
    if args.equalization:
        setting.equalization = True
        setting.equalization_setting.opt_level = 1
        setting.equalization_setting.iterations = 10
        setting.equalization_setting.value_threshold = 0.5
    if args.tqt_steps > 0:
        setting.tqt_optimization = True
        setting.tqt_optimization_setting.steps = args.tqt_steps
        setting.tqt_optimization_setting.collecting_device = "cpu"

    espdl_path = args.out_dir / "nn1.espdl"
    graph = espdl_quantize_onnx(
        setting=setting,
        onnx_import_file=str(onnx_path),
        espdl_export_file=str(espdl_path),
        calib_dataloader=calib_inputs,
        calib_steps=len(calib_inputs),
        input_shape=INPUT_SHAPE,
        target=args.target,
        num_of_bits=8,
        collate_fn=lambda x: x.to("cpu"),
        device="cpu",
        error_report=True,
        skip_export=False,
        export_test_values=False,
        verbose=1,
    )
    executor = TorchExecutor(graph=graph, device="cpu")
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    # --- Прогон FP32 / ONNX / INT8 на val и test ---
    eval_df = df[df["split"].isin(["val", "test"])].reset_index(drop=True)
    probs = {"fp32": [], "onnx": [], "int8": []}
    raws, norms = {}, {}
    for fid in eval_df["fragment_id"]:
        raw, norm = load_window(args.spectro / fid.replace(".wav", ".npy"), frames)
        x = torch.from_numpy(norm[None, None])
        with torch.no_grad():
            probs["fp32"].append(model(x).numpy())
        probs["onnx"].append(sess.run(None, {"input": norm[None, None]})[0])
        probs["int8"].append(executor.forward(inputs=x)[0].detach().numpy())
        raws[fid], norms[fid] = raw, norm
    logits = {k: np.concatenate(v) for k, v in probs.items()}
    pbird = {k: softmax_bird(v) for k, v in logits.items()}

    y = (eval_df["label"] == "bird").astype(int).to_numpy()
    is_val = (eval_df["split"] == "val").to_numpy()
    is_test = ~is_val
    bird_recs = set(eval_df.loc[eval_df["label"] == "bird", "source_file"])
    clean_noise = is_test & ~eval_df["source_file"].isin(bird_recs).to_numpy()

    result = {"ptq": {"calib_algo": args.calib_algo, "equalization": args.equalization, "tqt_steps": args.tqt_steps},
              "calibration": {"windows": len(calib), "splits": calib["split"].value_counts().to_dict(),
                              "strata": calib["fragment_type"].where(
                                  calib["fragment_type"].astype(str).str.startswith("hn_"),
                                  calib["origin"] + "/" + calib["label"]).value_counts().to_dict()}}
    for name in ("fp32", "onnx", "int8"):
        thr = best_threshold(y[is_val], pbird[name][is_val])
        result[name] = {
            "val@0.5": metrics(y[is_val], pbird[name][is_val], 0.5),
            "test@0.5": metrics(y[is_test], pbird[name][is_test], 0.5),
            "val_best_threshold": round(thr, 3),
            "test@val_best": metrics(y[is_test], pbird[name][is_test], thr),
            "clean_noise_fp@0.5": int((pbird[name][clean_noise] >= 0.5).sum()),
            "clean_noise_windows": int(clean_noise.sum()),
        }
    def agree(a: str, b: str, mask: np.ndarray) -> float:
        return round(float(((pbird[a][mask] >= 0.5) == (pbird[b][mask] >= 0.5)).mean()), 4)

    result["agreement_val@0.5"] = {"int8_vs_fp32": agree("int8", "fp32", is_val)}
    result["agreement_test@0.5"] = {"int8_vs_fp32": agree("int8", "fp32", is_test),
                                     "onnx_vs_fp32": agree("onnx", "fp32", is_test)}
    result["max_abs_logit_diff_onnx_vs_fp32"] = float(np.abs(logits["onnx"] - logits["fp32"]).max())

    # --- Параметры квантования входа и выхода ---
    def qinfo(var_name: str, is_input: bool) -> dict:
        var = graph.variables[var_name]
        if is_input:
            op = var.dest_ops[0]
            conf = op.config.input_quantization_config[op.inputs.index(var)]
        else:
            op = var.source_op
            conf = op.config.output_quantization_config[op.outputs.index(var)]
        scale = float(conf.scale.flatten()[0])
        return {"scale": scale, "exponent": int(round(np.log2(scale))), "zero_point": int(conf.offset.flatten()[0]),
                "bits": conf.num_of_bits, "qmin": conf.quant_min, "qmax": conf.quant_max,
                "rounding": str(conf.rounding)}

    in_name, out_name = graph.inputs and list(graph.inputs.keys())[0], list(graph.outputs.keys())[0]
    qin, qout = qinfo(in_name, True), qinfo(out_name, False)
    result["input_quant"], result["output_quant"] = qin, qout

    # --- Golden vectors ---
    gdir = args.out_dir / "golden_vectors"
    gdir.mkdir(exist_ok=True)
    test_df = eval_df[is_test].copy()
    test_df["p_int8"] = pbird["int8"][is_test]
    rng = random.Random(args.seed)
    pick = []
    for cond, k in (((test_df["label"] == "bird"), 7),
                    ((test_df["label"] == "no_bird") & test_df["source_file"].isin(bird_recs), 6),
                    ((test_df["label"] == "no_bird") & ~test_df["source_file"].isin(bird_recs), 7)):
        ids = list(test_df.index[cond])
        rng.shuffle(ids)
        pick.extend(ids[:k])
    index_rows = []
    for n, i in enumerate(pick):
        row = eval_df.loc[i]
        fid = row["fragment_id"]
        x = torch.from_numpy(norms[fid][None, None])
        out = executor.forward(inputs=x)[0].detach().numpy()[0]
        q_in = quantize(norms[fid], qin)
        q_out = quantize(out, qout)
        out_from_q = executor.forward(inputs=torch.from_numpy(
            ((q_in.astype(np.float32) - qin["zero_point"]) * qin["scale"])[None, None]))[0].detach().numpy()[0]
        if not np.allclose(out_from_q, out):
            raise SystemExit(f"golden {fid}: выход по квантованному входу расходится с эмуляцией")
        stem = f"{n:02d}"
        np.save(gdir / f"{stem}_logmel.npy", raws[fid])
        np.save(gdir / f"{stem}_input_norm.npy", norms[fid])
        np.save(gdir / f"{stem}_input_int8.npy", q_in)
        np.save(gdir / f"{stem}_output_int8.npy", q_out)
        index_rows.append({
            "id": stem, "fragment_id": fid, "source_file": row["source_file"], "label": row["label"],
            "kind": "bird" if row["label"] == "bird" else (
                "noise" if row["source_file"] not in bird_recs else "no_bird_in_bird_record"),
            "fragment_type": row["fragment_type"],
            "logit_no_bird_int8": int(q_out[0]), "logit_bird_int8": int(q_out[1]),
            "p_bird_int8": round(float(softmax_bird(out[None])[0]), 4),
            "decision_int8@0.5": "bird" if out[1] > out[0] else "no_bird",
        })
    pd.DataFrame(index_rows).to_csv(gdir / "index.csv", index=False)

    for extra in (".info", ".json"):
        side = espdl_path.with_suffix(extra)
        if side.exists():
            side.replace(args.work_dir / side.name)

    size = espdl_path.stat().st_size
    result["model"] = {"file": espdl_path.name, "bytes": size, "kb": round(size / 1024, 1),
                       "sha256": hashlib.sha256(espdl_path.read_bytes()).hexdigest(),
                       "params": sum(p.numel() for p in model.parameters()),
                       "macs": count_macs(model),
                       "target": args.target}
    (args.work_dir / "quant_report.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
