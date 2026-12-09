"""Compare geographic azimuth predictions with a direction stand session."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from check_stand import HERE, MARKS, QUALITY, SESSION_COLUMNS, read_table

KEY_COLUMNS = ["session_id", "device_id", "file"]
PREDICTION_COLUMNS = [*KEY_COLUMNS, "azimuth_geo_deg"]


def load_index(path, columns):
    missing, rows = read_table(path, columns)
    if missing:
        raise ValueError(f"{path.name}: отсутствуют колонки {', '.join(missing)}")
    indexed = {}
    for number, row in enumerate(rows, start=2):
        key = tuple(row[column] for column in KEY_COLUMNS)
        if not all(key) or key in indexed:
            raise ValueError(f"{path.name}:{number}: пустой или повторяющийся ключ {key}")
        indexed[key] = row
    return indexed


def angle(value):
    degrees = float(value)
    if not math.isfinite(degrees) or not 0 <= degrees < 360:
        raise ValueError(f"Азимут должен быть в диапазоне [0, 360): {value!r}")
    return degrees


def compare(reference, predictions):
    unexpected = predictions.keys() - reference.keys()
    if unexpected:
        raise ValueError(f"Прогнозы без эталона: {sorted(unexpected)}")

    estimates = {key: angle(row["azimuth_geo_deg"]) for key, row in predictions.items()}
    groups = defaultdict(list)
    by_distance = defaultdict(lambda: {"eligible": 0, "missing": 0})
    excluded = defaultdict(int)
    matched = []
    missing = []
    for key, row in sorted(reference.items()):
        quality = row["bearing_quality"]
        if quality and quality not in QUALITY:
            raise ValueError(f"{key}: неизвестное качество {quality!r}")
        if row["num_sources"] != "1" or quality not in {"good", "medium"}:
            excluded["multiple_or_unknown_sources" if row["num_sources"] != "1" else quality or "unreviewed"] += 1
            continue
        target = angle(row["azimuth_deg"])
        distance = int(row["distance_m"])
        if distance not in MARKS:
            raise ValueError(f"{key}: дистанция отсутствует в схеме стенда")
        by_distance[distance]["eligible"] += 1
        if key not in estimates:
            by_distance[distance]["missing"] += 1
            missing.append(key)
            continue
        estimate = estimates[key]
        error = abs((estimate - target + 180) % 360 - 180)
        groups[distance].append(error)
        matched.append({**dict(zip(KEY_COLUMNS, key)), "distance_m": distance,
                        "reference_deg": target, "estimate_deg": estimate, "error_deg": error})

    return {
        "by_distance_m": {
            distance: {**counts, "matched": len(errors),
                       "mean_error_deg": mean(errors) if errors else None,
                       "median_error_deg": median(errors) if errors else None,
                       "max_error_deg": max(errors) if errors else None}
            for distance, counts in sorted(by_distance.items()) for errors in [groups[distance]]
        },
        "measurements": matched,
        "missing_predictions": missing,
        "excluded": dict(excluded),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--session", type=Path, default=HERE / "stand_session.csv")
    args = parser.parse_args()
    try:
        report = compare(load_index(args.session, SESSION_COLUMNS),
                         load_index(args.predictions, PREDICTION_COLUMNS))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["measurements"] and not report["missing_predictions"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
