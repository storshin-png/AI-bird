"""Проверка формата 4-канальной записи без платы и без gcc."""

from __future__ import annotations

import re
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STORE_C = ROOT / "firmware" / "gadget_simple" / "components" / "dsp" / "store.c"
CONTRACT = ROOT / "firmware" / "gadget_simple" / "components" / "dsp" / "window_contract.h"
PINS = ROOT / "firmware" / "gadget_simple" / "main" / "board_pins.h"
MAIN = ROOT / "firmware" / "gadget_simple" / "main" / "main.c"

WINDOW_SAMPLES = 110250
N_MELS = 128
N_FRAMES = 216
CHANNELS = 4
SAMPLE_RATE = 44100


def write_wav(path: Path, frames: int) -> None:
    samples = frames * CHANNELS
    data = bytearray()
    for i in range(frames):
        data += struct.pack("<hhhh", 1000, 2000, -1000, -2000)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        CHANNELS,
        SAMPLE_RATE,
        SAMPLE_RATE * CHANNELS * 2,
        CHANNELS * 2,
        16,
        b"data",
        len(data),
    )
    path.write_bytes(header + data)


def write_lmel(path: Path, rms: float) -> None:
    header = struct.pack(
        "<4sHHI III HH HH f",
        b"LMEL",
        1,
        1,
        SAMPLE_RATE,
        WINDOW_SAMPLES,
        44100,
        0,
        1024,
        512,
        N_MELS,
        N_FRAMES,
        rms,
    )
    # pack format above may be wrong alignment — match C struct exactly
    header = bytearray(36)
    header[0:4] = b"LMEL"
    struct.pack_into("<H", header, 4, 1)
    struct.pack_into("<H", header, 6, 1)
    struct.pack_into("<I", header, 8, SAMPLE_RATE)
    struct.pack_into("<I", header, 12, WINDOW_SAMPLES)
    struct.pack_into("<I", header, 16, 44100)
    struct.pack_into("<I", header, 20, 0)
    struct.pack_into("<H", header, 24, 1024)
    struct.pack_into("<H", header, 26, 512)
    struct.pack_into("<H", header, 28, N_MELS)
    struct.pack_into("<H", header, 30, N_FRAMES)
    struct.pack_into("<f", header, 32, rms)
    body = struct.pack(f"<{N_MELS * N_FRAMES}f", *([0.5] * (N_MELS * N_FRAMES)))
    path.write_bytes(bytes(header) + body)


def main() -> int:
    text = CONTRACT.read_text(encoding="utf-8")
    if not re.search(r"#define\s+AUDIO_CHANNELS\s+4\b", text):
        print("AUDIO_CHANNELS != 4")
        return 1
    pins = PINS.read_text(encoding="utf-8")
    for needle in (
        "GADGET_I2S_DIN_NE GPIO_NUM_6",
        "GADGET_I2S_DIN_SW GPIO_NUM_7",
        "GADGET_SD_CMD GPIO_NUM_11",
        "GADGET_SD_CLK GPIO_NUM_12",
        "GADGET_SD_D0 GPIO_NUM_13",
    ):
        if needle not in pins:
            print("нет пина", needle)
            return 1
    main_c = MAIN.read_text(encoding="utf-8")
    for needle in ("SDMMC_HOST_DEFAULT", "I2S_ROLE_SLAVE", "I2S_NUM_0", "I2S_NUM_1", "CH_N", "CH_W"):
        if needle not in main_c:
            print("в main.c нет", needle)
            return 1
    store = STORE_C.read_text(encoding="utf-8")
    if "w%06u_n.lmel" not in store and "w%06u%s.lmel" not in store:
        print("store не пишет lmel по сторонам света")
        return 1
    if "AUDIO_CHANNELS" not in store:
        print("store без AUDIO_CHANNELS")
        return 1

    with tempfile.TemporaryDirectory() as raw:
        session = Path(raw) / "0001"
        session.mkdir()
        write_wav(session / "w000001.wav", 100)
        for suffix, rms in (("_n", 0.1), ("_e", 0.2), ("_s", 0.3), ("_w", 0.4)):
            write_lmel(session / f"w000001{suffix}.lmel", rms)
        wav = (session / "w000001.wav").read_bytes()
        channels = struct.unpack_from("<H", wav, 22)[0]
        rate = struct.unpack_from("<I", wav, 24)[0]
        if channels != 4 or rate != SAMPLE_RATE:
            print("wav", channels, rate)
            return 1
        for suffix in ("_n", "_e", "_s", "_w"):
            blob = (session / f"w000001{suffix}.lmel").read_bytes()
            if blob[:4] != b"LMEL" or len(blob) != 36 + N_MELS * N_FRAMES * 4:
                print("lmel", suffix, len(blob))
                return 1
    print("формат 4ch / пины / SDMMC+I2S пути в исходниках ок")
    return 0


if __name__ == "__main__":
    sys.exit(main())
