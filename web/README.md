# Веб

Карта датчиков, пеленги, треки, карточка события, очередь Unknown и экспорт. Экраны — `../doc_v2/MVP_SPEC.md` §2.3. Приёмка — у GIS-разработчика.

Сейчас карта ходит на демо-стенд Backend: вход через `POST /api/v1/auth/login`, устройства — `GET /api/v1/devices?format=geojson`, пеленги и треки — `GET /api/v1/tracks`. Список видов не зашит: `loadSpecies()` возвращает пустой список, источник будет `GET /species`.

## Локально

```text
npm install
npm run build
npm run preview
```

Разработка:

```text
npm install
npm run dev
```

URL Backend задаются через `VITE_AUTH_URL` и `VITE_API_URL` (см. `.env.example`). По умолчанию auth — `http://127.0.0.1:8001`, API — `http://127.0.0.1:8000`.

## Docker

Полная пошаговая инструкция стенда (Backend + карта + логин): [`../doc_v2/instructions/STAND_LOCAL.md`](../doc_v2/instructions/STAND_LOCAL.md).

Backend должен быть уже поднят (пакет CLOUD-003 или локальный smoke). Затем:

```text
cd web
docker compose up -d --build
```

Открыть http://127.0.0.1:4173

## Проверка сборки

Из каталога `web`:

```text
npm install
npm run build
```
