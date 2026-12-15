import json
import argparse
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import paho.mqtt.client as mqtt
import psycopg

settings = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
                if "=" in line and not line.startswith("#"))
parser = argparse.ArgumentParser(description="Local synthetic MQTT/WAV integration load")
parser.add_argument("wav", type=Path, help="Synthetic 4-channel WAV from the simulator")
args = parser.parse_args()
wav = args.wav.read_bytes()
suffix = uuid4().hex[:8]
device = "integration-" + suffix
client = httpx.Client(timeout=60, trust_env=False)
auth = client.post("http://127.0.0.1:8001/api/v1/auth/login", json={
    "email": settings["DEMO_EMAIL"], "password": settings["DEMO_PASSWORD"],
})
auth.raise_for_status()
headers = {"Authorization": "Bearer " + auth.json()["access_token"]}
root = "http://127.0.0.1:8000/api/v1"
response = client.post(root + "/devices", headers=headers,
    json={"device_id": device, "latitude": 53.4, "longitude": 59, "orientation_deg": 20, "status": "active"})
response.raise_for_status()
stamp = datetime.now(UTC).isoformat()
events = [str(uuid4()) for _ in range(1000)]

def payload(event_id, confidence=0.9):
    return json.dumps({"event_id": event_id, "timestamp_utc": stamp,
        "azimuth_device_deg": 350, "azimuth_geo_deg": 10, "azimuth_confidence": confidence, "bearing_quality": "good"})

publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
publisher.connect("127.0.0.1", 1883)
publisher.loop_start()
db = psycopg.connect(host="127.0.0.1", dbname=settings["POSTGRES_DB"], user=settings["POSTGRES_USER"],
                     password=settings["POSTGRES_PASSWORD"], autocommit=True)

def count():
    return db.execute("SELECT count(*) FROM events WHERE device_id=%s", (device,)).fetchone()[0]

def wait_for(check, seconds=120):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if check():
            return
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for test data")

try:
    start = time.monotonic()
    topic = f"birdnet/{device}/event"
    messages = [publisher.publish(topic, payload(eid), qos=1) for eid in events]
    for message in messages:
        message.wait_for_publish(timeout=30)
        assert message.is_published()
    wait_for(lambda: count() == 1000)
    elapsed = time.monotonic() - start
    replay = publisher.publish(topic, payload(events[0]), qos=1)
    replay.wait_for_publish(timeout=5)
    time.sleep(0.5)
    assert count() == 1000
    features = client.get(root + "/tracks", params={"device_id": device, "limit": 500}, headers=headers)
    features.raise_for_status()
    assert len(features.json()["features"]) == 500
    form = {"event_id": events[0], "device_id": device, "timestamp_utc": stamp}
    start_wav = time.monotonic()
    upload = client.post(root + "/ingest/wav", data=form, files={"file": ("synthetic.wav", wav, "audio/wav")})
    upload.raise_for_status()
    def status():
        return db.execute("SELECT status FROM events WHERE event_id=%s", (events[0],)).fetchone()[0]
    wait_for(lambda: status() in {"done", "error"}, 40)
    wav_elapsed = time.monotonic()-start_wav
    assert status() == "done"
    downloaded = client.get(upload.json()["wav_url"])
    assert downloaded.status_code == 200 and downloaded.content == wav
    invalid_form = {**form, "event_id": str(uuid4())}
    invalid = client.post(root + "/ingest/wav", data=invalid_form, files={"file": ("bad.wav", wav[:-1], "audio/wav")})
    assert invalid.status_code == 422
    repeat = client.post(root + "/ingest/wav", data=form, files={"file": ("synthetic.wav", wav, "audio/wav")})
    assert repeat.status_code == 202 and count() == 1000
    export = client.get(root + "/export/tracks", params={"device_id": device, "format": "csv"}, headers=headers)
    assert export.status_code == 200 and export.content.startswith(b"\xef\xbb\xbf")
    print(json.dumps({"test_device": device, "events": count(), "seconds": round(elapsed, 3),
        "events_per_second": round(1000/elapsed, 2), "wav_to_done_seconds": round(wav_elapsed, 3),
        "wav_bytes": len(wav), "duplicate": "passed", "bad_wav_http": invalid.status_code,
        "map_features": len(features.json()["features"]), "csv": "passed"}, indent=2))
finally:
    publisher.disconnect()
    publisher.loop_stop()
    db.close()
    client.close()
