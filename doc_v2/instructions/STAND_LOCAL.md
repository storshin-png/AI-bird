# Локальное развёртывание демо-стенда

Инструкция для любого участника проекта. После выполнения шагов у вас локально работают Backend (auth, API, БД, MQTT) и карта в браузере.

Репозиторий: https://github.com/storshin-png/AI-bird  
Стенд уже в Git (`main`): код в `cloud/` и `web/`. Отдельный архив не нужен.

Есть два способа запуска:

- **Готовые образы** из релиза GitHub — без сборки, быстрее. Раздел 2а.
- **Сборка из исходников** — разделы 2 и 3. Нужна, если вы меняете код `cloud/` или `web/`.

Готовые образы: релиз [`stand-2026-12-28`](https://github.com/storshin-png/AI-bird/releases/tag/stand-2026-12-28), сборка из `main` `8eacd99`, интерфейс мониторинга из PR #80.

| Архив | Образ | Что внутри |
|---|---|---|
| `aibird-stand-app.tar` (92 МБ) | `aibird-stand-app:demo` | auth, API, ingest, wav-worker, миграции, демо-сид |
| `aibird-stand-postgres.tar` (274 МБ) | `aibird-stand-postgres:pg16-postgis3.4-timescaledb2` | PostgreSQL 16 + PostGIS 3.4 + TimescaleDB 2 |
| `aibird-web.tar` (20 МБ) | `aibird-web-web:latest` | карта и панель мониторинга |

MQTT, Redis и S3 (`eclipse-mosquitto`, `redis`, `pgsty/silo`) Docker скачивает из Docker Hub сам.

---

## 0. Что понадобится

| ПО | Зачем |
|---|---|
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows/macOS) или Docker Engine + Compose v2 (Linux) | Backend и карта в контейнерах |
| Git | Клон репозитория |
| Браузер | Вход на карту |
| Доступ к репозиторию GitHub | Приглашение в `storshin-png/AI-bird` |

Свободно желательно ≥ 8 ГБ RAM и ≥ 10 ГБ на диске под образы Docker.

Перед шагом 2 убедитесь, что Docker Desktop **запущен** (иконка в трее / статус «Running»).

---

## 1. Клонировать репозиторий

В терминале (PowerShell, Terminal, cmd):

```text
git clone https://github.com/storshin-png/AI-bird.git
cd AI-bird
git checkout main
git pull
```

Дальше все пути — относительно каталога `AI-bird`.

---

## 2а. Быстрый запуск из готовых образов

### 2а.1. Скачать и загрузить образы

