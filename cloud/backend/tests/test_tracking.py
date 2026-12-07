import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from backend.ingest import IngestService, Status

from .conftest import bearer, needs_db
from .test_ingest import send, ts

pytestmark = needs_db


def test_single_sensor_geometry(engine, api, tokens, db):
    client_id = db.client()
    device = db.device("tracking", client_id=client_id)
    ingest = IngestService(engine)
    for seconds, angle, confidence in [(60, 350, 0.9), (50, 10, 0.8), (40, 75, 0.2)]:
        packet = dict(event_id=str(uuid4()), timestamp_utc=ts(seconds), azimuth_geo_deg=angle,
                      azimuth_confidence=confidence, bearing_quality="good", track_id="north")
        assert send(ingest, f"birdnet/{device}/event", **packet).status == Status.STORED
    assert send(ingest, f"birdnet/{device}/event", **packet).status == Status.DUPLICATE
    rays = db.exec("SELECT ST_Length(geom::geography) AS meters FROM bearings WHERE device_id = :d", d=device)
    assert sorted(row.meters for row in rays if row.meters is not None) == pytest.approx([3000, 3000])
    path = "/api/v1/tracks"
    assert api.get(path).status_code == 401
    foreign = api.get(path, params={"device_id": device}, headers=bearer(tokens, "b2b_client", uuid4()))
    assert foreign.status_code == 200 and foreign.json()["features"] == []
    own = api.get(path, params={"device_id": device}, headers=bearer(tokens, "b2b_client", client_id))
    assert own.status_code == 200
    geojson = own.json()
    assert geojson["type"] == "FeatureCollection"
    assert sorted(feature["properties"]["level"] for feature in geojson["features"]) == ["L0", "L0", "L1"]
    track = next(feature for feature in geojson["features"] if feature["properties"]["level"] == "L1")
    assert track["properties"]["bearing"] == pytest.approx(0)
    assert track["properties"]["bearing_change"] == pytest.approx(20)
    assert track["geometry"]["type"] == "Polygon"
    assert db.scalar("SELECT count(*) FROM track_events WHERE track_id = :t", t=track["id"]) == 2
    if export := os.environ.get("AIBIRD_TRACKING_TEST_GEOJSON"):
        Path(export).write_text(json.dumps(geojson, indent=2), encoding="utf-8")
