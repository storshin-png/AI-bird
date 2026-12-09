"""Локальный прогон стенда CLOUD-002.

Запуск из каталога cloud/:

    python local_smoke.py

Поднимает Compose, применяет миграции, проверяет auth, REST, MQTT и треки.
Пароль пользователя стенда берётся из AIBIRD_NEW_PASSWORD или генерируется
в памяти и в отчёт не пишется. Приём WAV запускается, только если заданы
WAV_S3_BUCKET и WAV_CELERY_BROKER_URL.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "SMOKE.md"
SERVICES = ("postgres", "mqtt", "redis", "minio")
AUTH_PORT = 8001
API_PORT = 8000


def _python() -> str:
    return sys.executable


def _run(args: list[str], *, cwd: Path = ROOT, env: dict | None = None, input_bytes: bytes | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        args,
        cwd=cwd,
        env=merged,
        input=input_bytes,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _text(result: subprocess.CompletedProcess) -> str:
    out = (result.stdout or b"").decode("utf-8", "replace")
    err = (result.stderr or b"").decode("utf-8", "replace")
    text = (out + ("\n" + err if err else "")).strip()
    return text[-2000:]


def _http(method: str, url: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict | str]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed


def _wait_port(port: int, seconds: int = 40) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(1)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.5)
    return False


def _compose_ps() -> list[dict]:
    result = _run(["docker", "compose", "ps", "--format", "json"])
    rows = []
    for line in (result.stdout or b"").decode().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _healthy() -> tuple[bool, str]:
    rows = _compose_ps()
    by_name = {row.get("Service"): row for row in rows}
    missing = [name for name in SERVICES if name not in by_name]
    bad = [
        f"{name}={by_name[name].get('Health') or by_name[name].get('Status')}"
        for name in SERVICES
        if name in by_name and by_name[name].get("Health") != "healthy"
    ]
    if missing or bad:
        return False, ", ".join(missing + bad) or "сервисы не найдены"
    return True, "postgres, mqtt, redis, minio healthy"


def _venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv" / "Scripts" / "python.exe"
    return ROOT / ".venv" / "bin" / "python"


def _imports_ok(python: Path) -> bool:
    probe = _run(
        [str(python), "-c", "import alembic, fastapi, uvicorn, celery, boto3, aiomqtt, httpx"],
        timeout=30,
    )
    return probe.returncode == 0


def _ensure_venv() -> tuple[bool, str, Path]:
    python = _venv_python()
    if not python.exists():
        created = _run([_python(), "-m", "venv", str(ROOT / ".venv")], timeout=120)
        if created.returncode != 0:
            return False, _text(created), python
    if _imports_ok(python):
        return True, f"окружение {python} (уже готово)", python
    install = _run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--prefer-binary",
            "-r",
            "db/requirements.txt",
            "-r",
            "backend/requirements-dev.txt",
            "-r",
            "simulator/requirements.txt",
        ],
        timeout=1200,
    )
    if install.returncode != 0:
        return False, _text(install), python
    if not _imports_ok(python):
        return False, "зависимости поставлены, но импорт не прошёл", python
    return True, f"окружение {python}", python


def _alembic(python: Path) -> tuple[bool, str]:
    result = _run([str(python), "-m", "alembic", "upgrade", "head"], cwd=ROOT / "db", timeout=180)
    if result.returncode != 0:
        return False, _text(result)
    current = _run([str(python), "-m", "alembic", "current"], cwd=ROOT / "db")
    revision = next(
        (line.strip() for line in _text(current).splitlines() if line.strip() and "INFO" not in line),
        "upgrade head",
    )
    return True, revision


def _auth_user(python: Path) -> tuple[bool, str, str, str]:
    password = os.environ.get("AIBIRD_NEW_PASSWORD") or secrets.token_urlsafe(18)
    email = f"smoke-{uuid4().hex[:8]}@aibird.local"
    keys = _run([str(python), "-m", "auth_service", "keys"], cwd=ROOT)
    if keys.returncode != 0 and "Чтобы заменить" not in _text(keys):
        return False, _text(keys), email, password
    created = _run(
        [str(python), "-m", "auth_service", "create-user", "--email", email, "--role", "super_admin", "--full-name", "Smoke"],
        cwd=ROOT,
        env={"AIBIRD_NEW_PASSWORD": password},
    )
    if created.returncode != 0:
        return False, _text(created), email, password
    return True, email, email, password


def _start_servers(python: Path) -> list[subprocess.Popen]:
    loop = ["--loop", "asyncio:SelectorEventLoop"]
    commands = [
        [str(python), "-m", "uvicorn", "--factory", "auth_service.app:create_app", "--host", "127.0.0.1", "--port", str(AUTH_PORT), *loop],
        [str(python), "-m", "uvicorn", "--factory", "backend.app:create_app", "--host", "127.0.0.1", "--port", str(API_PORT), *loop],
        [str(python), "-m", "backend", "mqtt"],
    ]
    processes = []
    log_dir = ROOT / "simulator" / "out"
    log_dir.mkdir(parents=True, exist_ok=True)
    for index, command in enumerate(commands):
        log = (log_dir / f"smoke-proc-{index}.log").open("w", encoding="utf-8")
        processes.append(subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT))
    return processes


def _stop(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def _auth_flow(email: str, password: str) -> tuple[bool, str, str]:
    status, body = _http("POST", f"http://127.0.0.1:{AUTH_PORT}/api/v1/auth/login", {"email": email, "password": password})
    if status != 200 or not isinstance(body, dict):
        return False, f"login {status} {body}", ""
    access = body["access_token"]
    refresh = body["refresh_token"]
    me_status, me = _http("GET", f"http://127.0.0.1:{AUTH_PORT}/api/v1/auth/me", token=access)
    if me_status != 200 or not isinstance(me, dict) or me.get("email") != email:
        return False, f"/me {me_status} {me}", ""
    refreshed, new_tokens = _http("POST", f"http://127.0.0.1:{AUTH_PORT}/api/v1/auth/refresh", {"refresh_token": refresh})
    if refreshed != 200 or not isinstance(new_tokens, dict):
        return False, f"refresh {refreshed} {new_tokens}", ""
    logout, _ = _http("POST", f"http://127.0.0.1:{AUTH_PORT}/api/v1/auth/logout", {"refresh_token": new_tokens["refresh_token"]})
    if logout not in (200, 204):
        return False, f"logout {logout}", ""
    again, logged = _http("POST", f"http://127.0.0.1:{AUTH_PORT}/api/v1/auth/login", {"email": email, "password": password})
    if again != 200 or not isinstance(logged, dict):
        return False, f"повторный login {again}", ""
    return True, "login, /me, refresh, logout", logged["access_token"]


def _devices(token: str, device_id: str) -> tuple[bool, str]:
    created, body = _http(
        "POST",
        f"http://127.0.0.1:{API_PORT}/api/v1/devices",
        {"device_id": device_id, "latitude": 53.41, "longitude": 58.98, "status": "active"},
        token,
    )
    if created != 201 and created != 200:
        return False, f"создание {created} {body}"
    listed, geo = _http("GET", f"http://127.0.0.1:{API_PORT}/api/v1/devices?format=geojson", token=token)
    if listed != 200 or not isinstance(geo, dict) or geo.get("type") != "FeatureCollection":
        return False, f"geojson {listed} {geo}"
    ids = [feature.get("id") for feature in geo.get("features", [])]
    if device_id not in ids:
        return False, f"в GeoJSON нет {device_id}"
    return True, f"датчик {device_id}, точек {len(ids)}"


def _mqtt(device_id: str) -> tuple[bool, str, str]:
    stamp = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    event_id = str(uuid4())
    telemetry = {"timestamp_utc": stamp, "battery_v": 3.71, "device_id": device_id}
    event = {
        "event_id": event_id,
        "timestamp_utc": stamp,
        "bird_flag": True,
        "azimuth_geo_deg": 152.5,
        "azimuth_confidence": 0.78,
        "bearing_quality": "good",
        "device_id": device_id,
    }
    for topic, payload in (
        (f"birdnet/{device_id}/telemetry", telemetry),
        (f"birdnet/{device_id}/event", event),
    ):
        published = _run(
            ["docker", "compose", "exec", "-T", "mqtt", "mosquitto_pub", "-t", topic, "-q", "1", "-s"],
            input_bytes=json.dumps(payload).encode(),
        )
        if published.returncode != 0:
            return False, _text(published), event_id
    return True, f"telemetry и event {event_id}", event_id


def _tracks(token: str, device_id: str) -> tuple[bool, str]:
    deadline = time.time() + 20
    last = ""
    while time.time() < deadline:
        status, body = _http("GET", f"http://127.0.0.1:{API_PORT}/api/v1/tracks?device_id={device_id}", token=token)
        last = f"{status} {body if not isinstance(body, dict) else body.get('features', body)}"
        if status == 200 and isinstance(body, dict) and body.get("features"):
            return True, f"треков {len(body['features'])}"
        time.sleep(1)
    return False, f"треки не появились: {last}"


def _wav() -> tuple[bool, str]:
    bucket = os.environ.get("WAV_S3_BUCKET")
    broker = os.environ.get("WAV_CELERY_BROKER_URL")
    if not bucket or not broker:
        return True, "WAV не гонялся: не заданы WAV_S3_BUCKET и WAV_CELERY_BROKER_URL"
    result = _run([str(_venv_python()), ".wav-worker-smoke.py"], timeout=240)
    if result.returncode != 0:
        return False, _text(result)
    return True, "приём WAV и обработчик Celery прошли"


def _versions() -> str:
    docker = _run(["docker", "version", "--format", "{{.Server.Version}}"])
    server = (docker.stdout or b"").decode().strip() or "неизвестна"
    return f"Python {sys.version.split()[0]}, Docker {server}"


def main() -> int:
    lines = [f"# Прогон стенда", "", f"Дата: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}", "", _versions(), ""]
    processes: list[subprocess.Popen] = []
    ok = True
    try:
        healthy, detail = _healthy()
        if healthy:
            lines.append(f"- Compose: прошло. уже запущен: {detail}")
        else:
            # Не трогаем тома. Только поднять недостающие сервисы, без пересборки.
            up = _run(["docker", "compose", "up", "-d", "--no-build"], timeout=180)
            if up.returncode != 0:
                lines.append(f"- Compose: ошибка. {_text(up)}")
                ok = False
            else:
                deadline = time.time() + 120
                while time.time() < deadline:
                    healthy, detail = _healthy()
                    if healthy:
                        break
                    time.sleep(2)
                lines.append(f"- Compose: {'прошло' if healthy else 'ошибка'}. {detail}")
                ok = ok and healthy
        if not ok:
            _write(lines, ok)
            return 1

        ready, detail, python = _ensure_venv()
        lines.append(f"- Окружение: {'прошло' if ready else 'ошибка'}. {detail}")
        if not ready:
            _write(lines, False)
            return 1
        migrated, detail = _alembic(python)
        lines.append(f"- Миграции: {'прошло' if migrated else 'ошибка'}. {detail}")
        ok = ok and migrated
        if not migrated:
            _write(lines, ok)
            return 1

        created, detail, email, password = _auth_user(python)
        lines.append(f"- Пользователь super_admin: {'прошло' if created else 'ошибка'}. {email if created else detail}")
        ok = ok and created
        if not created:
            _write(lines, ok)
            return 1

        processes = _start_servers(python)
        if not (_wait_port(AUTH_PORT) and _wait_port(API_PORT)):
            lines.append("- Сервисы API: ошибка. порты 8001 или 8000 не открылись")
            _write(lines, False)
            return 1
        time.sleep(1)
        auth_ok, detail, token = _auth_flow(email, password)
        lines.append(f"- Auth: {'прошло' if auth_ok else 'ошибка'}. {detail}")
        ok = ok and auth_ok
        device_id = f"smoke{uuid4().hex[:8]}"
        if auth_ok:
            devices_ok, detail = _devices(token, device_id)
            lines.append(f"- REST устройств: {'прошло' if devices_ok else 'ошибка'}. {detail}")
            ok = ok and devices_ok
            if devices_ok:
                mqtt_ok, detail, _event = _mqtt(device_id)
                lines.append(f"- MQTT: {'прошло' if mqtt_ok else 'ошибка'}. {detail}")
                ok = ok and mqtt_ok
                if mqtt_ok:
                    tracks_ok, detail = _tracks(token, device_id)
                    lines.append(f"- Треки: {'прошло' if tracks_ok else 'ошибка'}. {detail}")
                    ok = ok and tracks_ok
        wav_ok, detail = _wav()
        lines.append(f"- WAV: {'прошло' if wav_ok else 'ошибка'}. {detail}")
        ok = ok and wav_ok
    except subprocess.TimeoutExpired as exc:
        lines.append(f"- Таймаут: {exc.cmd}")
        ok = False
    finally:
        _stop(processes)
    _write(lines, ok)
    print("\n".join(lines))
    print(f"отчёт: {REPORT}")
    return 0 if ok else 1


def _write(lines: list[str], ok: bool) -> None:
    lines.insert(3, f"Итог: {'прошло' if ok else 'есть ошибки'}. Пароли и токены в отчёт не входят.")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())
