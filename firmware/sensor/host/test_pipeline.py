"""Конвейер датчика на хосте: кольцо, окна, склейка событий, WAV с pre-roll, events.jsonl, windows.csv.

Выходы NN1 подставляются из заранее заданной последовательности (ESP-DL на хосте не собирается).
Звук — шум во временном каталоге, в git не попадает.
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
import tempfile
import uuid
import wave
from pathlib import Path

import numpy as np

import host_build

RATE = 44100
SECONDS = 40
EVENT = 10 * RATE
MVP_FIELDS = ["timestamp_utc", "device_id", "battery_v", "temperature_c", "bird_flag", "bird_probability",
              "azimuth_geo_deg", "azimuth_confidence", "track_id", "quality_flag"]

# окно k (с 1) начинается в (k - 1) с; значение — (q_no_bird, q_bird)
BIRD = {4: (-40, 40), 5: (-60, 60), 6: (-30, 30), 10: (-20, 20), 13: (-50, 50), 20: (0, 5), 25: (7, 7), 30: (-45, 45)}


def p_of(q: tuple[int, int]) -> float:
    return 1 / (1 + math.exp(-(q[1] - q[0]) * 0.0625))


def expected_events(threshold: float) -> list[dict]:
    second = {"start": 11 * RATE, "trigger": 12 * RATE, "first": 13, "last": 13, "bird_windows": 1,
              "p": p_of(BIRD[13])}
    if threshold < p_of(BIRD[20]):
        second.update(last=20, bird_windows=2)
    return [
        {"start": 1 * RATE, "trigger": 3 * RATE, "first": 4, "last": 10, "bird_windows": 4, "p": p_of(BIRD[5])},
        second,
        {"start": 27 * RATE, "trigger": 29 * RATE, "first": 30, "last": 30, "bird_windows": 1, "p": p_of(BIRD[30])},
    ]


def run(exe: Path, tmp: Path, pcm: np.ndarray, threshold: float) -> list[str]:
    errors: list[str] = []
    out_dir = tmp / f"out_{threshold}"
    out_dir.mkdir()
    windows = (pcm.shape[0] - int(2.5 * RATE)) // RATE + 1
    qfile = tmp / "q.txt"
    qfile.write_text("\n".join("%d %d" % BIRD.get(k, (30, -30)) for k in range(1, windows + 1)) + "\n")
    subprocess.run([str(exe), "pipeline", str(tmp / "in.raw"), str(qfile), str(RATE), str(threshold), str(out_dir)],
                   check=True, capture_output=True)

    want = expected_events(threshold)
    events = [json.loads(line) for line in (out_dir / "events.jsonl").read_text().splitlines()]
    if len(events) != len(want):
        return [f"t={threshold}: событий {len(events)}, ожидалось {len(want)}"]
    ids = set()
    prev_end = 0
    for ev, exp in zip(events, want):
        tag = f"t={threshold} событие {ev.get('event_index')}"
        missing = [f for f in MVP_FIELDS + ["event_id"] if f not in ev]
        if missing:
            errors.append(f"{tag}: нет полей {missing}")
            continue
        if uuid.UUID(ev["event_id"]).version != 4 or ev["event_id"] in ids:
            errors.append(f"{tag}: event_id не UUID v4 или повтор")
        ids.add(ev["event_id"])
        checks = {
            "start_sample": exp["start"], "trigger_sample": exp["trigger"], "first_window": exp["first"],
            "last_window": exp["last"], "bird_windows": exp["bird_windows"], "bird_flag": 1,
            "azimuth_confidence": 0.0, "track_id": "", "battery_v": None, "temperature_c": None,
        }
        for key, value in checks.items():
            if ev[key] != value:
                errors.append(f"{tag}: {key}={ev[key]!r}, ожидалось {value!r}")
        if abs(ev["bird_probability"] - exp["p"]) > 1e-4:
            errors.append(f"{tag}: bird_probability {ev['bird_probability']}, ожидалось {exp['p']:.4f}")
        if ev["start_sample"] < prev_end:
            errors.append(f"{tag}: звук пересекается с прошлым событием")
        prev_end = ev["start_sample"] + EVENT

        with wave.open(str(out_dir / ev["wav"]), "rb") as handle:
            params = (handle.getnchannels(), handle.getsampwidth(), handle.getframerate(), handle.getnframes())
            data = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, 4)
        if params != (4, 2, RATE, EVENT):
            errors.append(f"{tag}: WAV {params}, ожидалось (4, 2, 44100, 441000)")
        elif not np.array_equal(data, pcm[ev["start_sample"] : ev["start_sample"] + EVENT]):
            errors.append(f"{tag}: звук WAV не равен входу с кадра {ev['start_sample']}")

    rows = list(csv.DictReader((out_dir / "windows.csv").open()))
    if len(rows) != windows:
        errors.append(f"t={threshold}: строк windows.csv {len(rows)}, окон {windows}")
    need = {"window", "probability", "spec_ms", "infer_ms", "free_heap", "free_psram"}
    if rows and not need <= set(rows[0]):
        errors.append(f"windows.csv без колонок {need - set(rows[0])}")
    birds = [int(r["window"]) for r in rows if r["bird"] == "1"]
    want_birds = [k for k, q in BIRD.items() if (q[1] - q[0]) * 0.0625 > math.log(threshold / (1 - threshold))]
    if birds != sorted(want_birds):
        errors.append(f"t={threshold}: окна «птица» {birds}, ожидалось {sorted(want_birds)}")
    if not errors:
        print(f"t={threshold}: окон {len(rows)}, «птица» {len(birds)}, событий {len(events)} "
              f"(окна {[(e['first_window'], e['last_window'], e['bird_windows']) for e in events]}); "
              f"WAV 4×16 бит 44.1 кГц 441000 кадров = вход с кадра start_sample; UUID v4; поля MVP §2.1 на месте")
    return errors


def main() -> int:
    rng = np.random.default_rng(3)
    pcm = rng.integers(-20000, 20000, size=(SECONDS * RATE, 4), dtype=np.int16).astype("<i2")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        exe, compiler = host_build.build(tmp_path)
        print(f"собрано: {compiler}")
        (tmp_path / "in.raw").write_bytes(pcm.tobytes())
        errors = run(exe, tmp_path, pcm, 0.5) + run(exe, tmp_path, pcm, 0.64)

        cfg = tmp_path / "s.cfg"
        cases = [
            ("threshold=0.64\nhop_ms=2000\ndevice_id=gs-07\n", "applied=3 threshold=0.640 hop_samples=88200 device_id=gs-07"),
            ("# пусто\n\n", "applied=0 threshold=0.500 hop_samples=44100 device_id=gs-00"),
            ("hop_ms=750\n", "applied=-1 threshold=0.500 hop_samples=44100"),
            ("threshold=1.5\n", "applied=-1 threshold=0.500"),
            ("colour=red\n", "applied=-1"),
        ]
        for text, want in cases:
            cfg.write_text(text, encoding="utf-8")
            got = subprocess.run([str(exe), "cfg", str(cfg)], check=True, capture_output=True).stdout.decode("utf-8", "replace")
            if not got.startswith(want):
                errors.append(f"sensor.cfg {text!r}: {got.strip()}")
        if not any(e.startswith("sensor.cfg") for e in errors):
            print(f"sensor.cfg: {len(cases)} случаев разбора, неверные значения отклоняются с сохранением прежних")
    if errors:
        print("\n".join(errors))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
