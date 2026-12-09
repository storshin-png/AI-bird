#!/bin/sh
# Демо-пользователь + симулятор: устройства и треки для карты.
set -eu

EMAIL="${DEMO_EMAIL:-demo@aibird.local}"
PASSWORD="${DEMO_PASSWORD:-aibird-demo-stand}"
AUTH_URL="${DEMO_AUTH_URL:-http://auth:8001}"
API_URL="${DEMO_API_URL:-http://api:8000}"
MQTT_HOST_PORT="${DEMO_MQTT:-mqtt:1883}"
SEED="${DEMO_SIM_SEED:-42}"

wait_http() {
  url="$1"
  name="$2"
  tries="${3:-90}"
  i=0
  while [ "$i" -lt "$tries" ]; do
    if curl -fsS "$url" >/dev/null 2>&1; then
      echo "$name готов"
      return 0
    fi
    i=$((i + 1))
    sleep 1
  done
  echo "таймаут $name ($url)" >&2
  return 1
}

wait_http "$AUTH_URL/docs" "auth"
wait_http "$API_URL/docs" "api"

# Ключи нужны CLI create-user только для Settings; пользователь пишется в БД.
mkdir -p /keys
if [ ! -f "${AUTH_PRIVATE_KEY_FILE:-/keys/private.pem}" ]; then
  python -m auth_service keys --out /keys
fi

set +e
out="$(AIBIRD_NEW_PASSWORD="$PASSWORD" python -m auth_service create-user \
  --email "$EMAIL" --role super_admin --full-name "Демо стенда" 2>&1)"
code=$?
set -e
if [ "$code" -eq 0 ]; then
  echo "создан пользователь $EMAIL"
elif echo "$out" | grep -q "уже есть"; then
  echo "пользователь $EMAIL уже есть"
else
  echo "$out" >&2
  exit "$code"
fi

# Дать ingest подписаться на брокер до публикации симулятора.
sleep 3

python -m simulator \
  --register \
  --mqtt "$MQTT_HOST_PORT" \
  --no-wav \
  --seed "$SEED" \
  --devices 2 \
  --tracks 3 \
  --singles 2 \
  --prefix demo

echo "ожидание треков в API..."
i=0
while [ "$i" -lt 45 ]; do
  token="$(curl -fsS -X POST "$AUTH_URL/api/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")"
  devices="$(curl -fsS "$API_URL/api/v1/devices?format=geojson" -H "Authorization: Bearer $token")"
  tracks="$(curl -fsS "$API_URL/api/v1/tracks" -H "Authorization: Bearer $token")"
  ok="$(printf '%s\n%s\n' "$devices" "$tracks" | python -c "
import sys, json
dev = json.loads(sys.stdin.readline())
trk = json.loads(sys.stdin.readline())
print(1 if dev.get('features') and trk.get('features') else 0)
")"
  if [ "$ok" = "1" ]; then
    echo "демо-сид готов: devices и tracks непустые"
    echo "логин: $EMAIL"
    exit 0
  fi
  i=$((i + 1))
  sleep 2
done

echo "сид отработал, но tracks/devices ещё пустые — проверьте ingest" >&2
exit 1
