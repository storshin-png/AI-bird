# backend

Приём телеметрии с датчиков по MQTT и REST устройств. Спецификация — `doc_v2/AI_AGENTS_SPEC.md` §4.3, пакет «приём телеметрии MQTT и устройств» из `doc_v2/agents/04_BACKEND.md`.

Здесь нет пайплайна NN2/NN3, и логики треков — это следующие пакеты.

## Что внутри

| Файл | Что делает |
|---|---|
| `mqtt.py` | Подписка на `birdnet/+/telemetry`, `/event`, `/heartbeat`, переподключение к брокеру |
| `payloads.py` | Разбор темы и проверка пакета |
| `ingest.py` | Запись в `telemetry`, `events`, `bearings`, дедупликация |
| `api.py` | REST устройств, журнала обслуживания и телеметрии |
| `logs.py` | JSON-логи structlog с `trace_id`, `device_id`, `event_id` |
| `docs/MQTT_PAYLOADS.md` | Формат пакетов и причины отказа — черновик для CTO |

## Подготовка, один раз

Стенд запущен, миграции применены, ключи созданы (`cloud/README.md`, `auth_service/README.md`). Из каталога `cloud/` с активным окружением:

```text
pip install -r backend/requirements-dev.txt
```

## Запуск

Из каталога `cloud/`, каждая команда в своём окне терминала:

```text
uvicorn --factory auth_service.app:create_app --port 8001 --loop asyncio:SelectorEventLoop
uvicorn --factory backend.app:create_app --port 8000 --loop asyncio:SelectorEventLoop
python -m backend mqtt
```

Первая — вход и токены, вторая — REST устройств, третья — приём MQTT. `--loop asyncio:SelectorEventLoop` нужен на Windows: без него драйвер PostgreSQL в async-режиме не работает.

Документация OpenAPI: http://127.0.0.1:8000/docs

## Переменные окружения

Все необязательные. Без них сервис работает со стендом.

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `AIBIRD_DATABASE_URL` | стенд из `cloud/.env.example` | Адрес БД |
| `AUTH_PUBLIC_KEY_FILE` | `auth_service/keys/public.pem` | Ключ для проверки токенов |
| `MQTT_HOST` | `127.0.0.1` | Брокер |
| `MQTT_PORT` | `1883` | |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | нет | На стенде брокер без пароля |
| `MQTT_CLIENT_ID` | `aibird-ingest` | |
| `MQTT_TOPIC_PREFIX` | `birdnet` | |
| `INGEST_MAX_FUTURE_SKEW_SECONDS` | `300` | Насколько время пакета может опережать сервер |
| `BACKEND_CORS_ORIGINS` | пусто | Адреса фронтенда через запятую |

## Проверка руками

Завести датчик (токен — из `POST /api/v1/auth/login`, роль `super_admin` или `field_engineer`):

```text
curl -X POST http://127.0.0.1:8000/api/v1/devices -H "Authorization: Bearer <токен>" -H "Content-Type: application/json" -d "{\"device_id\":\"sensor-001\",\"latitude\":53.41,\"longitude\":58.98,\"status\":\"active\"}"
```

Отправить пакет в брокер стенда:

```text
docker compose exec mqtt mosquitto_pub -t birdnet/sensor-001/telemetry -q 1 -m "{\"timestamp_utc\":\"2026-10-25T03:15:27Z\",\"battery_v\":3.71}"
```

В окне `python -m backend mqtt` появится строка с `"event": "stored"`. Таймсерия:

```text
curl http://127.0.0.1:8000/api/v1/devices/sensor-001/telemetry -H "Authorization: Bearer <токен>"
```

## REST

| Метод и путь | Право | Что делает |
|---|---|---|
| `GET /api/v1/devices` | `devices:read` | Список; `?format=geojson` — FeatureCollection для карты; `status`, `limit`, `offset` |
| `GET /api/v1/devices/{device_id}` | `devices:read` | Один датчик |
| `POST /api/v1/devices` | `devices:write` | Завести датчик |
| `PATCH /api/v1/devices/{device_id}` | `devices:write` | Изменить; координаты меняются парой |
| `DELETE /api/v1/devices/{device_id}` | `devices:write` | Удалить датчик без данных; с данными — 409, списывать через `status: retired` |
| `GET /api/v1/devices/{device_id}/maintenance` | `devices:read` | Журнал обслуживания |
| `POST /api/v1/devices/{device_id}/maintenance` | `maintenance:write` | Запись в журнал |
| `GET /api/v1/devices/{device_id}/telemetry` | `telemetry:read` | Таймсерия; `from`, `to`, `limit`, `cursor` из `next_cursor` |

