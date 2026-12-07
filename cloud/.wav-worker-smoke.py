import os
import runpy
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import psycopg

os.environ["WAV_SMOKE_REDIS_DB"] = "14"
upload = runpy.run_path(".wav-smoke.py")
services = upload["services"]
event = upload["event"]
event_id = event["event_id"]
out = upload["out"]
missing_id = uuid4()
missing_key = f"events/{missing_id}/missing.wav"

with psycopg.connect(upload["dsn"], autocommit=True) as db:
    db.execute(
        "INSERT INTO events (event_id, timestamp_utc, device_id, wav_s3_key, status) VALUES (%s, %s, %s, %s, 'queued')",
        (missing_id, event["timestamp_utc"], event["device_id"], missing_key),
    )
    services.enqueue(missing_id, missing_key)

    def state(id):
        return db.execute(
            "SELECT status, quality_flag, updated_at, nn3_species_id FROM events WHERE event_id = %s", (id,)
        ).fetchone()

    with (out / "worker.log").open("w") as log:
        worker = subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "backend.wav_worker:app", "worker",
             "--pool=solo", "--queues=wav", "--loglevel=INFO", "--without-gossip",
             "--without-mingle", "--without-heartbeat"], stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            def wait_for(check):
                for _ in range(160):
                    if check():
                        return
                    if worker.poll() is not None:
                        break
                    time.sleep(0.25)
                raise RuntimeError(f"Worker did not complete check; see {out / 'worker.log'}")

            wait_for(lambda: state(event_id)[0] == "done" and state(missing_id)[:2] == ("error", "pipeline_error"))
            before = state(event_id)
            assert before[3] is None
            services.enqueue(event_id, upload["rows"][0][1])
            wait_for(lambda: (out / "worker.log").read_text(errors="replace").count(
                f"Task backend.process_wav[{event_id}] succeeded"
            ) >= 2)
            assert state(event_id) == before
            print(f"PASS {event_id}: done; duplicate left row unchanged; missing object retained as error; {out}")
        finally:
            worker.terminate()
            worker.wait(timeout=10)
