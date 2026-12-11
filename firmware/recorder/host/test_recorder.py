"""Хост-проверка рекордера без платы и без компилятора C.

Модель на Python повторяет шаг за шагом rec_ring.c, rec_split.c и цикл
record() из main.c. Карта симулируется в каталоге temp: свободное место
считается кластерами FAT, при нехватке fwrite возвращает короткую запись.

Сценарии:
  gapless   — 65 с потока, задержки SD до 1.5 с, счётчики кольца у 2^32;
              обрыв питания в середине 7-го файла;
  no_space  — карта на 2 файла с запасом: стоп до открытия 3-го;
  write_err — карта врёт о свободном месте: обрыв записи посреди файла;
  overflow  — SD молчит 8 с при кольце 5.9 с: потери считаются в журнале.
"""

from __future__ import annotations

import csv
import random
import re
import struct
import sys
import tempfile
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REC = ROOT / "firmware" / "recorder"
CONTRACT_H = REC / "components" / "rec" / "window_contract.h"
SPLIT_H = REC / "components" / "rec" / "rec_split.h"
WAV_H = REC / "components" / "rec" / "rec_wav.h"
WAV_C = REC / "components" / "rec" / "rec_wav.c"
MAIN_C = REC / "main" / "main.c"

MASK32 = 0xFFFFFFFF
CLUSTER = 32 * 1024
READ_FRAMES = 256


def define(path: Path, name: str) -> str:
    match = re.search(rf"^#define\s+{name}\s+(.+?)\s*$", path.read_text(encoding="utf-8"), re.M)
    if not match:
        raise SystemExit(f"нет #define {name} в {path.name}")
    return match.group(1)


SAMPLE_RATE = int(define(CONTRACT_H, "SAMPLE_RATE"))
CHANNELS = int(define(CONTRACT_H, "AUDIO_CHANNELS"))
FILE_FRAMES = int(define(CONTRACT_H, "EVENT_WAV_SAMPLES"))
HEADER_BYTES = int(define(WAV_H, "REC_WAV_HEADER_BYTES"))
FRAME_BYTES = CHANNELS * 2
FILE_BYTES = HEADER_BYTES + FILE_FRAMES * FRAME_BYTES
RESERVE_BYTES = eval(define(SPLIT_H, "REC_RESERVE_BYTES").replace("(uint64_t)", ""))
RING_FRAMES = eval(define(MAIN_C, "RING_FRAMES").replace("1u", "1"))
WRITE_CHUNK = int(define(MAIN_C, "WRITE_CHUNK_FRAMES"))


def wav_header(frames: int) -> bytes:
    data = frames * FRAME_BYTES
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data, b"WAVE", b"fmt ", 16, 1, CHANNELS,
        SAMPLE_RATE, SAMPLE_RATE * FRAME_BYTES, FRAME_BYTES, 16, b"data", data,
    )


def check_header_layout() -> list[str]:
    """Поля, которые пишет rec_wav.c, совпадают с канонической раскладкой WAV."""
    text = WAV_C.read_text(encoding="utf-8")
    got = {int(m.group(2)): int(m.group(1)) for m in re.finditer(r"write_u(16|32)\(out \+ (\d+),", text)}
    tags = {int(m.group(1) or 0): m.group(2) for m in re.finditer(r'memcpy\(out(?: \+ (\d+))?, "(.{4})", 4\)', text)}
    want = {4: 32, 16: 32, 20: 16, 22: 16, 24: 32, 28: 32, 32: 16, 34: 16, 40: 32}
    want_tags = {0: "RIFF", 8: "WAVE", 12: "fmt ", 36: "data"}
    errors = []
    if got != want:
        errors.append(f"поля rec_wav.c {got} != {want}")
    if tags != want_tags:
        errors.append(f"метки rec_wav.c {tags} != {want_tags}")
    return errors


class SimCard:
    """FAT в миниатюре: место выдаётся кластерами, файлы лежат в реальном temp."""

    def __init__(self, root: Path, free: int, lie: int = 0) -> None:
        self.root = root
        self.free = free
        self.lie = lie

    def free_bytes(self) -> int:
        return self.free + self.lie

    def open(self, path: Path) -> "SimFile":
        return SimFile(self, path)


