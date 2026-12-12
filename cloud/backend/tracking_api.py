"""GeoJSON for single-sensor bearing rays and local tracks."""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text
from pydantic import AwareDatetime

from auth_service import ClientScope, Permission, require_permission, require_scope

from .corridors import build_migration_corridor

router = APIRouter(prefix="/api/v1/tracks", tags=["tracks"])
can_read = require_permission(Permission.TRACKS_READ)
client_scope = require_scope("client")


@router.get("", dependencies=[Depends(can_read)])
async def tracks_geojson(
    request: Request,
    device_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    scope: ClientScope = Depends(client_scope),
):
    where, params = scope.sql("client_id")
    filters = where + (" AND device_id = :device_id" if device_id else "")
    query = text(f"""
        WITH features AS (
            SELECT b.event_id AS id, b.device_id, e.client_id, b.timestamp_utc AS ts,
                   'L0' AS level, b.azimuth_geo_deg AS bearing, NULL::float AS bearing_change, b.geom
            FROM bearings b JOIN events e USING (event_id, timestamp_utc, device_id)
            WHERE b.geom IS NOT NULL
            UNION ALL
            SELECT t.id, t.device_id, t.client_id, t.start_time, t.level, t.mean_bearing, t.bearing_change,
                   (SELECT ST_ConvexHull(ST_Collect(b.geom))
                    FROM track_events te JOIN bearings b USING (event_id, timestamp_utc)
                    WHERE te.track_id = t.id AND b.device_id = t.device_id)
            FROM tracks t WHERE t.level = 'L1'
            UNION ALL
            SELECT t.id, t.device_id, t.client_id, t.start_time, t.level,
                   t.mean_bearing, t.bearing_change, ST_Intersection(a.geom, b.geom)
            FROM tracks t
            JOIN species s ON s.id = t.species_id AND NOT s.red_book_flag
            JOIN track_events ta ON ta.track_id = t.id
            JOIN track_events tb ON tb.track_id = t.id AND ta.event_id < tb.event_id
            JOIN bearings a ON a.event_id = ta.event_id AND a.timestamp_utc = ta.timestamp_utc
            JOIN bearings b ON b.event_id = tb.event_id AND b.timestamp_utc = tb.timestamp_utc
            WHERE t.level = 'L2' AND a.geom IS NOT NULL AND b.geom IS NOT NULL
              AND ST_GeometryType(ST_Intersection(a.geom, b.geom)) = 'ST_Point'
              AND NOT ST_IsEmpty(ST_Intersection(a.geom, b.geom))
        )
        SELECT id, device_id, ts, level, bearing, bearing_change, ST_AsGeoJSON(geom) AS geometry
        FROM features WHERE geom IS NOT NULL AND {filters}
        ORDER BY ts DESC, level, id LIMIT :limit
    """)
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(query, {**params, "limit": limit, "device_id": device_id})).mappings()
        features = [
            {"type": "Feature", "id": str(row["id"]), "geometry": json.loads(row["geometry"]),
             "properties": {key: row[key] for key in ("device_id", "ts", "level", "bearing", "bearing_change")}}
            for row in rows
        ]
    return {"type": "FeatureCollection", "features": features}

@router.get("/corridors", dependencies=[Depends(can_read)])
async def corridors_geojson(request: Request, species_id: UUID,
                            start: AwareDatetime = Query(alias="from"),
                            end: AwareDatetime = Query(alias="to"),
                            scope: ClientScope = Depends(client_scope)):
    if start >= end:
        raise HTTPException(422, "Expected from < to")
    async with request.app.state.engine.connect() as conn:
        return await build_migration_corridor(conn, species_id, start, end, scope)