B2B-клиент видит только датчики своего `client_id`. В черновике прав у клиента нет `devices:read`, поэтому сейчас эти адреса ему отвечают 403.

## Тесты

Из каталога `cloud/`:

```text
pytest backend auth_service --cov=backend --cov=auth_service
```

Тесты с БД и брокером запускаются, если заданы адреса:

PowerShell:

```text
$env:AIBIRD_TEST_DATABASE_URL = "postgresql+psycopg://aibird:aibird-stand@127.0.0.1:5432/aibird"
$env:AIBIRD_TEST_MQTT = "127.0.0.1:1883"
pytest backend auth_service --cov=backend --cov=auth_service
```

Linux и macOS:

```text
AIBIRD_TEST_DATABASE_URL=postgresql+psycopg://aibird:aibird-stand@127.0.0.1:5432/aibird AIBIRD_TEST_MQTT=127.0.0.1:1883 pytest backend auth_service --cov=backend --cov=auth_service
```

Тесты создают датчики с уникальным префиксом и удаляют их за собой. Брокерные тесты публикуют в свою ветку тем, а не в `birdnet/`.

## Известные ограничения

- Пакет подтверждается брокеру при получении. Если БД недоступна, пакет уходит в лог как `db_error` и не повторяется. Для пилота телеметрия дублируется на SD-карте; ручное подтверждение после записи — задача спринта 3 вместе с валидацией.
- Луч пеленга (`bearings.geom`) не строится: это Direction QA и трекинг, спринты 5–6.
- Счётчики приёма пока только в логе при остановке; метрики — вместе с мониторингом.

## Приём WAV

`POST /api/v1/ingest/wav` принимает multipart с полями `event_id` (UUID),
`device_id`, `timestamp_utc` (ISO 8601 с часовым поясом) и `file`.
Для события из MQTT укажите идентификатор, датчик и время исходного пакета.
Файл должен соответствовать `config/window_config.yaml`: 4 канала, PCM16,
44 100 Гц, 10 секунд для текущей версии конфига.

Поднимите S3 и Redis через Compose, заранее создайте закрытый бакет и задайте
`WAV_S3_BUCKET`, `WAV_S3_ENDPOINT`, `WAV_S3_ACCESS_KEY`, `WAV_S3_SECRET_KEY` и
`WAV_CELERY_BROKER_URL`. Для локального стенда endpoint — `http://127.0.0.1:9000`,
адрес брокера — Redis на порту 6379 с паролем из `.env.example`.
Без `WAV_S3_BUCKET` загрузка отвечает 503.

Успешный ответ 202 содержит `event_id`, `status` и `wav_url` на 15 минут.
Повтор идентичного запроса возвращает новую временную ссылку без повторной
постановки в очередь после подтверждённой постановки. Другой файл или
метаданные для того же события возвращают 409. В Redis задача публикуется
в очередь `wav` как `backend.process_wav` с идентификатором события.
Обработчик должен быть идемпотентным по этому идентификатору, поскольку при
сбое между публикацией и записью статуса доставка может повториться.
Для проверки стенда запустите `python .wav-smoke.py` из `cloud/` после миграций
и создания ключей авторизации. Скрипт создаёт тестовые данные и бакет.

### Обработчик очереди

Из `cloud/` с теми же настройками БД, S3 и Redis, что у API:

```text
python -m celery -A backend.wav_worker:app worker --pool=solo --queues=wav --loglevel=INFO
```

Обработчик скачивает WAV, проверяет SHA-256 и формат и переводит событие
в `done`. Заглушка оставляет поля распознавания прежними. Повторная задача
для завершённого события пропускается. При недоступности S3 возможны три
повтора. Если файл отсутствует, повреждён или повторы исчерпаны, событие
сохраняется со статусом `error` и признаком `pipeline_error`.

Проверка с реальным Celery на локальном стенде: `python .wav-worker-smoke.py`.
Скрипт использует Redis DB 14 и создаёт собственные тестовые данные.

## Пеленги и треки одного датчика

