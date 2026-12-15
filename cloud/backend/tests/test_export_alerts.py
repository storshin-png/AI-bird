import csv
import hashlib
import hmac
import io
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

from backend.ingest import IngestService, Status
from backend.red_book_alerts import QUERY, deliver_once
from backend.export_api import export_features

from .conftest import bearer, needs_db
from .test_ingest import send, ts


@needs_db
def test_export_scoped_and_csv(db, api, tokens, engine):
    client = db.client()
    device = db.device("export", client_id=client)
    assert send(IngestService(engine), f"birdnet/{device}/event",
                event_id=str(uuid4()), timestamp_utc=ts(), azimuth_geo_deg=10,
                azimuth_confidence=0.9).status is Status.STORED
    path = "/api/v1/export/tracks"
    params = {"device_id": device}
    headers = bearer(tokens, "b2b_client", client)
    assert api.get(path, params=params).status_code == 401
    assert api.get(path, params=params, headers=bearer(tokens, "field_engineer")).status_code == 403
    geo = api.get(path, params=params, headers=headers)
    assert geo.status_code == 200
    assert len(geo.json()["features"]) == 1
    data = api.get(path, params={**params, "format": "csv"}, headers=headers)
    assert data.status_code == 200
    rows = list(csv.DictReader(io.StringIO(data.content.decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["level"] == "L0"
    assert json.loads(rows[0]["geometry"]) == geo.json()["features"][0]["geometry"]
    assert not api.get(path, params=params, headers=bearer(tokens, "b2b_client", uuid4())).json()["features"]


def test_csv_formula_sanitization():
    feature = {"type": "Feature", "id": "1", "geometry": None,
               "properties": {"device_id": "=1+1"}}
    response = export_features({"type": "FeatureCollection", "features": [feature]}, "csv", "tracks")
    row = next(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert row["device_id"] == "'=1+1"


@needs_db
def test_red_book_webhook_local(db):
    from redis import Redis
    from sqlalchemy import create_engine
    from .conftest import DB_URL
    from pathlib import Path
    from urllib.parse import quote

    stand = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
                 if "=" in line and not line.startswith("#"))
    store = Redis.from_url(f"redis://:{quote(stand['REDIS_PASSWORD'], safe='')}@127.0.0.1:6379/15")
    species = db.scalar("INSERT INTO species(scientific_name,red_book_flag) VALUES (:n,true) RETURNING id",
                        n=f"synthetic-test-{uuid4()}")
    device = db.device("alert")
    event = uuid4()
    db.exec("INSERT INTO events(event_id,timestamp_utc,device_id,nn3_species_id,status) VALUES (:e,:ts,:d,:s,'done')",
            e=event, ts=datetime.now(UTC), d=device, s=species)
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((body, self.headers["X-AIBird-Signature"], self.headers["Idempotency-Key"]))
            self.send_response(200)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/test"
    engine = create_engine(DB_URL)
    try:
        with engine.connect() as conn:
            selected = next(row for row in conn.execute(QUERY, {"since": datetime(2020, 1, 1, tzinfo=UTC)}).mappings()
                            if row["event_id"] == event)
        assert deliver_once(store, url, "test-secret", selected)
        assert not deliver_once(store, url, "test-secret", selected)
        assert len(received) == 1
        content, signature, identity = received[0]
        assert signature == "sha256=" + hmac.new(b"test-secret", content, hashlib.sha256).hexdigest()
        assert identity.endswith(str(species))
        assert json.loads(content)["type"] == "red_book_detection"
        assert "coordinates" not in json.loads(content)
    finally:
        key = f"aibird:red-book:{hashlib.sha256(url.encode()).hexdigest()}:{event}:{species}"
        store.delete(key)
        store.close()
        engine.dispose()
        server.shutdown()
        server.server_close()
        db.exec("DELETE FROM events WHERE event_id=:e", e=event)
        db.exec("DELETE FROM species WHERE id=:s", s=species)
