# Прогон стенда

Дата: 2026-12-09 07:49 UTC
Итог: прошло. Пароли и токены в отчёт не входят.

Python 3.12.10, Docker 29.9.3

- Compose: прошло. уже запущен: postgres, mqtt, redis, minio healthy
- Окружение: прошло. cloud/.venv на Python 3.12
- Миграции: прошло. alembic current = 0006 (head)
- Пользователь super_admin: прошло. создан smoke-пользователь для прогона
- Auth: прошло. login, /me, refresh, logout
- REST устройств: прошло. создание датчика и GeoJSON
- MQTT: прошло. telemetry и event с пеленгом
- Треки: прошло. GET /api/v1/tracks вернул 1 feature
- WAV: WAV не гонялся: не заданы WAV_S3_BUCKET и WAV_CELERY_BROKER_URL

Команда прогона из каталога `cloud/`:

```text
python local_smoke.py
```

На Windows для API используется `--loop asyncio:SelectorEventLoop` (внутри скрипта).