При обработке MQTT-события L0 строится в PostGIS от координат установки
на 3000 м по географическому азимуту. Для геометрии нужна уверенность от 0,5.
Пеленги с качеством poor или ambiguous сохраняются без луча.

Для нескольких пригодных пеленгов с одинаковым локальным track_id одного
датчика строится L1. В tracks сохраняются средний луч, круговое среднее и
кратчайшая угловая разница между первым и последним пеленгами. В GeoJSON
L1 представлен веером по крайним лучам, а при совпадении направлений —
линией. Положение птицы из этих данных не вычисляется.

GET /api/v1/tracks возвращает GeoJSON FeatureCollection уровней L0 и L1,
фильтрует по device_id и поддерживает limit от 1 до 500. Нужен JWT с правом
tracks:read. B2B-клиент видит только геометрию своего клиента.
Геометрия строится для новых MQTT-событий. Старые записи не пересчитываются.

## Фузия L2

Команда из cloud: `python -m backend.fusion`. Она проверяет последние 15 минут
по классифицированным событиям. Две пригодные геометрии разных датчиков
с одинаковым client_id и видом, с разницей времени до 30 секунд включительно,
могут создать L2, если пересекаются в одной точке и у обоих только один
возможный партнёр в проверяемом интервале. Unknown, незавершённые события и
краснокнижные виды исключены из точечной выдачи L2.

Пара сохраняется в tracks и track_events. Геометрия точки рассчитывается
из связанных лучей при выдаче GET /api/v1/tracks, поэтому миграция
LINESTRING в tracks.geom не требуется. У L2 device_id равен null; для
фильтра device_id возвращаются одиночные L0/L1. Повторный прогон не
создаёт вторую пару. Все оценки остаются приближёнными.

В текущем стенде модель-заглушка не назначает вид, поэтому реальные L2
появятся после подключения классификатора. Автоматический запуск каждые
5 минут и слои визуализации L2 необходимо согласовать отдельно.

## Коридоры L3

GET /api/v1/tracks/corridors?species_id=<UUID>&from=<ISO8601>&to=<ISO8601>
возвращает GeoJSON FeatureCollection. Право tracks:read, клиентская изоляция
применяется до подсчёта треков; внутренние роли получают отдельные кластеры
по клиентам. При менее 50 пригодных L2 одного вида у клиента ответ пустой.

В прототипе используется PostGIS ST_ClusterDBSCAN в EPSG:3857 с eps 2000
проекционных метров, minpoints 5 и буфером 100 проекционных метров вокруг
выпуклой оболочки кластера. Эти параметры предварительные, без калибровки
по полевым наблюдениям. Геометрия отражает плотность оценок L2, направление
миграции из неё не выводится. Краснокнижные виды исключены из выдачи.
Результат формируется при запросе; миграция схемы tracks.geom не требуется.
Синтетическая приёмка: 49 треков — 0 полигонов, 50 — два кластера по 25.

## Экспорт и уведомления

Экспорт требует export:read и tracks:read, использует те же ограничения
доступа, что карта. GET /api/v1/export/tracks?format=csv|geojson
принимает device_id и limit (до 500). GET /api/v1/export/corridors принимает
species_id, from, to и format. CSV содержит UTF-8 BOM, сохраняет геометрию
как JSON и экранирует формульные префиксы в строковых полях.

Краснокнижные уведомления формируются из событий со статусом done и известным
видом, у которого в каталоге red_book_flag=true. Запуск из cloud:

```text
python -m backend.red_book_alerts
```

Настройте RED_BOOK_WEBHOOK_URL и RED_BOOK_WEBHOOK_SECRET только для
согласованного получателя, также WAV_CELERY_BROKER_URL для отметок доставки.
Без URL уведомления отключены. Команда проверяет события, обновлённые за 24 часа.
Для регулярной обработки её можно вызывать по расписанию. Запрос POST JSON
подписывается HMAC SHA-256 (X-AIBird-Signature) и содержит Idempotency-Key
из идентификаторов события и вида, без координат и WAV. Получатель должен
дедуплицировать по ключу на случай сбоя между отправкой и отметкой Redis.
Неуспешные доставки можно повторить в пределах окна обработки.
Список 50 видов пилота пока не содержит red_book_flag=true: тест использует
временную синтетическую запись, реальные флаги определяет орнитолог.
