# CLOUD-002. Локальный прогон стенда у CEO

Статус: закрыт
Дата: 2026-12-09
Дата закрытия: 2026-12-09
Решение: влит в `origin/main` (PR #33, ветка `cloud/local-smoke`). Следующий пакет зоны — `CLOUD-003`.
Кто выдал: руководитель проекта (`project-lead`)
Исполнитель: `backend-agent`
Зона: `cloud/`
Ветка: `cloud/local-smoke`
Направление: решение CEO 2026-12-09 — сначала полный прогон на машине CEO, затем Docker-образ для команды
ТЗ: `doc_v2/agents/04_BACKEND.md`
Спека: `doc_v2/AI_AGENTS_SPEC.md` §4.2–4.3; приём WAV и треки — как в `cloud/backend/README.md` на `main`
Вливает: CEO, GitHub `storshin-png`

## Входы

- `origin/main` с уже влитым стендом Compose, схемой, auth, MQTT/REST, simulator, WAV/Celery, `GET /api/v1/tracks`
- `cloud/README.md`, `cloud/auth_service/README.md`, `cloud/backend/README.md`, `cloud/simulator/README.md`
- `config/window_config.yaml` — только чтение
- машина CEO: Docker Desktop, Python 3.12 предпочтительно; на Windows для uvicorn — `--loop asyncio:SelectorEventLoop`

Предыдущий пакет зоны `CLOUD-001` закрыт: схема и последующий облачный контур уже в `main`.

## Сделать

1. **Скрипт или чеклист прогона** в `cloud/`, который на машине CEO поднимает и проверяет текущий стенд без ручной «магии»:
   - `docker compose up -d` и healthy для postgres, mqtt, redis, хранилища;
   - `alembic upgrade head`;
   - ключи auth и пользователь `super_admin` (пароль не коммитить; допускается `AIBIRD_NEW_PASSWORD` / интерактив);
   - auth: login → `/me` → refresh → logout;
   - REST: создать устройство, GeoJSON устройств;
   - MQTT: телеметрия/событие (симулятор или `mosquitto_pub` с корректным JSON на Windows);
   - `GET /api/v1/tracks` при наличии событий с пеленгами;
   - приём WAV и Celery — если бакет и переменные `WAV_*` заданы; иначе в отчёте явно «WAV не гонялся» и почему.

2. **Короткий отчёт** в `cloud/` (например `cloud/SMOKE.md` или раздел в README): что прошло, что упало, версии Python/Docker, команды копипастой. Секреты и пароли в отчёт не писать.

3. **Починить только то**, без чего прогон на Windows у CEO ломается (документация, мелкий скрипт обхода `loop_factory` на 3.11, кавычки MQTT). Контракт окна, схему БД и публичный API не менять в этом пакете, кроме явной ошибки, блокирующей smoke — тогда стоп и вопрос CEO.

## Границы

Полный «один контейнер для всей команды» и публикация образа в облако — **следующий** пакет `CLOUD-003`, не этот. Веб (`web/`) в compose не добавлять. ML, прошивку, виды, лицензии не трогать. Diff только `cloud/` (и при необходимости указатель в корневом README). Секреты, `.env`, ключи, WAV, venv в git не класть.

## Проверка

```text
python contracts/check_window_config.py
python -m compileall -q cloud/backend cloud/auth_service cloud/simulator contracts
```

В PR: чеклист/скрипт + отчёт прогона на машине CEO (или явная пометка, что CEO прогоняет команды из PR у себя и прикладывает результат). Один pull request, описание по шаблону GitHub. CI зелёный.

## После влития

РП выдаёт `CLOUD-003`: Docker Compose / образ со всеми сервисами приложения для локального запуска участниками (в т.ч. KristySvetus) без ручной сборки venv.
