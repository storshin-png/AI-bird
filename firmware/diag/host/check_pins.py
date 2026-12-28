"""Сверяет пины отладочной прошивки с рабочими прошивками платы."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FW = ROOT / "firmware"
DIAG_PINS = FW / "diag" / "main" / "board_pins.h"
KCONFIG = FW / "diag" / "main" / "Kconfig.projbuild"
BOARD_PINS = [FW / name / "main" / "board_pins.h" for name in ("gadget_simple", "recorder", "sensor")]
STAND_PINS = FW / "debug_stand" / "main" / "board_pins.h"


def gpio_defines(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^#define\s+(\w+)\s+GPIO_NUM_(\d+)", text, re.M)}


def kconfig_defaults(path: Path) -> dict:
    found: dict = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("config "):
            current = line.split()[1]
        elif current and line.startswith("default "):
            value = line.split()[1]
            if re.fullmatch(r"-?\d+", value):
                found[current] = int(value)
            current = None
    return found


def main() -> int:
    failed = False
    diag_text = DIAG_PINS.read_text(encoding="utf-8")
    for path in BOARD_PINS:
        if path.read_text(encoding="utf-8") != diag_text:
            print(f"board_pins.h диагностики разошёлся с {path.relative_to(ROOT)}")
            failed = True

    board = gpio_defines(DIAG_PINS)
    stand = gpio_defines(STAND_PINS)
    defaults = kconfig_defaults(KCONFIG)
    expected = {
        "DIAG_PIN_CLK": board["GADGET_SD_CLK"],
        "DIAG_PIN_CMD": board["GADGET_SD_CMD"],
        "DIAG_PIN_D0": board["GADGET_SD_D0"],
        "DIAG_PIN_CS": stand["DBG_SD_CS"],
    }
    same_spi = {
        "DBG_SD_SCK": board["GADGET_SD_CLK"],
        "DBG_SD_MOSI": board["GADGET_SD_CMD"],
        "DBG_SD_MISO": board["GADGET_SD_D0"],
    }
    for name, value in expected.items():
        if defaults.get(name) != value:
            print(f"{name}: в Kconfig {defaults.get(name)!r}, ожидалось {value!r}")
            failed = True
    for name, value in same_spi.items():
        if stand.get(name) != value:
            print(f"{name} стенда {stand.get(name)!r} не совпал с SDMMC-пином платы {value!r}")
            failed = True

    if failed:
        return 1
    print(
        "пины диагностики совпали: CLK {DIAG_PIN_CLK}, CMD {DIAG_PIN_CMD}, DAT0 {DIAG_PIN_D0}, "
        "CS {DIAG_PIN_CS}; board_pins.h как в gadget_simple, recorder, sensor; "
        "SPI-пины debug_stand на тех же GPIO".format(**expected)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
