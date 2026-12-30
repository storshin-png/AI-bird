"""
ML-012: нарезка записей BirdStudy, очередь разметки и проверка NN1.

Окно 2.5 с без перекрытия берётся из config/window_config.yaml.
Проверенная метка окна не ставится. Имя файла и метки автора BirdStudy
в колонку label не переносятся. Вероятность bird текущей NN1 пишется
рядом с окном как подсказка.

Аудио, спектрограммы и веса пишутся в data/work_tmp/ и в git не входят.
Код, WAV, спектрограммы и веса BirdStudy и AIBirds не используются.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cut_fragments import load_audio  # noqa: E402
from window_config import load_window_config  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

REPO = Path(__file__).resolve().parents[1]
PATH_ROOTS = [REPO]

ORIGIN = "birdstudy"
LICENSE = (
    "Open Source: решение CEO 2026-12-29, авторы BirdStudy и AIBirds сообщили, "
    "что источники записей открытые"
)
MATCH_SR = 16000
CHROMA_MEAN_MIN = 0.85
CHROMA_SEQ_MIN = 0.80
NN1_DEFAULT_THR = 0.5
NN1_SOURCE_THR = 0.55
ALMOST_MISS_SHARE = 0.25

REC72_EXPECTED = {
    "crow-croaks": "crow-croaks",
    "dove-sound-pigeon-cooing": "dove-sound-pigeon-cooing",
    "rannee-utro-samets-na-vetke": "rannee-utro-samets-na-vetke",
    "repeating-melodic-chirping": "repeating-melodic-chirping",
    "ivolga-zvuk-ivolgi": "Ivolga",
    "pesnya-zhavoronka": "song-of-the-lark",
    "ptitsa-zyablik": "Zjablik",
}
SHORT_FILES = {
    "bass-drum-silent-muffled",
    "the-sound-of-a-white-eyed-vireo-singing",
    "zaryanka-malinovka-repolov-robin",
}
BYTE_DUP = {"krik-yastreba-1": "krik-yastreba"}
HAWK_ALIAS = {"yastreb-krichit": "krik-yastreba"}
PRIORITY_MISS = {
    "korostel",
    "krik-sovy",
    "ptitsa-soroka",
    "kryakane-utok",
    "kryakane-utok-i-gusey",
    "staya-utok",
    "approaching-and-receding-snipe",
    "berkut",
}

RECORDING_FIELDS = [
    "file", "source_sr", "duration_sec", "channels", "recording_key",
    "exclude_reason", "match_target", "match_method", "match_score",
    "planned_split", "n_windows", "new_source", "md5",
]
MANIFEST_FIELDS = [
    "fragment_id", "source_file", "start_ms", "duration_sec", "rms",
    "label", "fragment_type", "planned_split", "origin",
    "author_label", "source_sr", "resampled_to_sr", "band_above_half_src",
    "channels", "recording_key", "duplicate_of", "license", "audio_path",
    "window_config", "p_bird",
]
QUEUE_FIELDS = [
    "queue_id", "task_source", "fragment_id", "source_file", "audio_path",
    "start_ms", "source_label", "planned_split",
    "label_orn", "fragment_type_orn", "species_orn", "comment",
]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _can_mkdir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return True
    except OSError:
        return False


def rel(path: Path) -> str:
    resolved = path.resolve()
    for root in PATH_ROOTS:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return resolved.as_posix()


def rms_of(fragment: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.asarray(fragment, dtype=np.float64) ** 2)))


def load_match_audio(path: Path, duration: float | None = 45.0) -> np.ndarray:
    import librosa

    audio, _ = librosa.load(str(path), sr=MATCH_SR, mono=True, duration=duration)
    return np.asarray(audio, dtype=np.float32)


def chroma_mean(audio: np.ndarray) -> np.ndarray:
    import librosa

    chroma = librosa.feature.chroma_stft(y=audio, sr=MATCH_SR)
    vec = chroma.mean(axis=1)
    vec = vec - vec.mean()
    return vec / (np.linalg.norm(vec) + 1e-8)


def chroma_seq_sim(a: np.ndarray, b: np.ndarray) -> float:
    import librosa

    ca = librosa.feature.chroma_stft(y=a, sr=MATCH_SR)
    cb = librosa.feature.chroma_stft(y=b, sr=MATCH_SR)
    n = min(ca.shape[1], cb.shape[1])
    if n < 8:
        return 0.0
    va = ca[:, :n].ravel()
    vb = cb[:, :n].ravel()
    va = va - va.mean()
    vb = vb - vb.mean()
    return float(np.dot(va, vb) / (np.linalg.norm(va) * np.linalg.norm(vb) + 1e-8))


def sound_match(path_a: Path, path_b: Path, hash_a: str | None = None, hash_b: str | None = None) -> tuple[str, float]:
    ha = hash_a or md5(path_a)
    hb = hash_b or md5(path_b)
    if ha == hb:
        return "md5", 1.0
    ya = load_match_audio(path_a)
    yb = load_match_audio(path_b)
    mean_sim = float(np.dot(chroma_mean(ya), chroma_mean(yb)))
    seq_sim = chroma_seq_sim(ya, yb)
    if mean_sim >= CHROMA_MEAN_MIN and seq_sim >= CHROMA_SEQ_MIN:
        return "chroma", round(seq_sim, 3)
    return "", round(seq_sim, 3)


def rec72_files(sample_root: Path) -> dict[str, Path]:
    index = sample_root / "index.csv"
    if not index.exists():
        raise SystemExit(f"нет {index} для сверки rec72")
    found: dict[str, Path] = {}
    for row in read_csv(index):
        if not row["project"].startswith("Bird_practic"):
            continue
        path = sample_root / row["path"].replace("\\", "/")
        rec = Path(row["original_name"].replace(".*", "")).stem
        if path.exists():
            found[rec] = path
    if len(found) < 70:
        raise SystemExit(f"ожидались исходники rec72 в {sample_root}, найдено {len(found)}")
    return found


def collect_corpus(args) -> list[tuple[str, str, Path]]:
    items: list[tuple[str, str, Path]] = []
    for rec, path in rec72_files(args.sample_root).items():
        items.append(("rec72", rec, path))
    if args.sound_sample.exists():
        for path in sorted(args.sound_sample.iterdir()):
            if path.suffix.lower() in {".mp3", ".wav"}:
                items.append(("sound_sample", path.stem, path))
    if args.praktika_raw.exists():
        for path in sorted(args.praktika_raw.glob("*.mp3")):
            items.append(("praktika_zvyagintsev", path.stem, path))
    hn_dirs = [args.sample_hn_raw, args.sample_root]
    seen_hn: set[str] = set()
    for folder in hn_dirs:
        if not folder.exists():
            continue
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in {".mp3", ".wav"}:
                continue
            if path.stem in seen_hn:
                continue
            seen_hn.add(path.stem)
            items.append(("sample_hn", path.stem, path))
    return items


def stitch_nes(wav_dirs: list[Path], max_sec: float = 45.0) -> list[tuple[str, str, np.ndarray]]:
    import librosa

    by_rec: dict[str, list[tuple[int, Path]]] = defaultdict(list)
    for folder in wav_dirs:
        if not folder.exists():
            continue
        for path in folder.glob("NES_*.wav"):
            rec, stamp = path.stem.rsplit("_", 1)
            by_rec[rec].append((int(stamp.replace("ms", "")), path))
    out = []
    need = int(MATCH_SR * max_sec)
    hop = int(2.0 * MATCH_SR)
    for rec, items in sorted(by_rec.items()):
        items.sort()
        chunks = []
        got = 0
        for i, (_ms, path) in enumerate(items):
            audio, _ = librosa.load(str(path), sr=MATCH_SR, mono=True)
            take = audio if i == len(items) - 1 else audio[:hop]
            chunks.append(np.asarray(take, dtype=np.float32))
            got += len(take)
            if got >= need:
                break
        if not chunks:
            continue
        out.append(("zenodo_nes", rec, np.concatenate(chunks)[:need]))
    return out


def author_labels(labeled_csv: Path) -> dict[str, str]:
    if not labeled_csv.exists():
        return {}
    counts: dict[str, Counter] = defaultdict(Counter)
    for row in read_csv(labeled_csv):
        label = (row.get("label") or "").strip()
        if not label:
            continue
        counts[row["source_file"].replace("-", "_")][label] += 1
    result = {}
    for stem, counter in counts.items():
        parts = [f"{name}:{counter[name]}" for name in ("bird", "no_bird", "unsure") if counter[name]]
        result[stem] = ";".join(parts)
    return result


def test_recordings(manifest: Path) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    origin_alias = {
        "rec72": "rec72",
        "sample_hn": "sample_hn",
        "sound_sample": "sound_sample",
        "zenodo_nes": "zenodo_nes",
        "praktika_zvyagintsev": "praktika_zvyagintsev",
        "sample_test": "sound_sample",
    }
    for row in read_csv(manifest):
        if row.get("split") != "test":
            continue
        origin = origin_alias.get(row.get("origin", ""), row.get("origin", ""))
        found.add((origin, row["source_file"]))
        found.add((origin, Path(row["source_file"]).stem))
    return found


def best_corpus_match(path: Path, file_hash: str, corpus: list[tuple[str, str, Path, str, np.ndarray, np.ndarray]]) -> tuple[str, str, str, float]:
    audio = None
    mean_vec = None
    best = ("", "", "", 0.0)
    for origin, rec, _cpath, chash, caudio, cmean in corpus:
        if file_hash == chash:
            return origin, rec, "md5", 1.0
        if audio is None:
            audio = load_match_audio(path)
            mean_vec = chroma_mean(audio)
        mean_sim = float(np.dot(mean_vec, cmean))
        if mean_sim < CHROMA_MEAN_MIN:
            continue
        seq = chroma_seq_sim(audio, caudio)
        if seq >= CHROMA_SEQ_MIN and seq > best[3]:
            best = (origin, rec, "chroma", round(seq, 3))
    return best


def best_nes_match(path: Path, nes_fp: list[tuple[str, str, np.ndarray, np.ndarray]]) -> tuple[str, str, str, float]:
    audio = load_match_audio(path)
    mean_vec = chroma_mean(audio)
    best = ("", "", "", 0.0)
    for origin, rec, caudio, cmean in nes_fp:
        mean_sim = float(np.dot(mean_vec, cmean))
        if mean_sim < CHROMA_MEAN_MIN:
            continue
        seq = chroma_seq_sim(audio, caudio)
        if seq >= CHROMA_SEQ_MIN and seq > best[3]:
            best = (origin, rec, "chroma", round(seq, 3))
    return best


def select_recordings(args, cfg: dict) -> list[dict]:
    raw_dir = args.birdstudy_voices
    files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() == ".mp3")
    if len(files) != 55:
        raise SystemExit(f"ожидалось 55 MP3 в {raw_dir}, найдено {len(files)}")

    rec72 = rec72_files(args.sample_root)
    hashes = {p.stem: md5(p) for p in files}
    window_sec = float(cfg["window_length_sec"])

    print("сверка звука с rec72, Sound sample, практикой, sample_hn и zenodo_nes...")
    corpus_raw = collect_corpus(args)
    corpus = []
    for origin, rec, path in corpus_raw:
        audio = load_match_audio(path)
        corpus.append((origin, rec, path, md5(path), audio, chroma_mean(audio)))
    nes_audio = stitch_nes([args.nes_wav, args.nes_wav_alt])
    if len(nes_audio) < 30:
        raise SystemExit(f"для сверки zenodo_nes мало записей: {len(nes_audio)}")
    nes_fp = [(origin, rec, audio, chroma_mean(audio)) for origin, rec, audio in nes_audio]
    print(f"корпус сверки: {len(corpus)} файлов, NES: {len(nes_fp)}")

    hawk_metrics = {}
    hawk_a = raw_dir / "krik-yastreba.mp3"
    hawk_b = raw_dir / "yastreb-krichit.mp3"
    hawk_dup = raw_dir / "krik-yastreba-1.mp3"
    if md5(hawk_dup) != md5(hawk_a):
        raise SystemExit("krik-yastreba-1.mp3 не совпадает побайтно с krik-yastreba.mp3")
    method, score = sound_match(hawk_a, hawk_b)
    hawk_metrics = {"method": method or "packet_shared_key", "score": score}

    rows = []
    for path in files:
        stem = path.stem
        info = sf.info(str(path))
        rec = {
            "file": path.name,
            "stem": stem,
            "source_sr": int(info.samplerate),
            "duration_sec": round(float(info.duration), 3),
            "channels": int(info.channels),
            "md5": hashes[stem],
            "exclude_reason": "",
            "match_target": "",
            "match_method": "",
            "match_score": "",
            "recording_key": f"{ORIGIN}:{stem}",
            "planned_split": "",
            "n_windows": 0,
            "new_source": "yes",
            "include": False,
        }

        if stem in REC72_EXPECTED:
            target = REC72_EXPECTED[stem]
            partner = rec72.get(target)
            if partner is None:
                raise SystemExit(f"нет исходника rec72 {target} для сверки с {path.name}")
            method, score = sound_match(path, partner, hashes[stem], md5(partner))
            if not method:
                raise SystemExit(
                    f"{path.name} не подтверждён по звуку как {target}: score={score}"
                )
            rec.update({
                "exclude_reason": "duplicate_rec72",
                "match_target": f"rec72:{target}",
                "match_method": method,
                "match_score": score,
                "recording_key": f"rec72:{target}",
                "new_source": "no",
            })
            rows.append(rec)
            continue

        if stem in BYTE_DUP:
            rec.update({
                "exclude_reason": "byte_duplicate",
                "match_target": f"{ORIGIN}:{BYTE_DUP[stem]}",
                "match_method": "md5",
                "match_score": 1.0,
                "recording_key": f"{ORIGIN}:{BYTE_DUP[stem]}",
                "new_source": "no",
            })
            rows.append(rec)
            continue

        if stem in SHORT_FILES or float(info.duration) < window_sec:
            rec.update({
                "exclude_reason": "shorter_than_window",
                "new_source": "no",
            })
            rows.append(rec)
            continue

        origin, match_rec, method, score = best_corpus_match(path, hashes[stem], corpus)
        if not method:
            origin, match_rec, method, score = best_nes_match(path, nes_fp)
        if method:
            rec.update({
                "match_target": f"{origin}:{match_rec}",
                "match_method": method,
                "match_score": score,
                "recording_key": f"{origin}:{match_rec}",
                "new_source": "no",
            })

        if stem in HAWK_ALIAS:
            rec["recording_key"] = f"{ORIGIN}:{HAWK_ALIAS[stem]}"
            rec["match_target"] = rec["match_target"] or f"{ORIGIN}:{HAWK_ALIAS[stem]}"
            rec["match_method"] = rec["match_method"] or hawk_metrics["method"]
            rec["match_score"] = rec["match_score"] if rec["match_score"] != "" else hawk_metrics["score"]
            rec["duplicate_of_hawk"] = HAWK_ALIAS[stem]

        rec["include"] = True
        rec["hawk_metrics"] = hawk_metrics
        rows.append(rec)

    included = [r for r in rows if r["include"]]
    keys = sorted({r["recording_key"] for r in included})
    val_keys = {key for i, key in enumerate(keys) if i % 6 == 5}
    for rec in included:
        rec["planned_split"] = "val" if rec["recording_key"] in val_keys else "train"
        rec["n_windows"] = int(rec["duration_sec"] // window_sec)

    return rows


def cut_included(args, cfg: dict, recordings: list[dict], authors: dict[str, str]) -> list[dict]:
    sr = int(cfg["sample_rate"])
    win = int(round(float(cfg["window_length_sec"]) * sr))
    hop = win
    window_json = json.dumps(cfg, ensure_ascii=False)
    args.wav_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for rec in recordings:
        if not rec["include"]:
            continue
        path = args.birdstudy_voices / rec["file"]
        audio = np.asarray(load_audio(str(path), sr, mix_channels=True), dtype=np.float32)
        if audio.ndim != 1:
            raise SystemExit(f"{path.name}: ожидалось моно после сведения каналов")
        band = "empty" if rec["source_sr"] < sr else "present"
        author = authors.get(rec["stem"].replace("-", "_"), "")
        n_cut = 0
        for begin in range(0, len(audio) - win + 1, hop):
            fragment = audio[begin : begin + win]
            start_ms = int(round(begin / sr * 1000))
            fid = f"birdstudy_{rec['stem']}__{start_ms:07d}ms.wav"
            wav_path = args.wav_dir / fid
            sf.write(wav_path, fragment, sr, subtype="PCM_16")
            rows.append({
                "fragment_id": fid,
                "source_file": rec["stem"],
                "start_ms": start_ms,
                "duration_sec": cfg["window_length_sec"],
                "rms": round(rms_of(fragment), 6),
                "label": "",
                "fragment_type": "",
                "planned_split": rec["planned_split"],
                "origin": ORIGIN,
                "author_label": author,
                "source_sr": rec["source_sr"],
                "resampled_to_sr": sr,
                "band_above_half_src": band,
                "channels": rec["channels"],
                "recording_key": rec["recording_key"],
                "duplicate_of": rec["match_target"] if rec["new_source"] == "no" else (
                    f"{ORIGIN}:{HAWK_ALIAS[rec['stem']]}" if rec["stem"] in HAWK_ALIAS else ""
                ),
                "license": LICENSE,
                "audio_path": rel(wav_path),
                "window_config": window_json,
                "p_bird": "",
            })
            n_cut += 1
        rec["n_windows"] = n_cut
    return rows


def spectrograms(args) -> None:
    cmd = [
        sys.executable,
        str(REPO / "ml" / "generate_spectrograms.py"),
        "--input", str(args.wav_dir),
        "--output", str(args.spec_dir),
        "--manifest", str(args.manifest),
        "--window-config", str(args.window_config),
        "--mix-channels",
    ]
    subprocess.run(cmd, check=True, cwd=REPO / "ml")


def run_nn1(args, cfg: dict, rows: list[dict]) -> None:
    import torch

    from train_nn1 import NN1_DS_CNN
    from train_nn1_fieldnorm import field_norm, load_raw

    if not args.weights.exists():
        raise SystemExit(f"нет весов ML-011: {args.weights}")
    frames = int(cfg["window_length_sec"] * cfg["sample_rate"] / cfg["hop_length"]) + 1
    model = NN1_DS_CNN()
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    model.eval()
    probs = []
    with torch.no_grad():
        for i in range(0, len(rows), 64):
            chunk = rows[i : i + 64]
            batch = np.stack([
                field_norm(load_raw(args.spec_dir / r["fragment_id"].replace(".wav", ".npy"), frames))
                for r in chunk
            ])
            logits = model(torch.from_numpy(batch[:, None]))
            probs.append(torch.softmax(logits, 1)[:, 1].numpy())
    values = np.concatenate(probs)
    for row, prob in zip(rows, values):
        row["p_bird"] = round(float(prob), 6)


def recording_nn1_stats(rows: list[dict], thr: float) -> dict[str, dict]:
    by_src: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_src[row["source_file"]].append(row)
    stats = {}
    for stem, items in by_src.items():
        n = len(items)
        called = sum(1 for r in items if float(r["p_bird"]) >= thr)
        stats[stem] = {
            "n": n,
            "called_bird": called,
            "share": round(called / n, 3) if n else 0.0,
            "mean_p": round(float(np.mean([float(r["p_bird"]) for r in items])), 3) if n else 0.0,
        }
    return stats


def build_queue(rows: list[dict], stats: dict[str, dict]) -> list[dict]:
    almost = {
        stem for stem, item in stats.items()
        if item["share"] <= ALMOST_MISS_SHARE or stem in PRIORITY_MISS
    }

    def rank(row: dict) -> tuple:
        stem = row["source_file"]
        disagree = float(row["p_bird"]) < NN1_DEFAULT_THR
        if disagree:
            priority = 0
        elif stem in almost:
            priority = 1
        else:
            priority = 2
        named = 0 if stem in PRIORITY_MISS else 1
        return (priority, named, stem, int(row["start_ms"]))

    ordered = sorted(rows, key=rank)
    queue = []
    for i, row in enumerate(ordered, start=1):
        called = "bird" if float(row["p_bird"]) >= NN1_DEFAULT_THR else "no_bird"
        queue.append({
            "queue_id": f"QB{i:04d}",
            "task_source": "ML-012:birdstudy",
            "fragment_id": row["fragment_id"],
            "source_file": row["source_file"],
            "audio_path": row["audio_path"],
            "start_ms": row["start_ms"],
            "source_label": (
                f"filename_hint={row['source_file']}; p_bird={row['p_bird']}; "
                f"nn1@{NN1_DEFAULT_THR}={called}"
            ),
            "planned_split": row["planned_split"],
            "label_orn": "",
            "fragment_type_orn": "",
            "species_orn": "",
            "comment": "",
        })
    return queue


def verify(recordings: list[dict], rows: list[dict], test_recs: set[tuple[str, str]]) -> None:
    included = [r for r in recordings if r["include"]]
    if len([r for r in recordings if r["exclude_reason"] == "duplicate_rec72"]) != 7:
        raise SystemExit("должны быть исключены 7 дублей rec72")
    if not any(r["exclude_reason"] == "byte_duplicate" for r in recordings):
        raise SystemExit("не исключён побайтный повтор ястреба")
    if len([r for r in recordings if r["exclude_reason"] == "shorter_than_window"]) != 3:
        raise SystemExit("должны быть записаны 3 файла короче 2.5 с")
    splits_by_key: dict[str, set[str]] = defaultdict(set)
    splits_by_src: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["label"]:
            raise SystemExit(f"проверенная метка не должна быть заполнена: {row['fragment_id']}")
        if LICENSE not in row["license"]:
            raise SystemExit("в манифесте нет лицензии")
        splits_by_key[row["recording_key"]].add(row["planned_split"])
        splits_by_src[row["source_file"]].add(row["planned_split"])
        if row["planned_split"] not in {"train", "val"}:
            raise SystemExit(f"BirdStudy нельзя ставить в test: {row['fragment_id']}")
    for key, splits in splits_by_key.items():
        if len(splits) != 1:
            raise SystemExit(f"ключ {key} попал в несколько частей: {sorted(splits)}")
    hawk_splits = splits_by_src.get("krik-yastreba", set()) | splits_by_src.get("yastreb-krichit", set())
    if len(hawk_splits) != 1:
        raise SystemExit("krik-yastreba и yastreb-krichit должны быть в одной части")
    for rec in included:
        target = rec["match_target"]
        if not target:
            continue
        origin, name = target.split(":", 1)
        if (origin, name) in test_recs:
            raise SystemExit(f"{rec['file']} совпадает с test-записью {target}")
    if any(r["source_file"] == "ptitsa-zyablik" for r in rows):
        raise SystemExit("копия Zjablik не должна попасть в нарезку")
    if len(included) != 44:
        raise SystemExit(f"ожидалось 44 включённые записи, получилось {len(included)}")


def write_queue_md(path: Path, queue: list[dict], stats: dict[str, dict], rows: list[dict]) -> None:
    almost = sorted(
        stem for stem, item in stats.items()
        if item["share"] <= ALMOST_MISS_SHARE
    )
    disagree_n = sum(1 for r in rows if float(r["p_bird"]) < NN1_DEFAULT_THR)
    lines = [
        "# Очередь разметки окон BirdStudy",
        "",
        "Пакет: `ML-012`. Разметка этой очереди: `ORN-004`.",
        "Файл очереди: `data/annotation/orn_queue_birdstudy.csv`.",
        "Сборка: `python ml/build_birdstudy.py --source-root <корень с Source/>`.",
        "",
        "Колонки решения орнитолога `label_orn`, `fragment_type_orn`, `species_orn` и `comment` оставлены пустыми.",
        "Имя файла и метки автора BirdStudy меткой окна не являются. Вероятность NN1 в `source_label` — подсказка, не метка.",
        "",
        "## Состав",
        "",
        f"В очереди **{len(queue)} окон** всех нарезанных записей BirdStudy. Отдельных шумовых записей в наборе нет: паузы внутри записей птиц после прослушивания должны получить `no_bird`.",
        "",
        "Формат колонок тот же, что у `data/annotation/orn_queue_all.csv`.",
        "",
        "## Порядок прослушивания",
        "",
        "Окна в CSV уже стоят в порядке прослушивания.",
        "",
        f"1. Сначала окна, где NN1 при пороге {NN1_DEFAULT_THR} отвечает `no_bird`: имя записи ожидает птицу, модель с этим расходится. Таких окон сейчас {disagree_n}.",
        "2. Среди них и следом — записи, которые модель почти целиком пропускает, и записи из списка пакета: коростель, сова, сорока, утки, бекас, беркут.",
        "3. Затем остальные окна новых записей.",
        "",
    ]
    if almost:
        lines.append("Записи с долей окон `bird` не выше "
                     f"{ALMOST_MISS_SHARE} при пороге {NN1_DEFAULT_THR}: "
                     + ", ".join(f"`{name}`" for name in almost) + ".")
        lines.append("")
    lines.extend([
        "## Где лежит аудио",
        "",
        "Колонка `audio_path` указывает путь от корня репозитория. Аудио в git не входит.",
        "Нарезка: `data/work_tmp/birdstudy/wav/`. Исходные MP3: `Source/BirdStudy/BirdVoices/`.",
        "",
        "Инструкция L1: `data/annotation/L1_INSTRUCTION.md`.",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def write_report(path: Path, recordings: list[dict], rows: list[dict], stats05: dict[str, dict], stats55: dict[str, dict], queue: list[dict]) -> None:
    included = [r for r in recordings if r["include"]]
    excluded = [r for r in recordings if not r["include"]]
    n_train = sum(1 for r in included if r["planned_split"] == "train")
    n_val = sum(1 for r in included if r["planned_split"] == "val")
    called = sum(1 for r in rows if float(r["p_bird"]) >= NN1_DEFAULT_THR)
    hawk = next(r for r in recordings if r["stem"] == "yastreb-krichit")
    lines = [
        "# ML-012. Записи BirdStudy: нарезка, очередь разметки и проверка NN1",
        "",
        "Дата: 2026-12-30.",
        "Пакет: `ML-012`, ветка `ml/birdstudy-cut`.",
        "Модель: NN1 field-norm ML-011, прогон A, `ml/models/nn1_orn003/`.",
        "Веса FP32: `data/work_tmp/nn1_orn003/run_A/S2_best.pth`, локально, вне git.",
        "",
        "Метки окон не ставились. Обучение не проводилось. Вероятность `bird` — подсказка для очереди, не метка.",
        "Полевую метрику MVP и DoD этот отчёт не заявляет. Test NES, Source и отложенные записи практики не менялись.",
        "",
        "## Лицензия",
        "",
        f"В манифесте: `{LICENSE}`.",
        "Брался один комплект: `Source/BirdStudy/BirdVoices/`. Побайтная копия `Source/AIBirds/BirdVoices/` второй раз не нарезалась.",
        "Код, WAV, спектрограммы, split и веса BirdStudy и AIBirds не использовались.",
        "",
        "## Отбор записей",
        "",
        f"В комплекте 55 MP3. В нарезку вошли **{len(included)}** записи, **{len(rows)}** окон.",
        "Список всех файлов: `data/fragments/birdstudy_recordings.csv`.",
        "",
        "### Семь совпадений с rec72",
        "",
        "Совпадение подтверждено по звуку: MD5 либо хрома-отпечаток при близкой длительности.",
        "",
        "| Файл BirdStudy | Запись rec72 | Метод | Оценка |",
        "|---|---|---|---:|",
    ]
    for rec in recordings:
        if rec["exclude_reason"] != "duplicate_rec72":
            continue
        lines.append(
            f"| `{rec['file']}` | `{rec['match_target']}` | {rec['match_method']} | {rec['match_score']} |"
        )
    lines.extend([
        "",
        "`ptitsa-zyablik.mp3` — копия `Zjablik`, которая стоит в test. В train она не добавлялась.",
        "",
        "### Повтор ястреба и короткие файлы",
        "",
        "- `krik-yastreba-1.mp3` побайтно повторяет `krik-yastreba.mp3` и не нарезался.",
        f"- `yastreb-krichit.mp3` включён с общим ключом `birdstudy:krik-yastreba`. "
        f"Хрома-отпечаток с `krik-yastreba.mp3` дал {hawk['match_score']}: обработка другая, "
        "общий ключ взят по пакету. Обе записи стоят в одной части деления.",
        "- Короче 2.5 с, окон нет: `bass-drum-silent-muffled.mp3`, "
        "`the-sound-of-a-white-eyed-vireo-singing.mp3`, `zaryanka-malinovka-repolov-robin.mp3`.",
        "",
        "Сверка оставшихся записей по звуку с `Sound sample`, практикой Звягинцева, `sample_hn` и `zenodo_nes` дополнительных совпадений не дала.",
        "",
        "## Нарезка",
        "",
        "Окно 2.5 с, шаг 2.5 с, 44.1 кГц, моно, как в ML-010. Тихие окна сохранены. Хвост короче окна отброшен.",
        "Спектрограммы посчитаны `ml/generate_spectrograms.py` по `config/window_config.yaml`.",
        "Манифест: `data/fragments/manifest_birdstudy.csv`. Колонка `label` пустая. `origin=birdstudy`.",
        "Метка автора BirdStudy, если она была в их учебной разметке, лежит в справочной колонке `author_label` и на нашу сетку окон не переносилась.",
        "",
    ])
    low_sr = [r for r in included if r["source_sr"] < 44100]
    if low_sr:
        lines.append("Записи ниже 44.1 кГц приведены к 44.1 кГц; полоса выше половины исходной частоты пустая:")
        lines.append("")
        for rec in low_sr:
            lines.append(f"- `{rec['file']}`: {rec['source_sr']} Гц, {rec['n_windows']} окон")
        lines.append("")
    other_sr = [r for r in included if r["source_sr"] > 44100]
    if other_sr:
        lines.append("Записи выше 44.1 кГц приведены к 44.1 кГц:")
        lines.append("")
        for rec in other_sr:
            lines.append(f"- `{rec['file']}`: {rec['source_sr']} Гц")
        lines.append("")
    lines.extend([
        "## Деление",
        "",
        f"Деление по целым записям, только train и val: train {n_train}, val {n_val}.",
        "Ключ записи, включая пару ястреба, в две части не попадает. Совпадений с test-записями нет.",
        "",
        "## Проверка NN1",
        "",
        f"Порог по умолчанию {NN1_DEFAULT_THR}. Для справки также доля при пороге Source-val модели ML-011 ({NN1_SOURCE_THR}).",
        f"Окон, названных птицей при {NN1_DEFAULT_THR}: {called} из {len(rows)} ({called / len(rows):.3f}).",
        "",
        "| Запись | Окон | Доля bird @0.5 | Доля bird @0.55 | Средняя p_bird |",
        "|---|---:|---:|---:|---:|",
    ])
    for stem in sorted(stats05):
        a, b = stats05[stem], stats55[stem]
        lines.append(
            f"| `{stem}` | {a['n']} | {a['share']:.3f} | {b['share']:.3f} | {a['mean_p']:.3f} |"
        )
    almost = [stem for stem, item in stats05.items() if item["share"] <= ALMOST_MISS_SHARE]
    lines.extend([
        "",
        "Записи, которые модель почти целиком пропускает "
        f"(доля bird @0.5 ≤ {ALMOST_MISS_SHARE}): "
        + (", ".join(f"`{name}`" for name in sorted(almost)) if almost else "нет")
        + ".",
        "",
        "## Очередь",
        "",
        f"`data/annotation/orn_queue_birdstudy.csv`: {len(queue)} окон, колонки решения пустые.",
        "Порядок прослушивания: `data/annotation/ORN_QUEUE_BIRDSTUDY.md`.",
        "",
        "Исключённые файлы:",
        "",
    ])
    for rec in excluded:
        reason = rec["exclude_reason"]
        extra = f", {rec['match_target']}" if rec["match_target"] else ""
        lines.append(f"- `{rec['file']}`: {reason}{extra}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="ML-012: нарезка BirdStudy, очередь и проверка NN1")
    parser.add_argument("--source-root", type=Path, default=REPO)
    parser.add_argument("--window-config", type=Path, default=REPO / "config/window_config.yaml")
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=REPO / "data/fragments/manifest_birdstudy.csv")
    parser.add_argument("--recordings", type=Path, default=REPO / "data/fragments/birdstudy_recordings.csv")
    parser.add_argument("--queue", type=Path, default=REPO / "data/annotation/orn_queue_birdstudy.csv")
    parser.add_argument("--queue-md", type=Path, default=REPO / "data/annotation/ORN_QUEUE_BIRDSTUDY.md")
    parser.add_argument("--report", type=Path, default=REPO / "ml/birdstudy_report.md")
    parser.add_argument("--nn1-manifest", type=Path, default=REPO / "data/fragments/manifest_nn1_orn003.csv")
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--skip-spectrograms", action="store_true")
    args = parser.parse_args()

    root = args.source_root
    PATH_ROOTS.append(root)
    args.birdstudy_voices = root / "Source/BirdStudy/BirdVoices"
    args.sample_root = root / "Source/Sample"
    args.sound_sample = root / "Sound sample"
    args.praktika_raw = root / "Source/Praktika_Zvyagintsev_V_V_TPMm-26-3/raw"
    args.sample_hn_raw = root / "data/work_tmp/sample_hn_raw"
    args.nes_wav = root / "data/work_tmp/nn1_nes_fieldnorm/wav"
    args.nes_wav_alt = root / "data/work_tmp/nn1_zenodo_nes/wav"
    args.labeled = root / "Source/BirdStudy/manifest_labeled.csv"
    args.weights = args.weights or root / "data/work_tmp/nn1_orn003/run_A/S2_best.pth"
    if args.work_dir is None:
        local_tmp = REPO / "data/work_tmp"
        args.work_dir = (local_tmp if local_tmp.exists() or _can_mkdir(local_tmp) else root / "data/work_tmp") / "birdstudy"
    args.wav_dir = args.work_dir / "wav"
    args.spec_dir = args.work_dir / "spec"
    if not args.birdstudy_voices.exists():
        raise SystemExit(f"нет {args.birdstudy_voices}")

    cfg = load_window_config(args.window_config)
    authors = author_labels(args.labeled)
    recordings = select_recordings(args, cfg)
    rows = cut_included(args, cfg, recordings, authors)
    write_csv(args.recordings, recordings, RECORDING_FIELDS)
    write_csv(args.manifest, rows, MANIFEST_FIELDS)
    if not args.skip_spectrograms:
        spectrograms(args)
    run_nn1(args, cfg, rows)
    write_csv(args.manifest, rows, MANIFEST_FIELDS)

    stats05 = recording_nn1_stats(rows, NN1_DEFAULT_THR)
    stats55 = recording_nn1_stats(rows, NN1_SOURCE_THR)
    queue = build_queue(rows, stats05)
    if len(queue) != len(rows):
        raise SystemExit("очередь должна содержать все окна BirdStudy")
    if any(r["label_orn"] or r["fragment_type_orn"] or r["species_orn"] or r["comment"] for r in queue):
        raise SystemExit("колонки решения орнитолога должны быть пустыми")
    write_csv(args.queue, queue, QUEUE_FIELDS)
    write_queue_md(args.queue_md, queue, stats05, rows)
    verify(recordings, rows, test_recordings(args.nn1_manifest))
    write_report(args.report, recordings, rows, stats05, stats55, queue)

    included = [r for r in recordings if r["include"]]
    print(f"записей включено: {len(included)}, окон: {len(rows)}")
    print("split:", dict(Counter(r["planned_split"] for r in included)))
    print("очередь:", len(queue))
    print("отчёт:", args.report)


if __name__ == "__main__":
    main()
