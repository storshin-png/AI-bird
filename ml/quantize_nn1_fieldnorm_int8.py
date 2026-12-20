"""
ML-009: field-norm NN1 → ONNX → ESP-DL INT8 (esp-ppq, post-training quantization).

Как ML-006 (ml/quantize_nn1_int8.py), но вход — field-norm из train_nn1_fieldnorm.field_norm:
x = clip((s - mean по мел-полосе по времени) / 10, -3, 4).
Калибровка только из train/val манифеста с метками ORN. Test в калибровку не входит.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from quantize_nn1_int8 import (  # noqa: E402
    INPUT_SHAPE,
    count_macs,
    metrics,
    pick_calibration,
    quantize,
    softmax_bird,
)
from train_nn1 import NN1_DS_CNN  # noqa: E402
from train_nn1_fieldnorm import best_thr, field_norm, load_raw  # noqa: E402
from window_config import load_window_config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def load_window(path: Path, frames: int) -> tuple[np.ndarray, np.ndarray]:
    raw = load_raw(path, frames)
    return raw, field_norm(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description="NN1 field-norm → ESP-DL INT8")
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_nes_fieldnorm_orn.csv")
    parser.add_argument("--spectro", type=Path, default=REPO / "data/work_tmp/nn1_nes_fieldnorm/spec")
    parser.add_argument("--weights", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth")
    parser.add_argument("--out-dir", type=Path, default=REPO / "ml/models/nn1_fieldnorm")
    parser.add_argument("--work-dir", type=Path, default=REPO / "data/work_tmp/nn1_fieldnorm_orn/int8")
    parser.add_argument("--calib", type=int, default=400)
    parser.add_argument("--target", default="esp32s3")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--calib-algo", default="percentile", choices=["kl", "minmax", "percentile", "mse"])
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
    df = df[df["split"].isin(["train", "val", "test"]) & df["label"].isin(["bird", "no_bird"])].reset_index(drop=True)

    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    model.eval()

    onnx_path = args.work_dir / "nn1_fieldnorm_fp32.onnx"
    torch.onnx.export(
        model, torch.zeros(INPUT_SHAPE), str(onnx_path), input_names=["input"], output_names=["logits"],
        opset_version=13, dynamo=False,
    )

    calib = pick_calibration(df, args.calib, args.seed)
    if (calib["split"] == "test").any():
        raise SystemExit("test попал в калибровку")
    calib_inputs = [
        torch.from_numpy(load_window(args.spectro / f.replace(".wav", ".npy"), frames)[1][None, None])
        for f in calib["fragment_id"]
    ]

    setting = QuantizationSettingFactory.espdl_setting(8)
    setting.quantize_activation_setting.calib_algorithm = args.calib_algo
    espdl_path = args.out_dir / "nn1_fieldnorm.espdl"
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
        verbose=0,
    )
    executor = TorchExecutor(graph=graph, device="cpu")
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    nes_val = (df.origin == "zenodo_nes") & (df.split == "val")
    nes_test = (df.origin == "zenodo_nes") & (df.split == "test")
    src_test = df.origin.isin(["rec72", "sample_hn"]) & (df.split == "test")
    eval_mask = (nes_val | nes_test | src_test).to_numpy()
    eval_df = df[eval_mask].reset_index(drop=True)

    logits = {"fp32": [], "onnx": [], "int8": []}
    raws, norms = {}, {}
    for start in range(0, len(eval_df), 64):
        chunk = eval_df.iloc[start : start + 64]
        wins = [load_window(args.spectro / f.replace(".wav", ".npy"), frames) for f in chunk.fragment_id]
        for fid, (raw, norm) in zip(chunk.fragment_id, wins):
            raws[fid], norms[fid] = raw, norm
        batch = np.stack([w[1] for w in wins])[:, None]
        x = torch.from_numpy(batch)
        with torch.no_grad():
            logits["fp32"].append(model(x).numpy())
        # ONNX экспортирован с фиксированным батчем 1
        logits["onnx"].append(np.concatenate([sess.run(None, {"input": batch[i : i + 1]})[0] for i in range(len(batch))]))
        for i in range(len(batch)):
            logits["int8"].append(executor.forward(inputs=x[i : i + 1])[0].detach().numpy())
    logits = {k: np.concatenate(v) for k, v in logits.items()}
    pbird = {k: softmax_bird(v) for k, v in logits.items()}

    y = (eval_df.label == "bird").astype(int).to_numpy()
    m_val = ((eval_df.origin == "zenodo_nes") & (eval_df.split == "val")).to_numpy()
    m_nes = ((eval_df.origin == "zenodo_nes") & (eval_df.split == "test")).to_numpy()
    m_src = (eval_df.origin.isin(["rec72", "sample_hn"]) & (eval_df.split == "test")).to_numpy()

    result = {
        "norm": "field_per_band_mean/10_clip[-3,4]",
        "ptq": {"calib_algo": args.calib_algo},
        "calibration": {
            "windows": len(calib),
            "splits": calib["split"].value_counts().to_dict(),
            "origins": calib["origin"].value_counts().to_dict(),
            "test_windows": int((calib["split"] == "test").sum()),
        },
    }
    for name in ("fp32", "onnx", "int8"):
        thr_nes = best_thr(y[m_val], pbird[name][m_val])
        thr_src = best_thr(y[m_src], pbird[name][m_src])
        result[name] = {
            "nes_val@0.5": metrics(y[m_val], pbird[name][m_val], 0.5),
            "nes_test@0.5": metrics(y[m_nes], pbird[name][m_nes], 0.5),
            "nes_val_best_threshold": round(thr_nes, 3),
            "nes_test@nes_val_thr": metrics(y[m_nes], pbird[name][m_nes], thr_nes),
            "source_test@0.5": metrics(y[m_src], pbird[name][m_src], 0.5),
            "source_best_threshold": round(thr_src, 3),
            "source_test@source_thr": metrics(y[m_src], pbird[name][m_src], thr_src),
        }

    def agree(a: str, b: str, mask: np.ndarray, thr: float = 0.5) -> float:
        return round(float(((pbird[a][mask] >= thr) == (pbird[b][mask] >= thr)).mean()), 4)

    result["agreement@0.5"] = {
        "nes_test_int8_vs_fp32": agree("int8", "fp32", m_nes),
        "source_test_int8_vs_fp32": agree("int8", "fp32", m_src),
        "nes_val_int8_vs_fp32": agree("int8", "fp32", m_val),
        "nes_test_onnx_vs_fp32": agree("onnx", "fp32", m_nes),
        "source_test_onnx_vs_fp32": agree("onnx", "fp32", m_src),
    }
    result["max_abs_logit_diff_onnx_vs_fp32"] = float(np.abs(logits["onnx"] - logits["fp32"]).max())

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

    qin = qinfo(list(graph.inputs.keys())[0], True)
    qout = qinfo(list(graph.outputs.keys())[0], False)
    result["input_quant"], result["output_quant"] = qin, qout

    # Golden vectors: NES-test bird / no_bird (метки ORN) и Source-test bird / помехи.
    gdir = args.out_dir / "golden_vectors"
    gdir.mkdir(exist_ok=True)
    rng = random.Random(args.seed)
    src_bird_recs = set(eval_df.loc[m_src & (eval_df.label == "bird").to_numpy(), "source_file"])
    groups = [
        ("nes_bird", m_nes & (eval_df.label == "bird").to_numpy(), 5),
        ("nes_no_bird", m_nes & (eval_df.label == "no_bird").to_numpy(), 5),
        ("source_bird", m_src & (eval_df.label == "bird").to_numpy(), 4),
        ("source_no_bird_in_bird_record",
         m_src & (eval_df.label == "no_bird").to_numpy() & eval_df.source_file.isin(src_bird_recs).to_numpy(), 3),
        ("source_noise",
         m_src & (eval_df.label == "no_bird").to_numpy() & ~eval_df.source_file.isin(src_bird_recs).to_numpy(), 3),
    ]
    pick: list[tuple[int, str]] = []
    for kind, cond, k in groups:
        ids = list(eval_df.index[cond])
        rng.shuffle(ids)
        pick.extend((i, kind) for i in ids[:k])

    index_rows = []
    for n, (i, kind) in enumerate(pick):
        row = eval_df.loc[i]
        fid = row["fragment_id"]
        x = torch.from_numpy(norms[fid][None, None])
        out = executor.forward(inputs=x)[0].detach().numpy()[0]
        q_in = quantize(norms[fid], qin)
        q_out = quantize(out, qout)
        deq = ((q_in.astype(np.float32) - qin["zero_point"]) * qin["scale"])[None, None]
        out_from_q = executor.forward(inputs=torch.from_numpy(deq))[0].detach().numpy()[0]
        if not np.allclose(out_from_q, out):
            raise SystemExit(f"golden {fid}: выход по квантованному входу расходится с эмуляцией")
        stem = f"{n:02d}"
        np.save(gdir / f"{stem}_logmel.npy", raws[fid])
        np.save(gdir / f"{stem}_input_norm.npy", norms[fid])
        np.save(gdir / f"{stem}_input_int8.npy", q_in)
        np.save(gdir / f"{stem}_output_int8.npy", q_out)
        index_rows.append({
            "id": stem, "fragment_id": fid, "source_file": row["source_file"], "origin": row["origin"],
            "label": row["label"], "kind": kind, "fragment_type": row["fragment_type"],
            "logit_no_bird_int8": int(q_out[0]), "logit_bird_int8": int(q_out[1]),
            "p_bird_int8": round(float(softmax_bird(out[None])[0]), 4),
            "decision_int8@0.5": "bird" if out[1] > out[0] else "no_bird",
        })
    pd.DataFrame(index_rows).to_csv(gdir / "index.csv", index=False, lineterminator="\n")

    for extra in (".info", ".json"):
        side = espdl_path.with_suffix(extra)
        if side.exists():
            side.replace(args.work_dir / side.name)

    size = espdl_path.stat().st_size
    result["model"] = {
        "file": espdl_path.name, "bytes": size, "kb": round(size / 1024, 1),
        "sha256": hashlib.sha256(espdl_path.read_bytes()).hexdigest(),
        "params": sum(p.numel() for p in model.parameters()),
        "macs": count_macs(model),
        "target": args.target,
    }
    (args.work_dir / "quant_report.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
