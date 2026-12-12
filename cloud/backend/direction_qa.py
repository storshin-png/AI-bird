"""Check the quality of a bearing before building map geometry."""

MIN_CONFIDENCE = 0.5
ORIENTATION_ROUNDING_TOLERANCE_DEG = 0.2


def assess_bearing(azimuth_device, azimuth_geo, orientation, confidence, reported_quality):
    if reported_quality == "ambiguous":
        return "ambiguous", "reported_ambiguous"
    if reported_quality == "poor" or confidence is None or confidence < MIN_CONFIDENCE:
        return "poor", "insufficient_confidence"
    if orientation is None or azimuth_device is None:
        return "medium", "orientation_unverified"

    expected = (azimuth_device + orientation) % 360
    difference = abs((azimuth_geo - expected + 180) % 360 - 180)
    if difference > ORIENTATION_ROUNDING_TOLERANCE_DEG + 1e-9:
        return "ambiguous", "orientation_mismatch"
    return reported_quality or "medium", "orientation_consistent"
