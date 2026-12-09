"""GeoJSON for single-sensor bearing rays and local tracks."""

import json

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from auth_service import ClientScope, Permission, require_permission, require_scope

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
