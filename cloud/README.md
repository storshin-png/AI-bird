# Облако

Локальный стенд подготовки: схема БД MVP, auth, MQTT/REST, WAV/Celery, треки L0/L1 и Docker-демо для карты.

## Демо для команды (одна команда)

Пошаговая инструкция для участника (клон → Backend → карта → вход): [`../doc_v2/instructions/STAND_LOCAL.md`](../doc_v2/instructions/STAND_LOCAL.md).

Нужны Docker Desktop (или Docker Engine + Compose v2) и клон репозитория. Из каталога `cloud/`:

```text
docker compose --profile demo up -d --build
```

Что поднимается: PostgreSQL+PostGIS+Timescale, MQTT, Redis, S3 (Silo), миграции Alembic, auth `:8001`, API `:8000`, MQTT-ingest, Celery WAV-worker, бакет WAV и демо-сид (пользователь + датчики + события/треки).

| Что | Адрес |
|---|---|
| Auth OpenAPI | http://127.0.0.1:8001/docs |
| API OpenAPI | http://127.0.0.1:8000/docs |
| Логин демо | `demo@aibird.local` / `aibird-demo-stand` (см. `.env.example`) |
| URL для фронта | `VITE_AUTH_URL=http://127.0.0.1:8001`, `VITE_API_URL=http://127.0.0.1:8000` |
| CORS | origins из `.env.example` (`4173` / `8080` / `5173`) |

Проверка после старта (когда `demo-seed` завершился с кодом 0):

```text
docker compose --profile demo ps
curl -s -X POST http://127.0.0.1:8001/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"demo@aibird.local\",\"password\":\"aibird-demo-stand\"}"
```

С токеном из ответа:

```text
curl -s http://127.0.0.1:8000/api/v1/devices?format=geojson -H "Authorization: Bearer <access_token>"
curl -s http://127.0.0.1:8000/api/v1/tracks -H "Authorization: Bearer <access_token>"
```

Оба GeoJSON должны содержать `features`. Карта (пакет GIS-002) смотрит на те же `VITE_*` URL.

Остановка:

```text
docker compose --profile demo down
```

Тома сохраняются. Полный сброс данных стенда: `docker compose --profile demo down -v`.

Логи сида: `docker compose logs demo-seed`.

### Публикация образа (делает CEO)

Сборка локально уже в команде выше (`image: aibird-stand-app:demo`). Пример выгрузки в GHCR после тега:

```text
docker tag aibird-stand-app:demo ghcr.io/<org>/aibird-stand-app:demo
docker push ghcr.io/<org>/aibird-stand-app:demo
```

Секреты боевых сред в образ и в git не класть — только значения из `.env.example`.

## Состав инфраструктуры

| Сервис | Образ | Порт на этой машине |
|---|---|---|
| PostgreSQL 16.15, PostGIS 3.4, TimescaleDB 2.17.2 | сборка `postgres/` | 127.0.0.1:5432 |
| Брокер MQTT | `eclipse-mosquitto:2.0` | 127.0.0.1:1883 |
| Хранилище, совместимое с S3 | `pgsty/silo:RELEASE.2026-09-16T00-00-00Z` | API 127.0.0.1:9000, консоль 127.0.0.1:9001 |
| Redis | `redis:7.4-alpine` | 127.0.0.1:6379 |
| Auth (профиль `demo`) | сборка `Dockerfile` | 127.0.0.1:8001 |
| API устройств/WAV/tracks (профиль `demo`) | тот же образ | 127.0.0.1:8000 |

Образ `minio/minio` с открытых реестров больше не скачивается. Silo принимает те же `MINIO_ROOT_USER` и `MINIO_ROOT_PASSWORD` и ту же команду `server /data`.

Пароли лежат в `.env.example` и годятся только для этого стенда. Порты слушаются на `127.0.0.1`. Брокер MQTT на стенде без пароля: слушатель доступен только с этой машины.

RSA-ключи JWT в демо создаются при старте контейнера `auth` в томе `auth_keys` (в git не попадают).

## Только инфраструктура (без приложений)

Из каталога `cloud/`:

```text
docker compose up -d
```

Полный прогон на машине с Docker и Python 3.12: из каталога `cloud/` команда `python local_smoke.py`. Отчёт пишется в `SMOKE.md`. Пароль пользователя прогона в файл не попадает. Приём WAV выполняется, только если в окружении заданы `WAV_S3_BUCKET` и `WAV_CELERY_BROKER_URL`.

## Остановка инфраструктуры

