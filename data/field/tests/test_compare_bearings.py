import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compare_bearings import compare


def test_wraparound_summary_and_missing():
    a, b, c, d = [("stand", "sensor", f"{i}.wav") for i in range(4)]
    reference = {
        a: {"bearing_quality": "good", "num_sources": "1", "azimuth_deg": "0", "distance_m": "5"},
        b: {"bearing_quality": "medium", "num_sources": "1", "azimuth_deg": "90", "distance_m": "5"},
        c: {"bearing_quality": "good", "num_sources": "1", "azimuth_deg": "180", "distance_m": "10"},
        d: {"bearing_quality": "ambiguous", "num_sources": "1", "azimuth_deg": "0", "distance_m": "5"},
    }
    report = compare(reference, {a: {"azimuth_geo_deg": "359"}, b: {"azimuth_geo_deg": "85"}})
    assert [row["error_deg"] for row in report["measurements"]] == [1, 5]
    assert report["by_distance_m"][5] == dict(
        eligible=2, missing=0, matched=2, mean_error_deg=3, median_error_deg=3, max_error_deg=5,
    )
    assert report["by_distance_m"][10]["matched"] == 0
    assert report["missing_predictions"] == [c]
    assert report["excluded"] == {"ambiguous": 1}


def test_rejects_prediction_without_reference():
    with pytest.raises(ValueError):
        compare({}, {("stand", "sensor", "unknown.wav"): {"azimuth_geo_deg": "5"}})
