"""Сверяет цифры рекордера с config/window_config.yaml."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REC = ROOT / "firmware" / "recorder"
HEADER = REC / "components" / "rec" / "window_contract.h"
PINS_REC = REC / "main" / "board_pins.h"
PINS_GADGET = ROOT / "firmware" / "gadget_simple" / "main" / "board_pins.h"
YAML = ROOT / "config" / "window_config.yaml"


def parse_yaml(path: Path) -> dict:
    parsed: dict = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip().strip('"').strip("'")
        try:
            parsed[key.strip()] = float(value) if "." in value else int(value)
        except ValueError:
            parsed[key.strip()] = value
    return parsed


def parse_defines(text: str) -> dict:
    found: dict = {}
    for match in re.finditer(r"^#define\s+(\w+)\s+(-?\d+)\s*$", text, re.M):
        found[match.group(1)] = int(match.group(2))
    return found


def main() -> int:
    cfg = parse_yaml(YAML)
    defines = parse_defines(HEADER.read_text(encoding="utf-8"))
    rate = int(cfg["sample_rate"])
    expected = {
        "SAMPLE_RATE": rate,
        "EVENT_WAV_SAMPLES": int(float(cfg["event_wav_sec"]) * rate),
        "AUDIO_CHANNELS": 4,
        "CH_N": 0,
        "CH_E": 1,
        "CH_S": 2,
        "CH_W": 3,
    }
    failed = False
    for name, value in expected.items():
        if defines.get(name) != value:
            print(f"{name}: рекордер {defines.get(name)!r}, ожидалось {value!r}")
            failed = True

    if PINS_REC.read_text(encoding="utf-8") != PINS_GADGET.read_text(encoding="utf-8"):
        print("board_pins.h рекордера разошёлся с gadget_simple")
        failed = True

    if failed:
        return 1
    print(
        f"контракт рекордера совпал: {rate} Гц, файл {expected['EVENT_WAV_SAMPLES']} кадров "
        "(10 с), 4 канала N,E,S,W, пины как в gadget_simple"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
