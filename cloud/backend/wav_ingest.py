import hashlib
import io
import os
import wave
from datetime import UTC, datetime, timedelta
from uuid import UUID

import boto3
from boto3.exceptions import Boto3Error
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from celery import Celery
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from kombu.exceptions import OperationalError
from pydantic import AwareDatetime
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from simulator.wav import load_format

from .ingest import lock_event

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])
MAX_BYTES = 4 * 1024 * 1024


def validate_wav(data: bytes) -> None:
    fmt = load_format()
    try:
        with wave.open(io.BytesIO(data), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (4, 2, fmt.sample_rate):
                raise ValueError
            frames = audio.getnframes()
            if frames != fmt.frames or len(audio.readframes(frames)) != frames * 8:
                raise ValueError
    except (wave.Error, EOFError, ValueError) as exc:
        raise HTTPException(422, "Expected a complete 4-channel PCM16 WAV matching window_config.yaml") from exc


class WavServices:
    def __init__(self):
        self.bucket = os.environ["WAV_S3_BUCKET"]
        endpoint = os.environ["WAV_S3_ENDPOINT"]
        public_endpoint = os.environ.get("WAV_S3_PUBLIC_ENDPOINT") or endpoint
        options = {
            "aws_access_key_id": os.environ["WAV_S3_ACCESS_KEY"],
            "aws_secret_access_key": os.environ["WAV_S3_SECRET_KEY"],
            "region_name": "us-east-1",
            "config": Config(signature_version="s3v4", connect_timeout=3, read_timeout=5),
        }
        self.storage = boto3.client("s3", endpoint_url=endpoint, **options)
        self.signer = self.storage if public_endpoint == endpoint else boto3.client(
            "s3", endpoint_url=public_endpoint, **options,
        )
        self.queue = Celery(broker=os.environ["WAV_CELERY_BROKER_URL"])
        self.queue.conf.broker_connection_timeout = 3

    def store(self, key: str, data: bytes) -> None:
        self.storage.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType="audio/wav")

    def enqueue(self, event_id: UUID, key: str) -> None:
        self.queue.send_task(
            "backend.process_wav", kwargs={"event_id": str(event_id), "wav_s3_key": key},
            task_id=str(event_id), queue="wav", retry=False,
        )

    def download_url(self, key: str) -> str:
        return self.signer.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=900,
        )


@router.post("/wav", status_code=202)
async def upload_wav(
    request: Request,
    event_id: UUID = Form(),
    device_id: str = Form(min_length=1, max_length=128),
    timestamp_utc: AwareDatetime = Form(),
    file: UploadFile = File(),
):
    skew = timedelta(seconds=request.app.state.settings.max_future_skew_seconds)
    if timestamp_utc > datetime.now(UTC) + skew:
        raise HTTPException(422, "Event timestamp is in the future")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "WAV exceeds the upload limit")
    validate_wav(data)
    services = request.app.state.wav_services
    if services is None:
        raise HTTPException(503, "WAV ingest is not configured")

    key = f"events/{event_id}/{hashlib.sha256(data).hexdigest()}.wav"
    params = {"event_id": event_id, "device_id": device_id, "ts": timestamp_utc, "key": key}
    engine = request.app.state.engine
    try:
        async with engine.begin() as conn:
            await lock_event(conn, event_id)
            device = (await conn.execute(text(
                "SELECT client_id FROM devices WHERE device_id = :device_id AND status <> 'retired' FOR SHARE"
            ), params)).first()
            if device is None:
                raise HTTPException(404, "Active device not found")
            event = (await conn.execute(text(
                "SELECT device_id, timestamp_utc, wav_s3_key FROM events WHERE event_id = :event_id"
            ), params)).first()
            if event and (event.device_id != device_id or event.timestamp_utc != timestamp_utc
                          or event.wav_s3_key not in (None, key)):
                raise HTTPException(409, "Event metadata or WAV differs from the original")
            if not event or event.wav_s3_key is None:
                await run_in_threadpool(services.store, key, data)
                if event:
                    await conn.execute(text(
                        "UPDATE events SET wav_s3_key = :key, updated_at = now() "
                        "WHERE event_id = :event_id AND timestamp_utc = :ts"
                    ), params)
                else:
                    await conn.execute(text(
                        "INSERT INTO events (event_id, timestamp_utc, device_id, client_id, wav_s3_key) "
                        "VALUES (:event_id, :ts, :device_id, :client_id, :key)"
                    ), {**params, "client_id": device.client_id})
        async with engine.begin() as conn:
            await lock_event(conn, event_id)
            status = (await conn.execute(text(
                "SELECT status FROM events WHERE event_id = :event_id AND timestamp_utc = :ts"
            ), params)).scalar_one()
            if status == "received":
                await run_in_threadpool(services.enqueue, event_id, key)
                await conn.execute(text(
                    "UPDATE events SET status = 'queued', updated_at = now() "
                    "WHERE event_id = :event_id AND timestamp_utc = :ts"
                ), params)
                status = "queued"
        url = await run_in_threadpool(services.download_url, key)
    except (BotoCoreError, ClientError, Boto3Error, OperationalError, OSError) as exc:
        raise HTTPException(503, "WAV storage or queue unavailable; retry the same upload") from exc
    return {"event_id": event_id, "status": status, "wav_url": url}
