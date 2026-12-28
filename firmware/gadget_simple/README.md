# Первоначальная прошивка платы gadget-simple (4 микрофона)

Первая из трёх прошивок платы gadget-simple. Вторая — постоянная запись [`../recorder/`](../recorder/README.md), третья — окончательная с распознаванием [`../sensor/`](../sensor/README.md). Обзор всех прошивок: [`../README.md`](../README.md).

Захват четырёх SPH0645LM4H-B на плате `hardware/gadget-simple`, окно 2.5 с, log-mel на SD.

Это не стенд `debug_stand` (один микрофон, SD по SPI). Пины и режим карты совпадают с `hardware/gadget-simple/SCHEMATIC.md`.

## Железо

| Сигнал | GPIO |
|---|---|
| BCLK / WS | 4 / 5 |
| DIN_NE (N+E) | 6 |
| DIN_SW (S+W) | 7 |
| SD CMD / CLK / DAT0 | 11 / 12 / 13 (SDMMC 1 bit) |

SELECT: север и юг на GND, восток и запад на 3V3. I2S0 — master на DIN_NE, I2S1 — slave на DIN_SW, общие BCLK/WS.

Порядок каналов в WAV: **N, E, S, W**.

## Окно

Как `config/window_config.yaml` и `ml/generate_spectrograms.py`:

- 2.5 с, 44.1 кГц, 16 бит;
- шаг нарезки 1.0 с (`CUT_HOP_SAMPLES`);
- FFT 1024, hop 512, Hann, log-mel, 128 полос, 216 кадров.

Тишина не выбрасывается. Радио не включается.

## Файлы на карте

Каталог сессии `/sdcard/gadget/0001`, `0002`, …

| Файл | Содержание |
|---|---|
| `wNNNNNN.wav` | 2.5 с, 4 канала, 16 бит, 44.1 кГц |
| `wNNNNNN_n.lmel` … `_w.lmel` | log-mel по стороне света |
| `windows.csv` | индекс, start_sample, RMS по каналам, время расчёта |

## Сборка

ESP-IDF 5.1+, цель ESP32-S3, модуль **N8R8** (Octal PSRAM).

```text
cd firmware/gadget_simple
idf.py set-target esp32s3
idf.py build flash monitor
```

## Проверка без платы

```text
python firmware/gadget_simple/host/check_contract.py
python firmware/gadget_simple/host/test_store_4ch.py
```

Сверка log-mel с librosa — в `firmware/debug_stand/host/test_log_mel.py` (тот же `log_mel.c`).

RTC, делитель батареи и NN1 в эту версию не входят: только запись четырёх каналов и спектрограмм.
