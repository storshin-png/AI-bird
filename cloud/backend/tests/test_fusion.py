from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend.fusion import fuse_window

from .conftest import bearer, needs_db, run
from .test_ingest import send
from backend.ingest import IngestService, Status


@needs_db
def test_l2_intersection_and_scope(engine, db, api, tokens):
    client = db.client()
    species = db.scalar("SELECT id FROM species WHERE NOT red_book_flag LIMIT 1")
    assert species is not None
    now = datetime.now(UTC) - timedelta(minutes=2)
    origin = db.device("west", client_id=client, lat=53.4, lon=59.0)
    other = db.device("east", client_id=client, lat=53.4, lon=59.0151)
    service = IngestService(engine)
    ids = []
    for device in (origin, other):
        bearing = db.scalar("""
            SELECT degrees(ST_Azimuth(installation_geo, ST_SetSRID(ST_MakePoint(59.00755, 53.41),4326)::geography))
            FROM devices WHERE device_id=:d
        """, d=device)
        eid = str(uuid4())
        ids.append(eid)
        assert send(service, f"birdnet/{device}/event", event_id=eid, timestamp_utc=now.isoformat(),
                    azimuth_geo_deg=bearing, azimuth_confidence=0.9).status is Status.STORED
        db.exec("UPDATE events SET status='done', nn3_species_id=:s WHERE event_id=:e", s=species, e=eid)

    async def fuse():
        async with engine.begin() as conn:
            return await fuse_window(conn, now - timedelta(seconds=2), now + timedelta(seconds=2))

    try:
        assert run(fuse()) == 1
        assert run(fuse()) == 0
        own = api.get("/api/v1/tracks", headers=bearer(tokens, "b2b_client", client)).json()
        l2 = [feature for feature in own["features"] if feature["properties"]["level"] == "L2"]
        assert len(l2) == 1
        assert l2[0]["geometry"]["type"] == "Point"
        lon, lat = l2[0]["geometry"]["coordinates"]
        error = db.scalar("""
            SELECT ST_Distance(ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography,
                               ST_SetSRID(ST_MakePoint(59.00755,53.41),4326)::geography)
        """, lon=lon, lat=lat)
        assert error < 200
        other_client = api.get("/api/v1/tracks", headers=bearer(tokens, "b2b_client", uuid4())).json()
        assert not other_client["features"]
        print(f"L2 error: {error:.2f} m")
        db.exec("DELETE FROM tracks WHERE level='L2' AND client_id=:c", c=client)
        db.exec("UPDATE events SET nn3_species_id=NULL WHERE event_id=:e", e=ids[1])
        assert run(fuse()) == 0
        db.exec("UPDATE events SET nn3_species_id=:s, open_set_flag=true WHERE event_id=:e", s=species, e=ids[1])
        assert run(fuse()) == 0
        db.exec("UPDATE events SET open_set_flag=false, client_id=NULL WHERE event_id=:e", e=ids[1])
        assert run(fuse()) == 0
    finally:
        db.exec("DELETE FROM tracks WHERE level='L2' AND client_id=:c", c=client)