class SimFile:
    def __init__(self, card: SimCard, path: Path) -> None:
        self.card = card
        self.path = path
        self.handle = path.open("wb")
        self.size = 0
        self.pos = 0
        self.allocated = 0

    def write(self, data: bytes) -> int:
        end = self.pos + len(data)
        need = max(0, -(-end // CLUSTER) * CLUSTER - self.allocated)
        if need > self.card.free:
            fits = self.allocated + (self.card.free // CLUSTER) * CLUSTER - self.pos
            data = data[: max(0, fits)]
            end = self.pos + len(data)
            need = max(0, -(-end // CLUSTER) * CLUSTER - self.allocated)
        self.card.free -= need
        self.allocated += need
        self.handle.write(data)
        self.pos = end
        self.size = max(self.size, end)
        return len(data)

    def seek0(self) -> None:
        self.handle.seek(0)
        self.pos = 0

    def close(self) -> None:
        self.handle.close()


class Ring:
    """rec_ring.c: SPSC, ёмкость 2^n, 32-битные head/tail."""

    def __init__(self, cap: int, start: int = 0) -> None:
        assert cap & (cap - 1) == 0
        self.cap = cap
        self.buf = bytearray(cap * FRAME_BYTES)
        self.head = start & MASK32
        self.tail = start & MASK32
        self.dropped = 0

    def push(self, frames: bytes) -> int:
        count = len(frames) // FRAME_BYTES
        room = self.cap - ((self.head - self.tail) & MASK32)
        put = min(count, room)
        at = self.head & (self.cap - 1)
        first = min(self.cap - at, put)
        self.buf[at * FRAME_BYTES:(at + first) * FRAME_BYTES] = frames[: first * FRAME_BYTES]
        if put > first:
            self.buf[: (put - first) * FRAME_BYTES] = frames[first * FRAME_BYTES: put * FRAME_BYTES]
        self.head = (self.head + put) & MASK32
        self.dropped += count - put
        return put

    def used(self) -> int:
        return (self.head - self.tail) & MASK32

    def peek(self) -> tuple[int, int]:
        at = self.tail & (self.cap - 1)
        return at, min(self.used(), self.cap - at)

    def consume(self, count: int) -> None:
        self.tail = (self.tail + count) & MASK32


class Split:
    """rec_split.c."""

    def __init__(self) -> None:
        self.stream = 0
        self.opened = 0
        self.index = 0
        self.frames = 0

    def open(self) -> int:
        self.opened += 1
        self.index = self.opened
        self.frames = 0
        return self.index

    def take(self, avail: int) -> int:
        if self.index == 0 or self.frames >= FILE_FRAMES:
            return 0
        return min(avail, FILE_FRAMES - self.frames)

    def advance(self, n: int) -> None:
        self.frames += n
        self.stream += n

    def full(self) -> bool:
        return self.index != 0 and self.frames == FILE_FRAMES

    def first(self) -> int:
        return self.stream - self.frames

    def close(self) -> None:
        self.index = 0
        self.frames = 0


def space_ok(free: int) -> bool:
    return free >= FILE_BYTES + RESERVE_BYTES


class Writer:
    """Один проход тела цикла record() из main.c на шаг."""

    def __init__(self, card: SimCard, ring: Ring, session: Path) -> None:
        self.card = card
        self.ring = ring
        self.dir = session
        self.split = Split()
        self.wav: SimFile | None = None
        self.stopped: str | None = None
        self.ms = 0
        self.open_ms = 0
        self.open_free = 0
        self.csv = card.open(session / "session.csv")
        self.csv.write(b"file,first_sample,frames,uptime_ms,free_bytes,dma_overflows,ring_drop_frames,event\n")
        self.row(0, 0, 0, 0, card.free_bytes(), "start")

    def row(self, file: int, first: int, frames: int, ms: int, free: int, event: str) -> None:
        line = f"{file},{first},{frames},{ms},{free},0,{self.ring.dropped},{event}\n"
        self.csv.write(line.encode())

    def path(self, index: int, ext: str) -> Path:
        return self.dir / f"r{index:06d}.{ext}"

    def abort(self, event: str) -> str:
        assert self.wav is not None
        self.wav.seek0()
        self.wav.write(wav_header(self.split.frames))
        self.wav.close()
        self.row(self.split.index, self.split.first(), self.split.frames, self.ms, self.card.free_bytes(), event)
        self.stopped = event
        return event

    def step(self) -> str:
        if self.stopped:
            return self.stopped
        if self.wav is None:
            self.open_free = self.card.free_bytes()
            if not space_ok(self.open_free):
                self.row(self.split.opened, self.split.stream, 0, self.ms, self.open_free, "stop_no_space")
                self.stopped = "stop_no_space"
                return self.stopped
            index = self.split.open()
            self.wav = self.card.open(self.path(index, "tmp"))
            if self.wav.write(wav_header(FILE_FRAMES)) != HEADER_BYTES:
                return self.abort("stop_write_error")
            self.open_ms = self.ms
        used = self.ring.used()
        if used < WRITE_CHUNK and used < self.split.take(WRITE_CHUNK):
            return "wait"
        at, avail = self.ring.peek()
        avail = min(avail, WRITE_CHUNK)
        take = self.split.take(avail)
        chunk = bytes(self.ring.buf[at * FRAME_BYTES:(at + take) * FRAME_BYTES])
        wrote = self.wav.write(chunk)
        if wrote != len(chunk):
            # fwrite в C вернёт целые кадры; дописанный хвост остаётся в .tmp
            self.split.advance(wrote // FRAME_BYTES)
            return self.abort("stop_write_error")
        self.ring.consume(take)
        self.split.advance(take)
        if self.split.full():
            self.wav.close()
            self.path(self.split.index, "tmp").rename(self.path(self.split.index, "wav"))
            self.wav = None
            self.row(self.split.index, self.split.first(), self.split.frames, self.open_ms, self.open_free, "closed")
            self.split.close()
        return "ok"


def make_stream(frames: int) -> bytes:
    """Кадр i: N = i & 0x7fff, E = i >> 15, S = -N, W = i % 977. По N и E номер кадра восстановим."""
    pcm = array("h", bytes(frames * FRAME_BYTES))
    pcm[0::4] = array("h", (i & 0x7FFF for i in range(frames)))
    pcm[1::4] = array("h", ((i >> 15) & 0x7FFF for i in range(frames)))
    pcm[2::4] = array("h", (-(i & 0x7FFF) for i in range(frames)))
    pcm[3::4] = array("h", (i % 977 for i in range(frames)))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()


def frame_ids(pcm: bytes) -> list[int]:
    a = array("h", pcm)
    if sys.byteorder != "little":
        a.byteswap()
    return [n | (e << 15) for n, e in zip(a[0::4], a[1::4])]


def simulate(root: Path, seconds: float, free: int, stalls=(), lie: int = 0, ring_start: int = 0, seed: int = 1):
    """Захват по 256 кадров на тик; запись идёт, если тик не в окне задержки SD."""
    rng = random.Random(seed)
    session = root / "rec" / "0001"
    session.mkdir(parents=True)
    card = SimCard(root, free, lie)
    ring = Ring(RING_FRAMES, ring_start)
    writer = Writer(card, ring, session)
    ticks = int(seconds * SAMPLE_RATE) // READ_FRAMES
    stream = make_stream(ticks * READ_FRAMES)
    tick_ms = READ_FRAMES * 1000 / SAMPLE_RATE
    stall_ticks = set()
    for start_s, length_s in stalls:
        a = int(start_s * SAMPLE_RATE) // READ_FRAMES
        stall_ticks.update(range(a, a + int(length_s * SAMPLE_RATE) // READ_FRAMES))
    for t in range(ticks):
        ring.push(stream[t * READ_FRAMES * FRAME_BYTES:(t + 1) * READ_FRAMES * FRAME_BYTES])
        writer.ms = int(t * tick_ms)
        if writer.stopped or t in stall_ticks:
            continue
        for _ in range(rng.randint(1, 4)):
            if writer.step() != "ok":
                break
    # Обрыв питания: открытый файл не закрываем, журнал уже на карте.
    if writer.wav is not None:
        writer.wav.close()
    writer.csv.close()
    return session, writer, stream


def read_wav(path: Path) -> tuple[wave._wave_params, bytes]:
    with wave.open(str(path), "rb") as w:
        return w.getparams(), w.readframes(w.getnframes())


def read_csv(session: Path) -> list[dict]:
    with (session / "session.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def check_closed_files(session: Path, stream: bytes | None, errors: list[str], label: str) -> int:
    files = sorted(session.glob("r*.wav"))
    for k, path in enumerate(files):
        if path.name != f"r{k + 1:06d}.wav":
            errors.append(f"{label}: имя {path.name}, ожидалось r{k + 1:06d}.wav")
        if path.stat().st_size != FILE_BYTES:
            errors.append(f"{label}: {path.name} размер {path.stat().st_size} != {FILE_BYTES}")
        raw = path.read_bytes()[:HEADER_BYTES]
        if raw != wav_header(FILE_FRAMES):
            errors.append(f"{label}: {path.name} заголовок не канонический")
        params, data = read_wav(path)
        if (params.nchannels, params.sampwidth, params.framerate, params.nframes) != (4, 2, SAMPLE_RATE, FILE_FRAMES):
            errors.append(f"{label}: {path.name} параметры {params}")
        if stream is not None:
            want = stream[k * FILE_FRAMES * FRAME_BYTES:(k + 1) * FILE_FRAMES * FRAME_BYTES]
            if data != want:
                errors.append(f"{label}: {path.name} отсчёты не совпали с потоком")
    return len(files)


def scenario_gapless(tmp: Path, errors: list[str]) -> str:
    stalls = [(3.0, 1.5), (14.0, 0.8), (31.0, 1.2), (47.5, 1.5)]
    session, writer, stream = simulate(tmp, 65.0, free=8 * 2**30, stalls=stalls, ring_start=MASK32 - 300_000)
    n = check_closed_files(session, stream, errors, "gapless")
    rows = [r for r in read_csv(session) if r["event"] == "closed"]
    if n != 6 or len(rows) != 6:
        errors.append(f"gapless: файлов {n}, строк closed {len(rows)}, ожидалось 6")
    for k, r in enumerate(rows):
        if int(r["first_sample"]) != k * FILE_FRAMES or int(r["frames"]) != FILE_FRAMES:
            errors.append(f"gapless: строка {k + 1} first={r['first_sample']} frames={r['frames']}")
    if writer.ring.dropped != 0:
        errors.append(f"gapless: потеряно {writer.ring.dropped} кадров")
    tmp_files = list(session.glob("*.tmp"))
    if [p.name for p in tmp_files] != ["r000007.tmp"]:
        errors.append(f"gapless: после обрыва питания .tmp = {[p.name for p in tmp_files]}")
    ids = frame_ids(b"".join(read_wav(p)[1] for p in sorted(session.glob("r*.wav"))))
    gaps = sum(1 for a, b in zip(ids, ids[1:]) if b != a + 1)
    if ids[0] != 0 or gaps:
        errors.append(f"gapless: первый кадр {ids[0]}, разрывов/дублей {gaps}")
    return (
        f"gapless: 65 с, задержки SD до 1.5 с, head/tail через 2^32 — {n} файлов по {FILE_FRAMES} кадров, "
        f"{len(ids)} кадров подряд, разрывов 0, дублей 0, потерь {writer.ring.dropped}; "
        f"обрыв питания: целы {n} .wav, недописан только {tmp_files[0].name if tmp_files else '-'}"
    )


def scenario_no_space(tmp: Path, errors: list[str]) -> str:
    file_alloc = -(-FILE_BYTES // CLUSTER) * CLUSTER
    free = 3 * file_alloc + RESERVE_BYTES - CLUSTER
    session, writer, stream = simulate(tmp, 40.0, free=free)
    n = check_closed_files(session, stream, errors, "no_space")
    rows = read_csv(session)
    if writer.stopped != "stop_no_space" or rows[-1]["event"] != "stop_no_space":
        errors.append(f"no_space: остановка {writer.stopped}, последняя строка {rows[-1]['event']}")
    if n != 2 or list(session.glob("*.tmp")):
        errors.append(f"no_space: файлов {n}, .tmp {list(session.glob('*.tmp'))}")
    if int(rows[-1]["free_bytes"]) >= FILE_BYTES + RESERVE_BYTES:
        errors.append("no_space: остановка при достаточном месте")
    return (
        f"no_space: карта {free} байт — записано {n} файла, стоп «{writer.stopped}» при свободных "
        f"{rows[-1]['free_bytes']} < {FILE_BYTES + RESERVE_BYTES} (файл {FILE_BYTES} + запас {RESERVE_BYTES}), "
        f"старые файлы целы, .tmp нет"
    )


def scenario_write_error(tmp: Path, errors: list[str]) -> str:
    file_alloc = -(-FILE_BYTES // CLUSTER) * CLUSTER
    free = file_alloc + file_alloc // 2
    session, writer, stream = simulate(tmp, 30.0, free=free, lie=RESERVE_BYTES + FILE_BYTES)
    n = check_closed_files(session, stream, errors, "write_err")
    rows = read_csv(session)
    part = session / "r000002.tmp"
    if writer.stopped != "stop_write_error" or rows[-1]["event"] != "stop_write_error" or n != 1:
        errors.append(f"write_err: стоп {writer.stopped}, файлов {n}")
    if not part.exists():
        errors.append("write_err: нет r000002.tmp")
        return "write_err: ошибка"
    params, data = read_wav(part)
    frames = int(rows[-1]["frames"])
    if params.nframes != frames or len(data) != frames * FRAME_BYTES:
        errors.append(f"write_err: заголовок .tmp {params.nframes} кадров, в журнале {frames}")
    if data != stream[FILE_FRAMES * FRAME_BYTES:(FILE_FRAMES + frames) * FRAME_BYTES]:
        errors.append("write_err: хвост .tmp не совпал с потоком")
    return (
        f"write_err: карта кончилась посреди 2-го файла — r000001.wav цел, r000002.tmp с заголовком "
        f"на {frames} кадров, причина в журнале"
    )


def scenario_overflow(tmp: Path, errors: list[str]) -> str:
    session, writer, stream = simulate(tmp, 35.0, free=8 * 2**30, stalls=[(5.0, 8.0)])
    n = check_closed_files(session, None, errors, "overflow")
    rows = [r for r in read_csv(session) if r["event"] == "closed"]
    dropped = writer.ring.dropped
    if dropped == 0 or int(rows[-1]["ring_drop_frames"]) != dropped:
        errors.append(f"overflow: потеряно {dropped}, в журнале {rows[-1]['ring_drop_frames']}")
    ids = frame_ids(b"".join(read_wav(p)[1] for p in sorted(session.glob("r*.wav"))))
    jumps = [(a, b) for a, b in zip(ids, ids[1:]) if b != a + 1]
    if len(jumps) != 1 or jumps[0][1] - jumps[0][0] - 1 != dropped:
        errors.append(f"overflow: разрывы {jumps[:3]}, потеряно {dropped}")
    return (
        f"overflow: SD молчит 8 с при кольце {RING_FRAMES} кадров ({RING_FRAMES / SAMPLE_RATE:.1f} с) — "
        f"потеряно {dropped} кадров одним разрывом, в журнале {rows[-1]['ring_drop_frames']}, "
        f"{n} файлов всё равно по {FILE_FRAMES} кадров"
    )


def main() -> int:
    errors = check_header_layout()
    report = []
    for scenario in (scenario_gapless, scenario_no_space, scenario_write_error, scenario_overflow):
        with tempfile.TemporaryDirectory() as tmp:
            report.append(scenario(Path(tmp), errors))
    for line in report:
        print(line)
    if errors:
        print("ОШИБКИ:")
        for e in errors:
            print(" ", e)
        return 1
    print(f"рекордер на хосте: OK (файл {FILE_BYTES} байт, заголовок WAV совпал с rec_wav.c)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
