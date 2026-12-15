"""Boundary for the ML team's NN2/NN3 inference adapter."""

import os
from importlib import import_module
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text


class Classification(BaseModel):
    species_id: UUID | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    open_set: bool

    @model_validator(mode="after")
    def check_result(self):
        if self.open_set and self.species_id is not None:
            raise ValueError("Unknown classification cannot name a species")
        if not self.open_set and (self.species_id is None or self.confidence is None):
            raise ValueError("Known classification needs species and confidence")
        return self


def classify(data: bytes) -> Classification | None:
    target = os.environ.get("AIBIRD_CLASSIFIER")
    if not target:
        return None
    module, function = target.split(":")
    return Classification.model_validate(getattr(import_module(module), function)(data))


def save_classification(conn, event_id, timestamp, result):
    if result.species_id is not None and not conn.execute(
        text("SELECT 1 FROM species WHERE id=:species"), {"species": result.species_id}
    ).scalar_one_or_none():
        raise ValueError("Classifier returned a species outside the catalogue")
    params = {"event_id": event_id, "ts": timestamp, "species": result.species_id,
              "confidence": result.confidence, "unknown": result.open_set}
    conn.execute(text("""
        UPDATE events SET nn3_species_id=:species, nn3_confidence=:confidence,
                          open_set_flag=:unknown, updated_at=now()
        WHERE event_id=:event_id AND timestamp_utc=:ts
    """), params)
    if result.open_set:
        conn.execute(text("""
            INSERT INTO unknown_queue (event_id, timestamp_utc)
            VALUES (:event_id, :ts) ON CONFLICT (event_id) DO NOTHING
        """), params)
