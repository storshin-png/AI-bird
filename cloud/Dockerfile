# Образ приложений демо-стенда: auth, API, MQTT-ingest, Celery, миграции, симулятор.
# Сборка из корня репозитория: docker compose --profile demo build
FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/cloud

COPY cloud/auth_service/requirements.txt auth_service/requirements.txt
COPY cloud/backend/requirements.txt backend/requirements.txt
COPY cloud/db/requirements.txt db/requirements.txt
COPY cloud/simulator/requirements.txt simulator/requirements.txt

RUN pip install --no-cache-dir --prefer-binary \
    -r db/requirements.txt \
    -r backend/requirements.txt \
    -r simulator/requirements.txt

COPY cloud/ /app/cloud/
COPY config/window_config.yaml /app/config/window_config.yaml

ENV PYTHONPATH=/app/cloud \
    PYTHONUNBUFFERED=1 \
    AUTH_PRIVATE_KEY_FILE=/keys/private.pem \
    AUTH_PUBLIC_KEY_FILE=/keys/public.pem

RUN chmod +x /app/cloud/demo/entrypoint.sh /app/cloud/demo/seed.sh \
    && mkdir -p /keys

ENTRYPOINT ["/app/cloud/demo/entrypoint.sh"]
CMD ["api"]
