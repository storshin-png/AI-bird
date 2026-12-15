from uuid import uuid4

import pytest

from backend.ingest import IngestService, Status

from .conftest import bearer, needs_db
from .test_ingest import send, ts


@pytest.mark.parametrize("local,geo,confidence,reported,expected,visible", [
    (350, 10, 0.5, "good", "good", True),
    (350, 10.2, 0.9, "good", "good", True),
    (350, 40, 0.9, "good", "ambiguous", False),
    (350, 10, 0.49, "good", "poor", False),
    (350, 10, None, "good", "poor", False),
    (350, 10, 0.9, "ambiguous", "ambiguous", False),
    (350, 10, 0.9, "poor", "poor", False),
    (None, 10, 0.9, "good", "medium", True),
])
@needs_db
def test_direction_quality(engine, db, api, tokens, local, geo, confidence, reported, expected, visible):
    device = db.device("qa")
    db.exec("UPDATE devices SET orientation_deg=20 WHERE device_id=:d", d=device)
    payload = dict(event_id=str(uuid4()), timestamp_utc=ts(), azimuth_device_deg=local,
                   azimuth_geo_deg=geo, azimuth_confidence=confidence, bearing_quality=reported)
    assert send(IngestService(engine), f"birdnet/{device}/event", **payload).status == Status.STORED
    row = db.exec("SELECT bearing_quality, geom IS NOT NULL FROM bearings WHERE event_id=:e",
                  e=payload["event_id"])[0]
    assert tuple(row) == (expected, visible)
    response = api.get("/api/v1/tracks", params={"device_id": device},
                       headers=bearer(tokens, "super_admin"))
    assert response.status_code == 200
    assert bool(response.json()["features"]) == visible
