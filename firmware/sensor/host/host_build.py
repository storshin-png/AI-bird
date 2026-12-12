"""Сборка host/sensor_host.c из исходников components/dsp обычным C-компилятором хоста."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

HOST = Path(__file__).resolve().parent
SENSOR = HOST.parent
DSP = SENSOR / "components" / "dsp"
SOURCES = ["log_mel.c", "nn1_prep.c", "sensor_ring.c", "event_merge.c", "telemetry.c", "sensor_cfg.c", "rec_wav.c"]


def find_compiler() -> str:
    found = [shutil.which(name) for name in ("gcc", "clang", "cc", "tcc")]
    tcc_root = Path(tempfile.gettempdir()) / "tcc"
    found.extend(str(path) for path in tcc_root.glob("**/tcc.exe"))
    compiler = next((item for item in found if item), None)
    if compiler is None:
        raise RuntimeError("на хосте нет gcc, clang или tcc: C-код не собран, проверка не выполнена")
    return compiler


def build(out_dir: Path) -> tuple[Path, str]:
    compiler = find_compiler()
    exe = out_dir / "sensor_host.exe"
    command = [compiler, "-std=c11", "-O2", "-Wall", "-o", str(exe), str(HOST / "sensor_host.c")]
    command += [str(DSP / name) for name in SOURCES]
    command.append(f"-I{DSP}")
    if Path(compiler).stem != "tcc":
        command.append("-lm")
    subprocess.run(command, check=True)
    version = subprocess.run([compiler, "-v"], capture_output=True, text=True, check=False)
    first = (version.stdout or version.stderr).strip().splitlines()
    return exe, f"{Path(compiler).name}: {first[0] if first else '?'}"
