import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from redis import Redis

from backend.app import create_app

asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
stand = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines() if "=" in line and not line.startswith("#"))
dsn = 'postgresql://{}:{}@127.0.0.1:5432/{}'.format(quote(stand['POSTGRES_USER'], safe=''), quote(stand['POSTGRES_PASSWORD'], safe=''), quote(stand['POSTGRES_DB'], safe=''))
suffix = uuid4().hex[:8]
out = Path("simulator/out") / f"wav-{suffix}"
os.environ.update(
    WAV_S3_BUCKET=f"aibird-smoke-{suffix}", WAV_S3_ENDPOINT="http://127.0.0.1:9000",
    WAV_S3_ACCESS_KEY=stand["MINIO_ROOT_USER"], WAV_S3_SECRET_KEY=stand["MINIO_ROOT_PASSWORD"],
    WAV_CELERY_BROKER_URL=f"redis://:{quote(stand['REDIS_PASSWORD'], safe='')}@127.0.0.1:6379/{os.environ.get('WAV_SMOKE_REDIS_DB', '0')}",
)
app = create_app()
services = app.state.wav_services
services.storage.create_bucket(Bucket=services.bucket)
subprocess.run([sys.executable, "-m", "simulator", "--register", "--devices", "1", "--singles", "1",
                "--tracks", "0", "--prefix", f"wav-{suffix}", "--out", str(out)], check=True)
event = json.loads((out / "events.jsonl").read_text(encoding="utf-8").splitlines()[0])
data = {k: event[k] for k in ("event_id", "device_id", "timestamp_utc")}
body = (out / event["wav"]).read_bytes()
with psycopg.connect(dsn, autocommit=True) as db:
    db.execute("INSERT INTO events (event_id, timestamp_utc, device_id) VALUES (%s, %s, %s)", tuple(data[k] for k in ("event_id", "timestamp_utc", "device_id")))
    with TestClient(app) as client:
        for index in range(2):
            response = client.post("/api/v1/ingest/wav", data=data, files={"file": ("event.wav", body, "audio/wav")})
            assert response.status_code == 202, response.text
            assert response.json()["status"] == "queued"
        url = response.json()["wav_url"]
        assert "X-Amz-Expires=900" in url
        downloaded = httpx.get(url)
        assert downloaded.status_code == 200 and downloaded.content == body, downloaded.status_code
        invalid = client.post("/api/v1/ingest/wav", data=data, files={"file": ("bad.wav", body[:-1], "audio/wav")})
        assert invalid.status_code == 422, invalid.text
        conflict = client.post("/api/v1/ingest/wav", data=data, files={"file": ("changed.wav", body[:-1]+bytes([body[-1]^1]), "audio/wav")})
        assert conflict.status_code == 409, conflict.text
    rows = db.execute("SELECT status, wav_s3_key FROM events WHERE event_id = %s", (event["event_id"],)).fetchall()
    assert len(rows) == 1 and rows[0][0] == "queued"
    storage = services.storage.list_objects_v2(Bucket=services.bucket)
    assert storage["KeyCount"] == 1 and storage["Contents"][0]["Key"] == rows[0][1]
    queue = Redis.from_url(os.environ["WAV_CELERY_BROKER_URL"])
    jobs = [json.loads(job)["headers"] for job in queue.lrange("wav", 0, -1)]
    assert sum(job["id"] == event["event_id"] for job in jobs) == 1
print(f"PASS {event['event_id']}: 1 row, 1 S3 object, 1 job, {len(body)} bytes, TTL 900s, HTTP 422/409")
