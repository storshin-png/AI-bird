"""Aggregate classified L2 points into candidate corridor footprints."""

import json

from sqlalchemy import text

MIN_TRACKS = 50
CLUSTER_EPS_M = 2000
CLUSTER_MIN_POINTS = 5
BUFFER_M = 100


async def build_migration_corridor(conn, species_id, start, end, scope):
    """Return a separate set of corridor features for each visible client."""
    where, params = scope.sql("t.client_id")
    query = text(f"""
        WITH points AS (
            SELECT DISTINCT t.id, t.client_id, ST_Transform(ST_Intersection(a.geom, b.geom), 3857) AS geom
            FROM tracks t
            JOIN species s ON s.id = t.species_id AND NOT s.red_book_flag
            JOIN track_events ta ON ta.track_id = t.id
            JOIN track_events tb ON tb.track_id = t.id AND ta.event_id < tb.event_id
            JOIN bearings a ON a.event_id = ta.event_id AND a.timestamp_utc = ta.timestamp_utc
            JOIN bearings b ON b.event_id = tb.event_id AND b.timestamp_utc = tb.timestamp_utc
            JOIN events ea ON ea.event_id = ta.event_id AND ea.timestamp_utc = ta.timestamp_utc
            JOIN events eb ON eb.event_id = tb.event_id AND eb.timestamp_utc = tb.timestamp_utc
            WHERE t.level = 'L2' AND t.species_id = :species_id AND {where}
              AND t.start_time >= :start AND t.end_time <= :end
              AND ea.nn3_species_id = t.species_id AND eb.nn3_species_id = t.species_id
              AND ea.client_id IS NOT DISTINCT FROM t.client_id
              AND eb.client_id IS NOT DISTINCT FROM t.client_id
              AND ea.open_set_flag IS DISTINCT FROM true AND eb.open_set_flag IS DISTINCT FROM true
              AND a.geom IS NOT NULL AND b.geom IS NOT NULL
              AND ST_GeometryType(ST_Intersection(a.geom,b.geom)) = 'ST_Point'
              AND NOT ST_IsEmpty(ST_Intersection(a.geom,b.geom))
              AND abs(ST_Y(ST_Intersection(a.geom,b.geom))) < 85
        ), eligible AS (
            SELECT *, count(*) OVER (PARTITION BY client_id) AS total FROM points
        ), clusters AS (
            SELECT *, ST_ClusterDBSCAN(geom, eps => :eps, minpoints => :minpoints)
                OVER (PARTITION BY client_id ORDER BY id) AS cluster_id
            FROM eligible WHERE total >= :minimum
        )
        SELECT cluster_id, count(*) AS track_count,
            ST_AsGeoJSON(ST_Transform(ST_Buffer(ST_ConvexHull(ST_Collect(geom)), :buffer), 4326)) AS geometry
        FROM clusters WHERE cluster_id IS NOT NULL
        GROUP BY client_id, cluster_id ORDER BY client_id, cluster_id
    """)
    rows = (await conn.execute(query, {
        **params, "species_id": species_id, "start": start, "end": end,
        "minimum": MIN_TRACKS, "eps": CLUSTER_EPS_M, "minpoints": CLUSTER_MIN_POINTS, "buffer": BUFFER_M,
    })).mappings()
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": json.loads(row["geometry"]),
             "properties": {"level": "L3", "species_id": str(species_id),
                            "cluster_id": row["cluster_id"], "track_count": row["track_count"]}}
            for row in rows
        ],
    }
