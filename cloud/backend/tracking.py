"""Build directional geometry from one sensor's MQTT events."""

from sqlalchemy import text

from .direction_qa import MIN_CONFIDENCE
RAY_METERS = 3000

BUILD_RAY = text("""
    UPDATE bearings AS b
    SET geom = ST_MakeLine(d.installation_geo::geometry,
        ST_Project(d.installation_geo, :meters, radians(b.azimuth_geo_deg))::geometry)
    FROM devices AS d
    WHERE b.device_id = d.device_id AND b.event_id = :event_id AND b.timestamp_utc = :ts
      AND d.installation_geo IS NOT NULL AND b.azimuth_geo_deg IS NOT NULL
      AND b.azimuth_confidence >= :confidence
      AND b.bearing_quality IS DISTINCT FROM 'poor'
      AND b.bearing_quality IS DISTINCT FROM 'ambiguous'
""")

BUILD_TRACK = text("""
    WITH points AS (
        SELECT b.timestamp_utc, b.event_id, b.azimuth_geo_deg AS azimuth,
               b.azimuth_confidence AS confidence
        FROM bearings b JOIN events e USING (event_id, timestamp_utc, device_id)
        WHERE e.device_id = :device_id AND e.track_id = :local_id
          AND e.client_id IS NOT DISTINCT FROM :client_id AND b.geom IS NOT NULL
    ), summary AS (
        SELECT min(timestamp_utc) AS start_time, max(timestamp_utc) AS end_time,
               avg(sin(radians(azimuth))) AS y, avg(cos(radians(azimuth))) AS x,
               avg(confidence) AS confidence,
               (array_agg(azimuth ORDER BY timestamp_utc, event_id))[1] AS first_azimuth,
               (array_agg(azimuth ORDER BY timestamp_utc DESC, event_id DESC))[1] AS last_azimuth
        FROM points HAVING count(*) >= 2
    ), angles AS (
        SELECT *, degrees(atan2(y, x)) AS heading, last_azimuth - first_azimuth AS delta
        FROM summary WHERE sqrt(x*x + y*y) > 1e-9
    )
    INSERT INTO tracks (device_id, client_id, local_track_id, level, start_time, end_time,
                        mean_bearing, bearing_change, track_confidence, geom)
    SELECT :device_id, :client_id, :local_id, 'L1', start_time, end_time,
           CASE WHEN heading < -1e-10 THEN heading + 360 WHEN heading < 0 THEN 0 ELSE heading END,
           CASE WHEN delta > 180 THEN delta - 360 WHEN delta < -180 THEN delta + 360 ELSE delta END,
           confidence, ST_MakeLine(d.installation_geo::geometry,
                ST_Project(d.installation_geo, :meters, radians(heading))::geometry)
    FROM angles CROSS JOIN devices d WHERE d.device_id = :device_id
    ON CONFLICT (device_id, local_track_id) WHERE local_track_id IS NOT NULL
    DO UPDATE SET start_time = excluded.start_time, end_time = excluded.end_time,
        mean_bearing = excluded.mean_bearing, bearing_change = excluded.bearing_change,
        track_confidence = excluded.track_confidence, geom = excluded.geom, updated_at = now()
    WHERE tracks.level = 'L1' AND tracks.client_id IS NOT DISTINCT FROM excluded.client_id
    RETURNING id
""")

LINK_EVENTS = text("""
    INSERT INTO track_events (track_id, event_id, timestamp_utc)
    SELECT :track_uuid, e.event_id, e.timestamp_utc
    FROM events e JOIN bearings b USING (event_id, timestamp_utc, device_id)
    WHERE e.device_id = :device_id AND e.track_id = :local_id
      AND e.client_id IS NOT DISTINCT FROM :client_id AND b.geom IS NOT NULL
    ON CONFLICT DO NOTHING
""")


async def update_tracking(conn, params, client_id, local_id):
    await conn.execute(BUILD_RAY, {**params, "meters": RAY_METERS, "confidence": MIN_CONFIDENCE})
    if not local_id:
        return
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:group_key, 1))"),
        {"group_key": f"{params['device_id']}:{local_id}"},
    )
    group = {"device_id": params["device_id"], "client_id": client_id, "local_id": local_id}
    track_id = (await conn.execute(BUILD_TRACK, {**group, "meters": RAY_METERS})).scalar_one_or_none()
    if track_id is not None:
        await conn.execute(LINK_EVENTS, {**group, "track_uuid": track_id})
