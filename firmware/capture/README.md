# Каркас захвата четырёх каналов

Пакет `CTO-001`, ветка `firmware/capture`. Захват 44.1 кГц / 16 бит / 4 канала, кольцевой буфер pre-roll ≥ 2 с, событие WAV 10 с, параметры окна из `../../config/window_config.yaml`, телеметрия по `MVP_SPEC.md` §2.1, `event_id` — UUID v4.

Платы в этом пакете нет: сдан отчёт формата на WAV (`REPORT.md`). Прогон на ESP32-S3 не заявляется. Размер модели и время инференса не измерялись.

Не путать с `../debug_stand/` (один микрофон) и `../gadget_simple/` (плата 4 mic). Этот каталог — каркас события и контракта окна для спринта 1. Он вспомогательный и не входит в три прошивки платы gadget-simple. Обзор всех прошивок: [`../README.md`](../README.md).

## Состав

| Путь | Назначение |
|---|---|
| `components/dsp/window_contract.h` | Цифры окна = `config/window_config.yaml` |
| `components/dsp/ring_buffer.*` | Кольцо pre-roll ≥ 2 с, interleaved N/E/S/W |
| `components/dsp/event_wav.*` | Сборка и запись события 10 с |
| `components/dsp/telemetry.h` | Поля LoRaWAN из MVP_SPEC §2.1 |
| `host/check_contract.py` | Сверка заголовка с yaml |
| `host/run_capture_demo.py` | Host-демо: WAV + телеметрия + отчёт |
| `REPORT.md` | Отчёт формата WAV и чеклист |

## Проверка без платы

```text
python contracts/check_window_config.py
python firmware/capture/host/check_contract.py
python firmware/capture/host/run_capture_demo.py
```

Ожидание: 4 канала, 44.1 кГц, 16 бит, событие 10 с, окно совпало с конфигом. WAV пишется в `artifacts/` и в git не входит.
