# CLOUD-003. Docker-стенд Backend для команды с доступом с карты

Статус: закрыт (сдан)
Дата: 2026-12-09
Закрыт: 2026-12-09
Кто выдал: руководитель проекта (`project-lead`)
Исполнитель: `backend-agent`
Зона: `cloud/`
Ветка: `cloud/docker-demo`
PR: #37 (влит в `main`)
Направление: `doc_v2/directions/2026-12-09-local-then-docker.md` (уточнение CEO: любой запускает Docker, веб по порту показывает результаты на карте; в первую очередь Backend)
ТЗ: `doc_v2/agents/04_BACKEND.md`
Спека: уже влитый контур auth, MQTT/REST, WAV/Celery, `GET /api/v1/tracks`
Вливает: CEO, GitHub `storshin-png`

Итог: `docker compose --profile demo up -d --build` поднимает auth/API/seed; логин `demo@aibird.local` / `aibird-demo-stand`. Инструкция для команды: `doc_v2/instructions/STAND_LOCAL.md`.

## Входы

- `CLOUD-002` влит (`cloud/local-smoke`, smoke/README)
- `cloud/docker-compose.yml`, сервисы auth/backend/mqtt/simulator на `main`
- `web/` — карту рисует пакет `GIS-002`; этот пакет обязан отдать API и CORS так, чтобы карта в браузере ходила на Backend контейнера
- `config/window_config.yaml` — только чтение

## Сделать

Собрать **один** способ запуска для любого участника (Windows/Linux/macOS):

```text
cd cloud
docker compose --profile demo up -d --build
```

(имя профиля/команда могут отличаться, но одна команда из README).

В Compose (или связанных Dockerfile) поднять как минимум:

1. Уже существующие: PostgreSQL+PostGIS+Timescale, MQTT, Redis, S3-совместимое хранилище.
2. **Приложения Backend:** auth (`8001`), API устройств/WAV/tracks (`8000`), MQTT-ingest, при необходимости Celery worker для WAV.
3. Миграции Alembic до `head` при старте (или init-контейнер один раз).
4. Демо-данные без ручного CLI: пользователь для входа на карту + минимум одно устройство и события/пеленги так, чтобы `GET /api/v1/devices?format=geojson` и `GET /api/v1/tracks` отдавали непустой GeoJSON (симулятор при старте или seed-скрипт в контейнере).
5. CORS и публичные URL: фронт с `http://127.0.0.1:<web-port>` может вызывать auth и API на опубликованных портах. Адрес API для фронта зафиксировать в `.env.example` / README (например `VITE_API_URL` / `VITE_AUTH_URL`).
6. Инструкция в `cloud/README.md`: клон → Docker Desktop → одна команда → какие порты открыть → логин для демо → как проверить `/docs`, tracks и что карта (после GIS-002) смотрит сюда.
7. Остановка: `docker compose down` (тома по умолчанию сохраняются; `-v` — сброс).

Образ(а) должны собираться из репозитория без секретов с машины автора. Пароли только стендовые из `.env.example`. Публикация в registry (GHCR и т.п.) — описать команды в README; загрузку в «облако» делает CEO.

## Границы

Окно анализа и схему БД не менять без отдельного contract-PR. Не класть боевые секреты, ключи RSA в git (генерировать при старте контейнера в volume). Сырое полевое аудио не коммитить. Каталог `web/src` этим пакетом не переписывать — максимум пример env для фронта в `cloud/` или корне. Прошивку и ML в этот compose не включать. Diff в основном `cloud/`; корневой README — только указатель «как поднять демо».

## Проверка

На чистой машине с Docker:

1. Одна команда из README поднимает сервисы.
2. `http://127.0.0.1:8001/docs` и `http://127.0.0.1:8000/docs` открываются.
3. Логин демо-пользователя выдаёт JWT.
4. После демо-сида `GET /api/v1/tracks` и devices GeoJSON не пустые (с токеном).
5. `python contracts/check_window_config.py` и compileall cloud не ломаются.
6. Один PR, описание по шаблону GitHub, CI зелёный.

## Связка

Параллельно или сразу после — `GIS-002`: веб на порту рисует устройства и треки с этого Backend. Без GIS-002 Backend-стенд всё равно обязан отдавать данные для карты.
