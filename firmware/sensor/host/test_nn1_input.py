"""Field-norm, квантование и решение NN1 в C против golden_vectors из ML-009.

Эталон — ml/models/nn1_fieldnorm/golden_vectors/. Golden vectors прежней модели
ml/models/nn1_int8/ построены с z-score и эталоном для этой прошивки не служат.

(1) NN_logmel -> C nn1_normalize_quantize -> сравнение с NN_input_norm и NN_input_int8.
(2) Вероятность и порог из NN_output_int8 против index.csv и формулы карточки,
    включая dual-пороги INT8: поле 0.41 и клип 0.88.
Рантайм ESP-DL на хосте не собирается, поэтому выходы модели здесь не считаются.
"""

from __future__ import annotations

import csv
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import host_build

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "ml" / "models" / "nn1_fieldnorm" / "golden_vectors"
SCALE = 0.03125
THRESHOLDS = (0.5, 0.41, 0.88, 0.39, 0.85)


def field_norm(logmel: np.ndarray) -> np.ndarray:
    """Как field_norm в ml/train_nn1_fieldnorm.py."""
    x = (logmel - logmel.mean(axis=-1, keepdims=True)) / 10.0
    return np.clip(x, -3, 4).astype(np.float32)


def decide_table(exe: Path, threshold: float) -> dict:
    out = subprocess.run([str(exe), "decide", str(threshold)], check=True, capture_output=True, text=True).stdout
    table = {}
    for line in out.splitlines():
        q0, q1, p, bird = line.split()
        table[(int(q0), int(q1))] = (float(p), int(bird))
    return table


def main() -> int:
    if GOLDEN.parent.name != "nn1_fieldnorm":
        print("эталон должен быть из ml/models/nn1_fieldnorm/golden_vectors")
        return 1
    rows = list(csv.DictReader((GOLDEN / "index.csv").open(encoding="utf-8")))
    failed = False
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        exe, compiler = host_build.build(tmp_path)
        print(f"собрано: {compiler}")

        exact = 0
        norm_worst = 0.0
        ref_worst = 0.0
        for row in rows:
            nn = row["id"]
            logmel = np.load(GOLDEN / f"{nn}_logmel.npy").astype("<f4")
            src = tmp_path / f"{nn}.f32"
            logmel.tofile(src)
            subprocess.run([str(exe), "prep", str(src), str(tmp_path / f"{nn}_n.f32"), str(tmp_path / f"{nn}_q.i8")],
                           check=True)
            got_norm = np.fromfile(tmp_path / f"{nn}_n.f32", dtype="<f4").reshape(128, 216)
            got_q = np.fromfile(tmp_path / f"{nn}_q.i8", dtype=np.int8).reshape(128, 216)
            want_norm = np.load(GOLDEN / f"{nn}_input_norm.npy")
            want_q = np.load(GOLDEN / f"{nn}_input_int8.npy")
            norm_worst = max(norm_worst, float(np.max(np.abs(got_norm - want_norm))))
            ref_worst = max(ref_worst, float(np.max(np.abs(field_norm(logmel) - want_norm))))
            if got_norm.min() < -3.0 or got_norm.max() > 4.0:
                print(f"golden {nn}: field-norm вышел за [-3; 4]")
                failed = True
            bad = int(np.count_nonzero(got_q != want_q))
            if bad == 0:
                exact += 1
            else:
                failed = True
                print(f"golden {nn}: int8-вход не совпал в {bad} элементах")
        print(f"field-norm + квантование C на NN_logmel ({GOLDEN.relative_to(ROOT).as_posix()}): "
              f"int8 совпал побайтно в {exact} из {len(rows)} окон; "
              f"max |norm C - NN_input_norm| = {norm_worst:.2e}; "
              f"max |field_norm numpy - NN_input_norm| = {ref_worst:.2e}")
        if norm_worst > 1e-6 or ref_worst > 1e-6:
            failed = True

        tables = {t: decide_table(exe, t) for t in THRESHOLDS}
        formula_bad = 0
        for t, table in tables.items():
            limit = math.log(t / (1 - t))
            for (q0, q1), (p, bird) in table.items():
                d = (q1 - q0) * SCALE
                if abs(p - 1 / (1 + math.exp(-d))) > 1e-5 or bird != int(d > limit):
                    formula_bad += 1
        ties = tables[0.5][(-128, -128)][1]
        print(f"порог: {sum(len(t) for t in tables.values())} пар (q0, q1) при t = "
              f"{', '.join(str(t) for t in THRESHOLDS)}, расхождений с формулой карточки и scale 0.03125: "
              f"{formula_bad}; при q1 == q0 и t = 0.5 решение «{'птица' if ties else 'нет'}»")
        failed |= formula_bad > 0

        # Условия карточки по квантованным логитам для dual-порогов INT8.
        card_rules = {
            0.5: lambda d: d > 0,
            0.41: lambda d: d >= -11.6,
            0.88: lambda d: d >= 63.8,
        }
        rule_bad = 0
        for t, rule in card_rules.items():
            for (q0, q1), (_, bird) in tables[t].items():
                if bird != int(rule(q1 - q0)):
                    rule_bad += 1
        print(f"решение INT8 по правилам карточки q[1] > q[0], q[1] - q[0] >= -11.6 (0.41), "
              f">= 63.8 (0.88): расхождений {rule_bad}")
        failed |= rule_bad > 0

        decision_ok = 0
        p_worst = 0.0
        for row in rows:
            q = np.load(GOLDEN / f"{row['id']}_output_int8.npy")
            q0, q1 = int(q[0]), int(q[1])
            if (q0, q1) != (int(row["logit_no_bird_int8"]), int(row["logit_bird_int8"])):
                print(f"golden {row['id']}: npy {q0, q1} не равен index.csv")
                failed = True
            p = 1 / (1 + math.exp(-(q1 - q0) * SCALE))
            bird = int((q1 - q0) * SCALE > 0)
            if (bird == 1) == (row["decision_int8@0.5"] == "bird"):
                decision_ok += 1
            p_worst = max(p_worst, abs(p - float(row["p_bird_int8"])))
        print(f"решение по NN_output_int8 при t = 0.5 совпало с index.csv в {decision_ok} из {len(rows)}; "
              f"max |p(q) - p_bird_int8| = {p_worst:.4f}")
        failed |= decision_ok != len(rows)
        if p_worst > 5e-4:
            print("вероятность по scale 0.03125 расходится с p_bird_int8 в index.csv")
            failed = True

        for t in (0.41, 0.88):
            same = 0
            birds = 0
            for row in rows:
                q = np.load(GOLDEN / f"{row['id']}_output_int8.npy")
                q0, q1 = int(q[0]), int(q[1])
                c = tables[t][(q0, q1)][1]
                birds += c
                same += int(c == int(1 / (1 + math.exp(-(q1 - q0) * SCALE)) >= t))
            print(f"golden при dual-пороге INT8 {t}, решение C: окон «птица» {birds} из {len(rows)}, "
                  f"совпало с p >= t в {same} из {len(rows)}")
            failed |= same != len(rows)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
