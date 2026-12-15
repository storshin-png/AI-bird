"""Celery worker for locally queued WAV uploads."""

import hashlib
import os
from functools import lru_cache
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from celery import Celery
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from .classification import classify, save_classification
from .config import Settings
from .ingest import EVENT_LOCK
from .logs import get_logger
from .wav_ingest import MAX_BYTES, WavServices, validate_wav

app = Celery("aibird-wav", broker=os.environ.get("WAV_CELERY_BROKER_URL"))
log = get_logger("wav_worker")
MAX_RETRIES = 3


@lru_cache
def resources():
    engine = create_engine(Settings.from_env().database_url, poolclass=NullPool)
    return engine, WavServices()


def run_model_stub(data: bytes, key: str) -> None:
    """Check that the model input is intact. Leave detection fields untouched."""
    if len(data) > MAX_BYTES or key.rsplit("/", 1)[-1] != hashlib.sha256(data).hexdigest() + ".wav":
        raise ValueError("WAV does not match its stored content hash")
    validate_wav(data)


@app.task(
    bind=True, name="backend.process_wav", acks_late=True,
    reject_on_worker_lost=True, max_retries=MAX_RETRIES, ignore_result=True,
)
def process_wav(self, event_id: str, wav_s3_key: str) -> None:
    event_id = str(UUID(event_id))
    engine, services = resources()
    params = {"event_id": event_id, "key": wav_s3_key}
    with engine.begin() as conn:
        conn.execute(EVENT_LOCK, {"event_id": event_id})
        event = conn.execute(text(
            "SELECT timestamp_utc, status FROM events "
            "WHERE event_id = :event_id AND wav_s3_key = :key"
        ), params).one_or_none()
        if event is None or event.status not in {"queued", "received", "processing"}:
            return

        failure = None
        try:
            response = services.storage.get_object(Bucket=services.bucket, Key=wav_s3_key)
            with response["Body"] as stream:
                data = stream.read(MAX_BYTES + 1)
                run_model_stub(data, wav_s3_key)
                result = classify(data)
                if result is not None:
                    save_classification(conn, event_id, event.timestamp_utc, result)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code not in {"NoSuchKey", "NotFound", "404"} and self.request.retries < MAX_RETRIES:
                raise self.retry(exc=exc, countdown=2 ** self.request.retries)
            failure = type(exc).__name__
        except (BotoCoreError, OSError) as exc:
            if self.request.retries < MAX_RETRIES:
                raise self.retry(exc=exc, countdown=2 ** self.request.retries)
            failure = type(exc).__name__
        except (HTTPException, ValueError, ImportError, AttributeError, RuntimeError) as exc:
            failure = type(exc).__name__

        conn.execute(text(
            "UPDATE events SET status = :status, updated_at = now(), "
            "quality_flag = CASE WHEN :failed THEN 'pipeline_error' ELSE quality_flag END "
            "WHERE event_id = :event_id AND timestamp_utc = :ts"
        ), {**params, "ts": event.timestamp_utc, "status": "error" if failure else "done",
            "failed": failure is not None})
        if failure:
            log.error("pipeline_error", event_id=event_id, reason=failure)
