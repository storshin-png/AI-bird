# Отчёт формата WAV — каркас захвата (CTO-001)

Пакет: `doc_v2/packets/CTO-001.md`
Ветка: `firmware/capture`
Плата: нет. Прогон на ESP32-S3 не заявляется.
Сырой WAV в git не коммитится; проверка пересоздаёт файл в `artifacts/`.

## Окно из `config/window_config.yaml`

| Ключ | Значение |
|---|---|
| `window_length_sec` | 2.5 |
| `sample_rate` | 44100 |
| `n_fft` | 1024 |
| `hop_length` | 512 |
| `window_function` | hann |
| `freq_max` | 22050 |
| `representation` | log_mel |
| `hop_inference_base_sec` | 1.0 |
| `hop_inference_adaptive_sec` | 2.0 |
| `hop_inference_high_sensitivity_sec` | 0.5 |
| `pre_roll_sec` | 2.0 |
| `event_wav_sec` | 10 |

## WAV события

| Параметр | Факт |
|---|---|
| Каналы | 4 |
| Частота | 44100 Гц |
| Битность | 16 |
| Длина | 10.0 с (441000 кадров) |
| Размер файла | 3528044 байт |

Порядок каналов: N, E, S, W. Pre-roll ≥ 2 с берётся из кольцевого буфера,
затем поток дополняется до 10 с.

## Телеметрия (пример события)

```json
{
  "event_id": "b15a05aa-273c-493a-b7f5-63c3b4aa8e79",
  "timestamp_utc": "2026-12-09T17:11:51Z",
  "device_id": "capture-host-demo",
  "battery_v": 3.25,
  "temperature_c": 21.0,
  "bird_flag": 1,
  "bird_probability": 0.0,
  "azimuth_geo_deg": 0.0,
  "azimuth_confidence": 0.0,
  "track_id": "",
  "quality_flag": 0
}
```

## Чеклист приёмки прошивки (`doc_v2/roles/02_CTO.md`)

- [x] Параметры спектрограммы прочитаны из `window_config.yaml`.
- [x] Окно анализа 2.5 с, hop инференса 1.0 / 2.0 / 0.5 с по режиму питания.
- [x] Событие сохраняет 10 с, 4 канала, pre-roll из кольцевого буфера.
- [x] В телеметрии есть поля MVP_SPEC §2.1.
- [x] `event_id` — UUID v4, создан на устройстве (host-симуляция).
- [ ] Отчёт размера модели и времени инференса на целевом сценарии.

## Не измерено в этом пакете

- размер модели NN1 (порог ≤ 500 КБ);
- время инференса на окне (порог ≤ 300 мс);
- прогон на ESP32-S3 — после появления платы.

## Как воспроизвести

```text
python contracts/check_window_config.py
python firmware/capture/host/check_contract.py
python firmware/capture/host/run_capture_demo.py
```
