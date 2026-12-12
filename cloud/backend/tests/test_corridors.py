from datetime import UTC, datetime, timedelta
from uuid import uuid4

from .conftest import bearer, needs_db


@needs_db
def test_corridor_threshold_and_client_scope(db, api, tokens):
    client = db.client()
    a = db.device("corridor-a", client_id=client)
    b = db.device("corridor-b", client_id=client)
    species = db.scalar("SELECT id FROM species WHERE NOT red_book_flag LIMIT 1")
    now = datetime.now(UTC)

    def add_track(index):
        # Two groups of synthetic intersections, separated by more than eps.
        lon = 59.0 + (0.1 if index >= 25 else 0) + ((index % 5) * 0.0003)
        lat = 53.4 + ((index % 7) * 0.0003)
        db.exec("""
            WITH event_rows AS (
                INSERT INTO events (event_id,timestamp_utc,device_id,client_id,nn3_species_id,status)
                SELECT gen_random_uuid(), :ts, device_id, :client, :species, 'done'
                FROM (VALUES (:a),(:b)) AS sensor(device_id)
                RETURNING event_id, timestamp_utc, device_id
            ), rays AS (
                INSERT INTO bearings (event_id,timestamp_utc,device_id,azimuth_geo_deg,azimuth_confidence,bearing_quality,geom)
                SELECT event_id,timestamp_utc,device_id,CASE WHEN device_id=:a THEN 90 ELSE 0 END,0.9,'good',
                    ST_SetSRID(CASE WHEN device_id=:a THEN
                        ST_MakeLine(ST_MakePoint(:lon-0.005,:lat),ST_MakePoint(:lon+0.005,:lat))
                    ELSE ST_MakeLine(ST_MakePoint(:lon,:lat-0.005),ST_MakePoint(:lon,:lat+0.005)) END,4326)
                FROM event_rows
            ), track AS (
                INSERT INTO tracks (level,client_id,species_id,start_time,end_time)
                VALUES ('L2',:client,:species,:ts,:ts) RETURNING id
            )
            INSERT INTO track_events (track_id,event_id,timestamp_utc)
            SELECT track.id,event_rows.event_id,event_rows.timestamp_utc FROM track CROSS JOIN event_rows RETURNING track_id
        """, ts=now, client=client, species=species, a=a, b=b, lon=lon, lat=lat)

    endpoint = "/api/v1/tracks/corridors"
    params = {"species_id": str(species), "from": (now-timedelta(minutes=1)).isoformat(),
              "to": (now+timedelta(minutes=1)).isoformat()}
    headers = bearer(tokens, "b2b_client", client)
    try:
        assert api.get(endpoint, params=params).status_code == 401
        for index in range(49):
            add_track(index)
        response = api.get(endpoint, params=params, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["features"] == []
        add_track(49)
        response = api.get(endpoint, params=params, headers=headers)
        assert response.status_code == 200, response.text
        features = response.json()["features"]
        assert len(features) == 2
        assert sorted(f["properties"]["track_count"] for f in features) == [25, 25]
        assert all(f["geometry"]["type"] == "Polygon" for f in features)
        assert api.get(endpoint, params=params, headers=bearer(tokens, "b2b_client", uuid4())).json()["features"] == []
        print("L3: 49 -> 0 corridors; 50 -> 2 polygons (25 points each)")
    finally:
        db.exec("DELETE FROM tracks WHERE level='L2' AND client_id=:c", c=client)
