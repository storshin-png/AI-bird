"""Сверка sensor с config/window_config.yaml, MODEL_CARD.md и пинами gadget_simple. Numpy не нужен."""

from __future__ import annotations

import hashlib
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SENSOR = ROOT / "firmware" / "sensor"
HEADER = SENSOR / "components" / "dsp" / "window_contract.h"
PREP = SENSOR / "components" / "dsp" / "nn1_prep.h"
PINS = SENSOR / "main" / "board_pins.h"
PINS_GADGET = ROOT / "firmware" / "gadget_simple" / "main" / "board_pins.h"
NN1_CMAKE = SENSOR / "components" / "nn1" / "CMakeLists.txt"
YAML = ROOT / "config" / "window_config.yaml"
MEL_SOURCE = ROOT / "ml" / "generate_spectrograms.py"
MODEL_DIR = ROOT / "ml" / "models" / "nn1_fieldnorm"
MODEL = MODEL_DIR / "nn1_fieldnorm.espdl"
KCONFIG = SENSOR / "main" / "Kconfig.projbuild"
CFG_HEADER = SENSOR / "components" / "dsp" / "sensor_cfg.h"
CARD = MODEL_DIR / "MODEL_CARD.md"
MODEL_LIMIT = 500 * 1024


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
    for match in re.finditer(r"^#define\s+(\w+)\s+(\S+)", text, re.M):
        name, value = match.group(1), match.group(2).strip("()")
        if value.startswith('"') and value.endswith('"'):
            found[name] = value[1:-1]
        elif re.fullmatch(r"-?\d+(\.\d+)?f?", value):
            found[name] = float(value.rstrip("f")) if "." in value else int(value)
    return found


def npy_header(path: Path) -> tuple[str, bool, tuple]:
    blob = path.read_bytes()
    if blob[:6] != b"\x93NUMPY":
        raise ValueError(f"{path.name}: не npy")
    if blob[6] == 1:
        (length,) = struct.unpack_from("<H", blob, 8)
        text = blob[10 : 10 + length].decode("latin1")
    else:
        (length,) = struct.unpack_from("<I", blob, 8)
        text = blob[12 : 12 + length].decode("latin1")
    descr = re.search(r"'descr':\s*'([^']+)'", text).group(1)
    fortran = "True" in re.search(r"'fortran_order':\s*(\w+)", text).group(1)
    shape = tuple(int(x) for x in re.findall(r"\d+", re.search(r"'shape':\s*\(([^)]*)\)", text).group(1)))
    return descr, fortran, shape


