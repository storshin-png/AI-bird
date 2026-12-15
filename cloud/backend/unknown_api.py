"""Review unknown audio classifications."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from auth_service import ClientScope, JWTClaims, Permission, require_permission, require_scope

router = APIRouter(prefix="/api/v1/unknown-queue", tags=["unknown-queue"])
can_read = require_permission(Permission.UNKNOWN_QUEUE_READ)
can_verify = require_permission(Permission.UNKNOWN_QUEUE_VERIFY)
client_scope = require_scope("client")


class Review(BaseModel):
    decision: Literal["verified", "rejected"]
    species_id: UUID | None = None
    comment: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_decision(self):
        if (self.decision == "verified") != (self.species_id is not None):
            raise ValueError("A verified review requires a species; rejection must omit it")
        return self


@router.get("", dependencies=[Depends(can_read)])
async def unknown_list(
    request: Request, status: Literal["pending", "verified", "rejected"] = "pending",
    limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
    scope: ClientScope = Depends(client_scope),
):
    where, params = scope.sql("e.client_id")
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(f"""
            SELECT q.id, q.event_id, q.timestamp_utc, q.status, q.suggested_species_id,
                   q.verified_species_id, q.verified_at, q.comment, e.device_id
            FROM unknown_queue q JOIN events e USING (event_id, timestamp_utc)
            WHERE q.status=:status AND {where}
            ORDER BY q.created_at DESC, q.id LIMIT :limit OFFSET :offset
        """), {**params, "status": status, "limit": limit, "offset": offset})).mappings().all()
    return [dict(row) for row in rows]


@router.post("/{queue_id}/verify")
async def verify(queue_id: UUID, body: Review, request: Request,
                 claims: JWTClaims = Depends(can_verify), scope: ClientScope = Depends(client_scope)):
    where, params = scope.sql("e.client_id")
    async with request.app.state.engine.begin() as conn:
        item = (await conn.execute(text(f"""
            SELECT q.event_id, q.timestamp_utc, q.status
            FROM unknown_queue q JOIN events e USING (event_id, timestamp_utc)
            WHERE q.id=:id AND {where} FOR UPDATE OF q, e
        """), {**params, "id": queue_id})).first()
        if item is None:
            raise HTTPException(404, "Unknown entry not found")
        if item.status != "pending":
            raise HTTPException(409, "Entry has already been reviewed")
        if body.species_id is not None and not (await conn.execute(
            text("SELECT 1 FROM species WHERE id=:id"), {"id": body.species_id}
        )).scalar_one_or_none():
            raise HTTPException(422, "Species not in catalogue")
        data = {"id": queue_id, "event_id": item.event_id, "ts": item.timestamp_utc,
                "status": body.decision, "species": body.species_id, "uid": claims.sub,
                "comment": body.comment, "unknown": body.decision == "rejected"}
        await conn.execute(text("""
            UPDATE unknown_queue SET status=:status, verified_species_id=:species,
                verified_by=(SELECT id FROM users WHERE id=:uid), verified_at=now(),
                comment=:comment, updated_at=now() WHERE id=:id
        """), data)
        await conn.execute(text("""
            UPDATE events SET nn3_species_id=:species, nn3_confidence=NULL, open_set_flag=:unknown, updated_at=now()
            WHERE event_id=:event_id AND timestamp_utc=:ts
        """), data)
    return {"id": queue_id, "status": body.decision, "species_id": body.species_id}

@router.get("/{queue_id}/wav", dependencies=[Depends(can_read)])
async def unknown_wav(queue_id: UUID, request: Request,
                      scope: ClientScope = Depends(client_scope)):
    where, params = scope.sql("e.client_id")
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text(f"""
            SELECT e.wav_s3_key FROM unknown_queue q JOIN events e USING (event_id, timestamp_utc)
            WHERE q.id=:id AND {where}
        """), {**params, "id": queue_id})).first()
    if row is None or row.wav_s3_key is None:
        raise HTTPException(404, "WAV not found")
    services = request.app.state.wav_services
    if services is None:
        raise HTTPException(503, "WAV storage is not configured")
    return {"wav_url": await run_in_threadpool(services.download_url, row.wav_s3_key)}
