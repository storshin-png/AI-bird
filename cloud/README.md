# Облако

Локальный стенд подготовки, схема БД MVP, модуль авторизации и приём телеметрии по MQTT с REST устройств. Приём WAV сохраняет файл в S3 и публикует задачу в Celery. Пайплайн моделей и трекинг ещё впереди.

## Состав

| Сервис | Образ | Порт на этой машине |
|---|---|---|
| PostgreSQL 16.15, PostGIS 3.4, TimescaleDB 2.17.2 | сборка `postgres/` | 127.0.0.1:5432 |
| Брокер MQTT | `eclipse-mosquitto:2.0` | 127.0.0.1:1883 |
| Хранилище, совместимое с S3 | `pgsty/silo:RELEASE.2026-09-16T00-00-00Z` | API 127.0.0.1:9000, консоль 127.0.0.1:9001 |
| Redis | `redis:7.4-alpine` | 127.0.0.1:6379 |

Образ `minio/minio` с открытых реестров больше не скачивается. Silo принимает те же `MINIO_ROOT_USER` и `MINIO_ROOT_PASSWORD` и ту же команду `server /data`.

Пароли лежат в `.env.example` и годятся только для этого стенда. Порты слушаются на `127.0.0.1`. Брокер MQTT на стенде без пароля: слушатель доступен только с этой машины.

Повторный `docker compose up -d` поднимает те же сервисы. Именованные тома создаёт Compose, править их вручную не нужно.

## Запуск

Из каталога `cloud/`:

```text
docker compose up -d
```

Полный прогон на машине с Docker и Python 3.12: из каталога `cloud/` команда `python local_smoke.py`. Отчёт пишется в `SMOKE.md`. Пароль пользователя прогона в файл не попадает. Приём WAV выполняется, только если в окружении заданы `WAV_S3_BUCKET` и `WAV_CELERY_BROKER_URL`.

## Остановка

Из каталога `cloud/`:

```text
docker compose down
```

Данные в томах остаются. `docker compose down -v` удаляет тома стенда.

## Проверка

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

Миграции Alembic лежат в `db/`. ER-диаграмма — `db/ER.md`.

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

### Подготовка, один раз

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

Подробности — `simulator/README.md`.

## Тесты

Из каталога `cloud/`:

```text
pytest simulator backend auth_service --cov=simulator --cov=backend --cov=auth_service
```

`.coveragerc` включает учёт greenlet: без него coverage не видит код внутри асинхронных запросов SQLAlchemy.
