#!/bin/sh
# Единая точка входа образа демо-стенда.
set -eu

KEYS_DIR="${AUTH_KEYS_DIR:-/keys}"
export AUTH_PRIVATE_KEY_FILE="${AUTH_PRIVATE_KEY_FILE:-$KEYS_DIR/private.pem}"
export AUTH_PUBLIC_KEY_FILE="${AUTH_PUBLIC_KEY_FILE:-$KEYS_DIR/public.pem}"

ensure_keys() {
  mkdir -p "$KEYS_DIR"
  if [ ! -f "$AUTH_PRIVATE_KEY_FILE" ] || [ ! -f "$AUTH_PUBLIC_KEY_FILE" ]; then
    python -m auth_service keys --out "$KEYS_DIR"
  fi
}

wait_tcp() {
  host="$1"
  port="$2"
  name="$3"
  tries="${4:-60}"
  i=0
  while [ "$i" -lt "$tries" ]; do
    if python -c "import socket; s=socket.socket(); s.settimeout(1); s.connect(('$host', $port)); s.close()" 2>/dev/null; then
      echo "$name готов ($host:$port)"
      return 0
    fi
    i=$((i + 1))
    sleep 1
  done
  echo "таймаут ожидания $name ($host:$port)" >&2
  return 1
}

wait_http() {
  url="$1"
  name="$2"
  tries="${3:-60}"
  i=0
  while [ "$i" -lt "$tries" ]; do
    if curl -fsS "$url" >/dev/null 2>&1; then
      echo "$name готов ($url)"
      return 0
    fi
    i=$((i + 1))
    sleep 1
  done
  echo "таймаут ожидания $name ($url)" >&2
  return 1
}

cmd="${1:-api}"
shift || true

case "$cmd" in
  migrate)
    wait_tcp "${AIBIRD_DB_HOST:-postgres}" "${AIBIRD_DB_PORT:-5432}" "postgres" 90
    cd /app/cloud/db
    exec python -m alembic upgrade head
    ;;
  auth)
    ensure_keys
    wait_tcp "${AIBIRD_DB_HOST:-postgres}" "${AIBIRD_DB_PORT:-5432}" "postgres" 90
    exec uvicorn --factory auth_service.app:create_app --host 0.0.0.0 --port 8001
    ;;
  api)
    ensure_keys
    wait_tcp "${AIBIRD_DB_HOST:-postgres}" "${AIBIRD_DB_PORT:-5432}" "postgres" 90
    exec uvicorn --factory backend.app:create_app --host 0.0.0.0 --port 8000
    ;;
  ingest)
    wait_tcp "${MQTT_HOST:-mqtt}" "${MQTT_PORT:-1883}" "mqtt" 90
    wait_tcp "${AIBIRD_DB_HOST:-postgres}" "${AIBIRD_DB_PORT:-5432}" "postgres" 90
    exec python -m backend mqtt
    ;;
  wav-worker)
    wait_tcp redis 6379 "redis" 90
    exec celery -A backend.wav_worker.app worker -Q wav -l info --concurrency=1
    ;;
  init-bucket)
    exec python /app/cloud/demo/init_bucket.py
    ;;
  seed)
    exec /app/cloud/demo/seed.sh "$@"
    ;;
  *)
    echo "неизвестная команда: $cmd" >&2
    echo "доступны: migrate, auth, api, ingest, wav-worker, init-bucket, seed" >&2
    exit 1
    ;;
esac