```text
docker compose down
```

Данные в томах остаются. `docker compose down -v` удаляет тома стенда.

## Проверка инфраструктуры

```text
docker compose ps
docker compose exec postgres psql -U aibird -d aibird -c "SHOW server_version;"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT PostGIS_Lib_Version();"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb';"
docker compose exec redis redis-cli -a aibird-stand-redis ping
docker compose exec mqtt mosquitto_pub -h 127.0.0.1 -t stand/ping -m ok
```

Консоль хранилища: http://127.0.0.1:9001

## Схема БД

Миграции Alembic лежат в `db/`. ER-диаграмма — `db/ER.md`. В профиле `demo` миграции до `head` применяет сервис `migrate` при старте.

| Миграция | Что делает |
|---|---|
| `0001` | PostGIS; `roles`, `clients`, `users`, `species`, `devices` |
| `0002` | Гипертаблицы `events`, `bearings`, `telemetry` с чанками по 1 неделе; ретеншен телеметрии 24 месяца |
| `0003` | `tracks`, `track_events`, `unknown_queue`, `maintenance_logs` |
| `0004` | Seed четырёх ролей: `super_admin`, `lead_ornithologist`, `field_engineer`, `b2b_client` |
| `0005` | Seed 50 видов пилота из `data/species/species.csv` |
| `0006` | `refresh_tokens` для модуля авторизации |

Виды в `0005` — снимок предварительного списка орнитолога (`data/species/species.csv`, PR #13). Строки вписаны в миграцию: если список изменится, изменения идут новой миграцией.

WAV в объектном хранилище живут 12 месяцев. Это правило бакета, оно задаётся вместе с приёмом WAV, а не в этих миграциях.

### Подготовка, один раз (без демо-профиля)

Нужен Python 3.12. Из каталога `cloud/db/`:

Windows, PowerShell:

```text
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux и macOS:

```text
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

Каталог `.venv/` в git не попадает.

### Применить и откатить

Стенд должен быть запущен (`docker compose up -d` из `cloud/`). Из каталога `cloud/db/` с активным окружением:

```text
alembic upgrade head
alembic downgrade base
```

Без переменных окружения Alembic подключается к стенду на `127.0.0.1:5432` с логином и паролем из `cloud/.env.example`. Другая БД задаётся переменной `AIBIRD_DATABASE_URL`, например `postgresql+psycopg://user:pass@host:5432/db`.

Текущая версия схемы:

```text
alembic current
```

### Проверка схемы

```text
docker compose exec postgres psql -U aibird -d aibird -c "SELECT hypertable_name FROM timescaledb_information.hypertables;"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT tablename, indexname FROM pg_indexes WHERE schemaname = 'public' AND indexname LIKE '%_gist';"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT hypertable_name, config FROM timescaledb_information.jobs WHERE proc_name = 'policy_retention';"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT name FROM roles ORDER BY name;"
docker compose exec postgres psql -U aibird -d aibird -c "SELECT count(*), count(*) FILTER (WHERE red_book_flag) AS red_book FROM species;"
```

Ожидается: три гипертаблицы, три GIST-индекса (`devices`, `bearings`, `tracks`), одна политика ретеншена для `telemetry`, четыре роли, 50 видов.

## Авторизация

Модуль `auth_service/`: вход по email и паролю, JWT RS256, роли. Запуск, переменные окружения и примеры запросов — `auth_service/README.md`.

## Приём телеметрии и устройства

Модуль `backend/`: подписка на `birdnet/{device_id}/telemetry`, `/event`, `/heartbeat`, запись в БД с дедупликацией и REST датчиков, журнала обслуживания и телеметрии. Формат пакетов — `backend/docs/MQTT_PAYLOADS.md`, запуск — `backend/README.md`.

## Генератор событий

Модуль `simulator/`: синтетические датчики, события с направлением, локальные треки, пакеты MQTT и 4-канальные WAV по `config/window_config.yaml`. Нужен для стенда и сквозного сценария, пока нет плат:

```text
python -m simulator --register --mqtt 127.0.0.1:1883
```

В профиле `demo` симулятор запускает сервис `demo-seed` (`--no-wav`, фиксированный seed). Подробности — `simulator/README.md`.

## Тесты

Из каталога `cloud/`:

```text
pytest simulator backend auth_service --cov=simulator --cov=backend --cov=auth_service
```

`.coveragerc` включает учёт greenlet: без него coverage не видит код внутри асинхронных запросов SQLAlchemy.
