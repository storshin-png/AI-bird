"""Скачать недостающие FLAC из Zenodo soundscape_data.zip (Range-запросы)."""
from __future__ import annotations
import concurrent.futures as cf
import io
import struct
import time
import zlib
import zipfile
from pathlib import Path

import requests

URL = "https://zenodo.org/records/7525349/files/soundscape_data.zip"
SIZE = 3759168325
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/work_tmp/nn1_nes_fieldnorm/restore_raw/raw"
CACHE = ROOT / "data/work_tmp/nn1_nes_fieldnorm/zenodo_fetch/cache"
# zip 1-based indices of missing files (not already in OUT)
DEFAULT_IDS = [1, 2, 5, 7, 9, 10, 11, 12, 13, 14, 15, 20, 24, 27, 28, 31, 32, 33]


def get(a: int, b: int) -> bytes:
    p = CACHE / f"{a}-{b}"
    for retry in range(8):
        if p.exists() and p.stat().st_size == b - a:
            return p.read_bytes()
        try:
            with requests.get(URL, headers={"Range": f"bytes={a}-{b-1}"}, stream=True, timeout=120) as r:
                assert r.status_code == 206, r.status_code
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("wb") as f:
                    for block in r.iter_content(131072):
                        f.write(block)
            return p.read_bytes()
        except Exception as e:
            print(a, e, flush=True)
            time.sleep(5 + 10 * retry)
    raise RuntimeError(a)


def fetch_one(i: int, infos: list) -> None:
    z = infos[i - 1]
    dest = OUT / Path(z.filename).name
    if dest.exists() and dest.stat().st_size == z.file_size and zlib.crc32(dest.read_bytes()) == z.CRC:
        print("skip", dest.name, flush=True)
        return
    a = z.header_offset
    b = infos[i].header_offset if i < len(infos) else SIZE
    dec = zlib.decompressobj(-15)
    tmp = CACHE / (Path(z.filename).name + ".partial")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    with tmp.open("wb") as out:
        for j in range(a, b, 24 * 1024**2):
            block = get(j, min(j + 24 * 1024**2, b))
            if j == a:
                assert block[:4] == b"PK\x03\x04" and z.compress_type == 8
                block = block[30 + sum(struct.unpack_from("<HH", block, 26)) :]
            out.write(dec.decompress(block))
        out.write(dec.flush())
    assert dec.eof and tmp.stat().st_size == z.file_size and zlib.crc32(tmp.read_bytes()) == z.CRC
    OUT.mkdir(parents=True, exist_ok=True)
    tmp.replace(dest)
    for j in range(a, b, 24 * 1024**2):
        (CACHE / f"{j}-{min(j + 24 * 1024**2, b)}").unlink(missing_ok=True)
    print("CRC OK", dest.name, flush=True)


def main() -> None:
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--ids", nargs="*", type=int, default=DEFAULT_IDS)
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    tail = get(SIZE - 10000, SIZE)
    infos = zipfile.ZipFile(io.BytesIO(tail)).infolist()
    for z in infos:
        z.header_offset += SIZE - len(tail)
    assert infos[0].header_offset == 0
    print("fetching", args.ids, "->", OUT)
    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(lambda i: fetch_one(i, infos), args.ids))
    print("done", len(list(OUT.glob('*.flac'))))


if __name__ == "__main__":
    main()
