"""Deliver red-book alerts from already classified events."""

import hashlib
import hmac
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from redis import Redis
from sqlalchemy import create_engine, text

from .config import Settings

QUERY = text("""
    SELECT e.event_id, e.timestamp_utc, s.id AS species_id, s.scientific_name
    FROM events e JOIN species s ON s.id=e.nn3_species_id
    WHERE s.red_book_flag AND e.status='done' AND e.open_set_flag IS DISTINCT FROM true
      AND e.updated_at >= :since
    ORDER BY e.updated_at, e.event_id
""")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send_alert(url, secret, event):
    target = urlsplit(url)
    if target.scheme != "https" and not (target.scheme == "http" and target.hostname in {"127.0.0.1", "::1", "localhost"}):
        raise ValueError("Webhook requires HTTPS or a loopback test URL")
    identity = f"red-book:{event['event_id']}:{event['species_id']}"
    payload = json.dumps({
        "type": "red_book_detection", "event_id": str(event["event_id"]),
        "species_id": str(event["species_id"]), "scientific_name": event["scientific_name"],
        "timestamp_utc": event["timestamp_utc"].isoformat(),
    }, sort_keys=True).encode()
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    request = Request(url, data=payload, method="POST", headers={
        "Content-Type": "application/json", "Idempotency-Key": identity,
        "X-AIBird-Signature": f"sha256={signature}",
    })
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("Webhook did not return success")


def deliver_once(store, url, secret, event):
    # Destination-specific ID permits forwarding to a newly configured receiver.
    destination = hashlib.sha256(url.encode()).hexdigest()
    key = f"aibird:red-book:{destination}:{event['event_id']}:{event['species_id']}"
    lock = store.lock(key + ":lock", timeout=30, blocking=False)
    if not lock.acquire():
        return False
    try:
        if store.exists(key):
            return False
        send_alert(url, secret, event)
        store.set(key, "delivered")
        return True
    finally:
        lock.release()


def main():
    url = os.environ.get("RED_BOOK_WEBHOOK_URL")
    if not url:
        print("Webhook disabled; no alerts sent")
        return 0
    secret = os.environ["RED_BOOK_WEBHOOK_SECRET"]
    if not secret:
        raise ValueError("Webhook signing secret required")
    store = Redis.from_url(os.environ["WAV_CELERY_BROKER_URL"])
    engine = create_engine(Settings.from_env().database_url)
    sent = failed = 0
    try:
        with engine.connect() as conn:
            for event in conn.execute(QUERY, {"since": datetime.now(UTC) - timedelta(days=1)}).mappings():
                try:
                    sent += deliver_once(store, url, secret, event)
                except (OSError, RuntimeError, ValueError) as exc:
                    failed += 1
                    print(f"Alert delivery failed for {event['event_id']}: {type(exc).__name__}", file=sys.stderr)
    finally:
        engine.dispose()
        store.close()
    print(f"Webhook delivered: {sent}; failed: {failed}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
