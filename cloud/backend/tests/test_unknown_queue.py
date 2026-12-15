from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from backend.classification import Classification, save_classification
from .conftest import DB_URL, bearer, needs_db


@needs_db
def test_unknown_review(db, api, tokens):
    device = db.device("unknown")
    event = str(uuid4())
    now = datetime.now(UTC)
    db.exec("INSERT INTO events (event_id,timestamp_utc,device_id) VALUES (:e,:ts,:d)",
            e=event, ts=now, d=device)
    engine = create_engine(DB_URL, poolclass=NullPool)
    try:
        with engine.begin() as conn:
            result = Classification(open_set=True, confidence=0.3)
            save_classification(conn, event, now, result)
            save_classification(conn, event, now, result)
        assert db.scalar("SELECT count(*) FROM unknown_queue WHERE event_id=:e", e=event) == 1
        assert db.scalar("SELECT open_set_flag FROM events WHERE event_id=:e", e=event) is True
        path = "/api/v1/unknown-queue"
        assert api.get(path).status_code == 401
        assert api.get(path, headers=bearer(tokens, "field_engineer")).status_code == 403
        headers = bearer(tokens, "lead_ornithologist")
        entries = api.get(path, headers=headers).json()
        item = next(row for row in entries if row["event_id"] == event)
        endpoint = f"{path}/{item['id']}/verify"
        species = db.scalar("SELECT id FROM species LIMIT 1")
        assert api.post(endpoint, json={"decision":"verified"}, headers=headers).status_code == 422
        body = {"decision":"verified", "species_id":str(species)}
        assert api.post(endpoint, json=body, headers=headers).status_code == 200
        assert api.post(endpoint, json=body, headers=headers).status_code == 409
        assert db.scalar("SELECT nn3_species_id FROM events WHERE event_id=:e", e=event) == species
        assert db.scalar("SELECT open_set_flag FROM events WHERE event_id=:e", e=event) is False
        assert db.scalar("SELECT status FROM unknown_queue WHERE event_id=:e", e=event) == "verified"
    finally:
        engine.dispose()
        db.exec("DELETE FROM unknown_queue WHERE event_id=:e", e=event)

def test_classifier_adapter(monkeypatch):
    import sys
    from types import ModuleType
    from backend.classification import classify

    monkeypatch.delenv("AIBIRD_CLASSIFIER", raising=False)
    assert classify(b"wav") is None
    module = ModuleType("test_ml_adapter")
    species_id = uuid4()
    module.run = lambda data: {"species_id": species_id, "confidence": 0.91, "open_set": False}
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setenv("AIBIRD_CLASSIFIER", "test_ml_adapter:run")
    assert classify(b"wav").species_id == species_id
    module.run = lambda data: {"species_id": None, "confidence": 0.2, "open_set": True}
    assert classify(b"wav").open_set is True