def main() -> int:
    failed: list[str] = []
    cfg = parse_yaml(YAML)
    defines = parse_defines(HEADER.read_text(encoding="utf-8"))
    rate = int(cfg["sample_rate"])

    def sec(key: str) -> int:
        return int(float(cfg[key]) * rate)

    expected = {
        "SAMPLE_RATE": rate,
        "N_FFT": int(cfg["n_fft"]),
        "HOP_LENGTH": int(cfg["hop_length"]),
        "FREQ_MAX": int(cfg["freq_max"]),
        "WINDOW_SAMPLES": sec("window_length_sec"),
        "HOP_INFERENCE_BASE_SAMPLES": sec("hop_inference_base_sec"),
        "HOP_INFERENCE_ADAPTIVE_SAMPLES": sec("hop_inference_adaptive_sec"),
        "HOP_INFERENCE_HIGH_SAMPLES": sec("hop_inference_high_sensitivity_sec"),
        "PRE_ROLL_SAMPLES": sec("pre_roll_sec"),
        "EVENT_WAV_SAMPLES": sec("event_wav_sec"),
        "WINDOW_FUNCTION_NAME": cfg["window_function"],
        "REPRESENTATION_NAME": cfg["representation"],
        "AUDIO_CHANNELS": 4,
    }
    mel = re.search(r"^MEL_BANDS\s*=\s*(\d+)", MEL_SOURCE.read_text(encoding="utf-8"), re.M)
    expected["N_MELS"] = int(mel.group(1)) if mel else None
    for name, value in expected.items():
        if defines.get(name) != value:
            failed.append(f"{name}: прошивка {defines.get(name)!r}, контракт {value!r}")

    if PINS.read_text(encoding="utf-8") != PINS_GADGET.read_text(encoding="utf-8"):
        failed.append("board_pins.h разошёлся с gadget_simple")

    card = CARD.read_text(encoding="utf-8")
    data = MODEL.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    card_sha = re.search(r"SHA-256\s*\|\s*`([0-9a-f]{64})`", card)
    card_bytes = re.search(r"Размер\s*\|\s*([\d\s\u00a0]+)\s*байт", card)
    if not card_sha or card_sha.group(1) != sha:
        failed.append(f"SHA-256 nn1.espdl {sha} не совпал с карточкой {card_sha.group(1) if card_sha else None}")
    if not card_bytes or int(re.sub(r"\D", "", card_bytes.group(1))) != len(data):
        failed.append(f"размер nn1.espdl {len(data)} не совпал с карточкой")
    if len(data) > MODEL_LIMIT:
        failed.append(f"модель {len(data)} байт больше 500 КБ")

    prep = parse_defines(PREP.read_text(encoding="utf-8"))
    for name, value in (("NN1_INPUT_EXPONENT", -5), ("NN1_OUTPUT_EXPONENT", -5), ("NN1_OUTPUT_LEN", 2),
                        ("NN1_OUT_BIRD", 1), ("NN1_INPUT_SCALE", 0.03125), ("NN1_OUTPUT_SCALE", 0.03125),
                        ("NN1_FIELDNORM_DIV", 10), ("NN1_FIELDNORM_MIN", -3), ("NN1_FIELDNORM_MAX", 4),
                        ("NN1_DEFAULT_THRESHOLD", 0.5), ("NN1_FIELD_THRESHOLD", 0.41), ("NN1_CLIP_THRESHOLD", 0.88),
                        ("NN1_FIELD_THRESHOLD_FP32", 0.39), ("NN1_CLIP_THRESHOLD_FP32", 0.85)):
        if prep.get(name) != value:
            failed.append(f"{name}: {prep.get(name)!r}, по карточке {value!r}")
    for text in (
        "(1, 1, 128, 216)",
        "scale = 2⁻⁵ = 0.03125",
        "**1 — `bird`**",
        "x[m,t] = clip( (s[m, t] − mu[m]) / 10 , −3, 4 )",
        "| По умолчанию | 0.5 | 0.5 |",
        "| Dual, поле (NES) | **0.39** | 0.41 |",
        "| Dual, клип (Source) | **0.85** | 0.88 |",
        "`nn1_fieldnorm.espdl`",
    ):
        if text not in card:
            failed.append(f"в MODEL_CARD.md нет «{text}» — карточка изменилась, сверить прошивку")

    cmake = NN1_CMAKE.read_text(encoding="utf-8")
    if '"${CMAKE_CURRENT_LIST_DIR}/model"' not in cmake or "nn1_fieldnorm.espdl" not in cmake:
        failed.append("components/nn1/CMakeLists.txt не берёт модель из components/nn1/model/nn1_fieldnorm.espdl")
    if "nn1_int8" in cmake:
        failed.append("components/nn1/CMakeLists.txt всё ещё ссылается на прежнюю модель ml/models/nn1_int8")

    local_model = SENSOR / "components" / "nn1" / "model" / "nn1_fieldnorm.espdl"
    if not local_model.exists():
        failed.append(f"нет модели в поставке: {local_model}")
    elif local_model.read_bytes() != data:
        failed.append("components/nn1/model/nn1_fieldnorm.espdl отличается от ml/models/nn1_fieldnorm/nn1_fieldnorm.espdl")

    for lib, manifest in (
        ("esp-dl", SENSOR / "components" / "esp-dl" / "fbs_loader" / "lib" / "esp32s3" / "libfbs_model.a"),
        ("esp_new_jpeg", SENSOR / "components" / "esp_new_jpeg" / "lib" / "esp32s3" / "libesp_new_jpeg.a"),
    ):
        if not (SENSOR / "components" / lib / "CMakeLists.txt").exists() or not manifest.exists():
            failed.append(f"в поставке нет библиотеки components/{lib} для esp32s3")

    nn1_manifest = (SENSOR / "components" / "nn1" / "idf_component.yml").read_text(encoding="utf-8")
    if 'override_path: "../esp-dl"' not in nn1_manifest:
        failed.append("components/nn1/idf_component.yml не указывает локальный esp-dl")
    dl_manifest = (SENSOR / "components" / "esp-dl" / "idf_component.yml").read_text(encoding="utf-8")
    if 'override_path: "../esp_new_jpeg"' not in dl_manifest:
        failed.append("components/esp-dl/idf_component.yml не указывает локальный esp_new_jpeg")

    kconfig = KCONFIG.read_text(encoding="utf-8")
    for text in ("default SENSOR_THRESHOLD_MODE_DEFAULT", "config SENSOR_THRESHOLD_MODE_FIELD",
                 "config SENSOR_THRESHOLD_MODE_CLIP", "0.41", "0.88"):
        if text not in kconfig:
            failed.append(f"в Kconfig.projbuild нет «{text}»: режим порога поле/клип не настроен")
    cfg_header = CFG_HEADER.read_text(encoding="utf-8")
    if "threshold_mode=default" not in cfg_header:
        failed.append("sensor_cfg.h не описывает ключ threshold_mode для sensor.cfg")
    expected_copy = SENSOR / "components" / "nn1" / "model" / "nn1_fieldnorm.espdl"
    library_dirs = {SENSOR / "components" / "esp-dl", SENSOR / "components" / "esp_new_jpeg"}
    extra_copies = [
        p for p in SENSOR.rglob("*.espdl")
        if p.resolve() != expected_copy.resolve()
        and not any(lib.resolve() in p.resolve().parents for lib in library_dirs)
    ]
    if extra_copies:
        failed.append(f"лишняя копия модели в firmware/sensor: {extra_copies}")

    golden = MODEL_DIR / "golden_vectors"
    for n in range(20):
        for suffix, descr, shape in (("input_int8", "|i1", (128, 216)), ("output_int8", "|i1", (2,)),
                                     ("logmel", "<f4", (128, 216)), ("input_norm", "<f4", (128, 216))):
            path = golden / f"{n:02d}_{suffix}.npy"
            if not path.exists():
                failed.append(f"нет {path.name}")
                continue
            got = npy_header(path)
            if got != (descr, False, shape):
                failed.append(f"{path.name}: {got}, ожидалось ({descr}, C-порядок, {shape})")

    if failed:
        print("\n".join(failed))
        return 1
    print(
        f"контракт sensor совпал: окно {expected['WINDOW_SAMPLES']} отсчётов, шаги 44100/88200/22050, "
        f"pre-roll {expected['PRE_ROLL_SAMPLES']}, событие {expected['EVENT_WAV_SAMPLES']}, 128 мел; "
        f"nn1_fieldnorm.espdl {len(data)} байт, SHA-256 {sha[:12]}… = карточка; вход field-norm; "
        f"scale входа и выхода 0.03125; пороги INT8 0.5 / поле 0.41 / клип 0.88; "
        f"20 golden vectors, int8 C-порядок"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
