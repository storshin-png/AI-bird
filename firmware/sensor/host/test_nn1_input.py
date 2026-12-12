"""Нормализация, квантование и решение NN1 в C против golden_vectors из ML-006.

(1) NN_logmel -> C nn1_normalize_quantize -> сравнение с NN_input_norm и NN_input_int8.
(2) Вероятность и порог из NN_output_int8 против index.csv и формулы карточки.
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
GOLDEN = ROOT / "ml" / "models" / "nn1_int8" / "golden_vectors"


def decide_table(exe: Path, threshold: float) -> dict:
    out = subprocess.run([str(exe), "decide", str(threshold)], check=True, capture_output=True, text=True).stdout
    table = {}
    for line in out.splitlines():
        q0, q1, p, bird = line.split()
        table[(int(q0), int(q1))] = (float(p), int(bird))
    return table


def main() -> int:
    rows = list(csv.DictReader((GOLDEN / "index.csv").open(encoding="utf-8")))
    failed = False
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        exe, compiler = host_build.build(tmp_path)
        print(f"собрано: {compiler}")

        exact = 0
        norm_worst = 0.0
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
            bad = int(np.count_nonzero(got_q != want_q))
            if bad == 0:
                exact += 1
            else:
                failed = True
                print(f"golden {nn}: int8-вход не совпал в {bad} элементах")
        print(f"z-score + квантование C на NN_logmel: int8 совпал побайтно в {exact} из {len(rows)} окон; "
              f"max |norm C - NN_input_norm| = {norm_worst:.2e}")

        tables = {t: decide_table(exe, t) for t in (0.5, 0.64)}
        formula_bad = 0
        for t, table in tables.items():
            limit = math.log(t / (1 - t))
            for (q0, q1), (p, bird) in table.items():
                d = (q1 - q0) * 0.0625
                if abs(p - 1 / (1 + math.exp(-d))) > 1e-5 or bird != int(d > limit):
                    formula_bad += 1
        ties = tables[0.5][(-128, -128)][1]
        print(f"порог: {sum(len(t) for t in tables.values())} пар (q0, q1) при t = 0.5 и 0.64, "
              f"расхождений с формулой карточки {formula_bad}; при q1 == q0 и t = 0.5 решение «{'птица' if ties else 'нет'}»")
        failed |= formula_bad > 0

        decision_ok = 0
        p_worst = 0.0
        for row in rows:
            q = np.load(GOLDEN / f"{row['id']}_output_int8.npy")
            q0, q1 = int(q[0]), int(q[1])
            if (q0, q1) != (int(row["logit_no_bird_int8"]), int(row["logit_bird_int8"])):
                print(f"golden {row['id']}: npy {q0, q1} не равен index.csv")
                failed = True
            p = 1 / (1 + math.exp(-(q1 - q0) * 0.0625))
            bird = int((q1 - q0) * 0.0625 > 0)
            if (bird == 1) == (row["decision_int8@0.5"] == "bird"):
                decision_ok += 1
            p_worst = max(p_worst, abs(p - float(row["p_bird_int8"])))
        print(f"решение по NN_output_int8 при t = 0.5 совпало с index.csv в {decision_ok} из {len(rows)}; "
              f"max |p(q) - p_bird_int8| = {p_worst:.4f} (в index.csv p из float-выхода эмуляции)")
        failed |= decision_ok != len(rows)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