Скачать три архива со страницы [релиза](https://github.com/storshin-png/AI-bird/releases/tag/stand-2026-12-28) или командой из каталога `AI-bird` (в Windows 10+ `curl` есть по умолчанию):

```text
curl -LO https://github.com/storshin-png/AI-bird/releases/download/stand-2026-12-28/aibird-stand-app.tar
curl -LO https://github.com/storshin-png/AI-bird/releases/download/stand-2026-12-28/aibird-stand-postgres.tar
curl -LO https://github.com/storshin-png/AI-bird/releases/download/stand-2026-12-28/aibird-web.tar
```

Загрузить в Docker:

```text
docker load -i aibird-stand-app.tar
docker load -i aibird-stand-postgres.tar
docker load -i aibird-web.tar
```

Архивы `*.tar` в Git не коммитить; после `docker load` их можно удалить.

### 2а.2. Запустить

Скопировать `.env` как в шагах 2.1 и 3.1, затем:

```text
cd cloud
docker compose -f docker-compose.yml -f docker-compose.prebuilt.yml --profile demo up -d

cd ../web
docker compose -f docker-compose.yml -f docker-compose.prebuilt.yml up -d
```

Браузер: http://127.0.0.1:4173, вход из раздела 4. Проверка и остановка — как в разделах 2.3 и 5, с теми же `-f`.

Если без `-f docker-compose.prebuilt.yml` выполнить `docker compose up`, Docker пересоберёт образы из исходников.

Готовый образ карты собран с адресами Backend `http://127.0.0.1:8001` и `http://127.0.0.1:8000`. Для других адресов собирайте карту из исходников (раздел 3).

---

## 2. Поднять Backend (профиль `demo`)

### 2.1. Перейти в `cloud` и скопировать настройки

**Windows (PowerShell / cmd):**

```text
cd cloud
copy .env.example .env
```

**macOS / Linux:**

```text
cd cloud
cp .env.example .env
```

Файл `.env` в Git не коммитить. Значения по умолчанию подходят только для локального стенда.

### 2.2. Запустить контейнеры

```text
docker compose --profile demo up -d --build
```

Первый запуск может занять несколько минут (скачивание образов и сборка).

### 2.3. Дождаться сида демо-данных

```text
docker compose logs demo-seed
```

В конце лога должен быть успешный выход (код 0, без ошибки login/seed). Если контейнер ещё работает — подождите 1–2 минуты и повторите команду.

Проверка статуса:

```text
docker compose --profile demo ps
```

Сервисы `postgres`, `mqtt`, `redis`, `s3`, `auth`, `api` и связанные с демо должны быть в состоянии running / exited(0) для одноразовых init/seed.

### 2.4. Проверить API вручную (по желанию)

**Windows (PowerShell):**

```text
Invoke-RestMethod -Method POST -Uri http://127.0.0.1:8001/api/v1/auth/login -ContentType "application/json" -Body '{"email":"demo@aibird.local","password":"aibird-demo-stand"}'
```

**macOS / Linux / Git Bash:**

```text
curl -s -X POST http://127.0.0.1:8001/api/v1/auth/login -H "Content-Type: application/json" -d "{\"email\":\"demo@aibird.local\",\"password\":\"aibird-demo-stand\"}"
```

В ответе должен быть `access_token`. Документация API: http://127.0.0.1:8001/docs и http://127.0.0.1:8000/docs

---

## 3. Поднять карту (`web`)

Backend из шага 2 должен уже работать.

### 3.1. Настройки фронта

**Windows:**

```text
cd ..\web
copy .env.example .env
```

**macOS / Linux:**

```text
cd ../web
cp .env.example .env
```

По умолчанию:

- `VITE_AUTH_URL=http://127.0.0.1:8001`
- `VITE_API_URL=http://127.0.0.1:8000`

Менять не нужно, если Backend слушает эти порты на этой же машине.

### 3.2. Запустить контейнер карты

```text
docker compose up -d --build
```

### 3.3. Открыть в браузере

Адрес: http://127.0.0.1:4173

---

## 4. Войти на стенд

| Поле | Значение |
|---|---|
| Email | `demo@aibird.local` |
| Пароль | `aibird-demo-stand` |

После входа на карте должны быть устройства и треки/пеленги (демо-сид).

---

## 5. Остановка

Сначала карта, затем Backend.

**В каталоге `web/`:**

```text
docker compose down
```

**В каталоге `cloud/`:**

```text
docker compose --profile demo down
```

Данные БД в Docker-томах сохраняются. Полный сброс стенда (удалить тома):

```text
docker compose --profile demo down -v
```

---

## 6. Если что-то не работает

| Симптом | Что сделать |
|---|---|
| `docker` / `compose` не находится | Установить Docker Desktop, перезапустить терминал, проверить `docker version` |
| Порт занят (5432, 8000, 8001, 4173, …) | Остановить другой процесс или другой compose на этой машине |
| Карта открывается, вход не проходит | Убедиться, что Backend запущен: `cd cloud` → `docker compose --profile demo ps`; смотреть `docker compose logs auth` и `demo-seed` |
| Карта пустая после входа | Подождать завершения `demo-seed`; логи: `docker compose logs demo-seed` |
| Старый/битый стенд | `cd cloud` → `docker compose --profile demo down -v`, затем снова шаг 2 |
| Нет доступа к GitHub | Попросить CEO добавить вас в репозиторий |

Логи Backend (из `cloud/`):

```text
docker compose --profile demo logs -f auth api demo-seed
```

---

## Краткая шпаргалка

Готовые образы:

```text
git clone https://github.com/storshin-png/AI-bird.git
cd AI-bird
# скачать три архива релиза stand-2026-12-28 (раздел 2а.1), затем:
docker load -i aibird-stand-app.tar
docker load -i aibird-stand-postgres.tar
docker load -i aibird-web.tar

cd cloud
copy .env.example .env          # или: cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.prebuilt.yml --profile demo up -d

cd ../web
copy .env.example .env          # или: cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.prebuilt.yml up -d
```

Сборка из исходников:

```text
git clone https://github.com/storshin-png/AI-bird.git
cd AI-bird/cloud
copy .env.example .env          # или: cp .env.example .env
docker compose --profile demo up -d --build

cd ../web
copy .env.example .env          # или: cp .env.example .env
docker compose up -d --build

# браузер → http://127.0.0.1:4173
# логин: demo@aibird.local
# пароль: aibird-demo-stand
```

Подробности по сервисам Backend: `cloud/README.md`. По карте: `web/README.md`.
