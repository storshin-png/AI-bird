"""Fuse mutually unambiguous, classified bearing pairs into L2 estimates."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .config import Settings

FUSION_WINDOW_SECONDS = 30

CANDIDATES = text("""
    WITH eligible AS (
        SELECT b.event_id, b.timestamp_utc, b.device_id, b.geom,
               b.azimuth_confidence, e.client_id, e.nn3_species_id
        FROM bearings b JOIN events e USING (event_id, timestamp_utc, device_id)
        JOIN species s ON s.id = e.nn3_species_id
        WHERE b.geom IS NOT NULL AND b.azimuth_confidence >= 0.5
          AND b.bearing_quality IS DISTINCT FROM 'poor'
          AND b.bearing_quality IS DISTINCT FROM 'ambiguous'
          AND e.status = 'done' AND e.open_set_flag IS DISTINCT FROM true
          AND NOT s.red_book_flag
          AND b.timestamp_utc >= :start AND b.timestamp_utc <= :end
    ), pairs AS (
        SELECT a.event_id AS a_id, a.timestamp_utc AS a_ts,
               b.event_id AS b_id, b.timestamp_utc AS b_ts,
               a.client_id, a.nn3_species_id,
               LEAST(a.azimuth_confidence, b.azimuth_confidence) AS confidence,
               ST_Intersection(a.geom, b.geom) AS intersection
        FROM eligible a JOIN eligible b ON a.event_id < b.event_id
          AND a.device_id <> b.device_id
          AND a.client_id IS NOT DISTINCT FROM b.client_id
          AND a.nn3_species_id = b.nn3_species_id
          AND abs(extract(epoch FROM a.timestamp_utc - b.timestamp_utc)) <= :window
          AND ST_Intersects(a.geom, b.geom)
    ), unique_points AS (
        SELECT * FROM pairs WHERE ST_GeometryType(intersection) = 'ST_Point'
          AND NOT ST_IsEmpty(intersection)
    ), counts AS (
        SELECT event_id, count(*) AS n FROM (
            SELECT a_id AS event_id FROM unique_points UNION ALL
            SELECT b_id FROM unique_points
        ) members GROUP BY event_id
    )
    SELECT p.* FROM unique_points p
    JOIN counts ca ON ca.event_id = p.a_id AND ca.n = 1
    JOIN counts cb ON cb.event_id = p.b_id AND cb.n = 1
    WHERE NOT EXISTS (
        SELECT 1 FROM track_events te JOIN tracks t ON t.id = te.track_id
        WHERE t.level = 'L2' AND te.event_id IN (p.a_id, p.b_id)
    )
""")


async def fuse_window(conn, start: datetime, end: datetime) -> int:
    """Persist L2 pair membership. Derive its point from the linked rays."""
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Expected an ordered timezone-aware interval")
    await conn.execute(text("SELECT pg_advisory_xact_lock(20261213, 2)"))
    pairs = (await conn.execute(CANDIDATES, {
        "start": start, "end": end, "window": FUSION_WINDOW_SECONDS,
    })).mappings().all()
    for pair in pairs:
        track_id = (await conn.execute(text("""
            INSERT INTO tracks (client_id, level, start_time, end_time, species_id, track_confidence)
            VALUES (:client, 'L2', LEAST(:a_ts, :b_ts), GREATEST(:a_ts, :b_ts), :species, :confidence)
            RETURNING id
        """), {"client": pair["client_id"], "a_ts": pair["a_ts"], "b_ts": pair["b_ts"],
               "species": pair["nn3_species_id"], "confidence": pair["confidence"]})).scalar_one()
        await conn.execute(text("""
            INSERT INTO track_events (track_id, event_id, timestamp_utc)
            VALUES (:track, :a_id, :a_ts), (:track, :b_id, :b_ts)
        """), {"track": track_id, "a_id": pair["a_id"], "a_ts": pair["a_ts"],
               "b_id": pair["b_id"], "b_ts": pair["b_ts"]})
    return len(pairs)


async def main():
    engine = create_async_engine(Settings.from_env().database_url)
    try:
        end = datetime.now(UTC)
        async with engine.begin() as conn:
            count = await fuse_window(conn, end - timedelta(minutes=15), end)
        print(f"L2 pairs created: {count}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
