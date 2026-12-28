# Окончательная прошивка датчика с распознаванием NN1 INT8, без радиоканала

Третья из трёх прошивок платы gadget-simple. Первая — первоначальная [`../gadget_simple/`](../gadget_simple/README.md), вторая — постоянная запись [`../recorder/`](../recorder/README.md). Обзор всех прошивок: [`../README.md`](../README.md).

Пакет `CTO-003`, ветка `firmware/sensor`; пакет `CTO-004`, ветка `firmware/sensor-fieldnorm`: вход NN1 переведён на field-norm по модели ML-009. Плата `hardware/gadget-simple`, модуль ESP32-S3 N8R8 (8 МБ flash, 8 МБ Octal PSRAM). Пины и SDMMC 1-bit — как в `../gadget_simple/`.

Платы в этих пакетах не было: проверена только хост-часть (ниже). Время log-mel и инференса, размер прошивки, пик памяти и выходы на устройстве не измерялись, `REPORT.md` нет.

## Что делает

1. Захват 4 каналов N, E, S, W, 44.1 кГц, 16 бит (две линии I2S, как в `../recorder/`). Кольцо 2^19 кадров ≈ 11.9 с в PSRAM (4 МБ): pre-roll 2 с + окно 2.5 с + запас на расчёт и задержки карты.
2. Окно 2.5 с, шаг 1.0 с; 2.0 с и 0.5 с — настройкой. Моно = (N + E + S + W) / 4, log-mel как `ml/generate_spectrograms.py`, затем field-norm и квантование в int8 по `ml/models/nn1_fieldnorm/MODEL_CARD.md`:

   ```text
   mu[m]  = (1 / 216) · Σ_t s[m, t]          среднее по времени внутри каждой мел-полосы m
   x[m,t] = clip((s[m, t] − mu[m]) / 10, −3, 4)
   q      = clamp(floor(x / 0.03125 + 0.5), −128, 127)
   ```

   z-score всего окна в пути к модели не используется.
3. NN1 через ESP-DL 3.1.5. Библиотека лежит в `components/esp-dl/`, её зависимость `esp_new_jpeg` 0.6.1 — в `components/esp_new_jpeg/`. Сборка берёт обе из каталога проекта и не скачивает их из реестра компонентов. При старте прошивка сверяет вход и выход модели с карточкой: int8, 128×216 и 2 элемента, экспоненты −5 и −5 (scale 0.03125 у входа и у выхода). При расхождении датчик останавливается.
4. Окно «птица», если `(q[1] − q[0]) · 0.03125 > ln(t / (1 − t))`. При t = 0.5 это `q[1] > q[0]`. Вероятность `p = 1 / (1 + exp(−(q[1] − q[0]) · 0.03125))`.
5. Событие — WAV 10 с, 4 канала. Начало — начало первого окна «птица» минус 2 с, но не раньше конца прошлого события. Окна «птица», начавшиеся внутри открытого события, вливаются в него, а не дают новый файл. Запись WAV: `.tmp` → `fsync` → переименование в `.wav`, перед записью — проверка места.
6. На каждое событие — строка в `events.jsonl`, на каждое окно — строка в `windows.csv`. Радио не включается.

Задачи: захват (ядро 1, приоритет 10), окно + NN1 (ядро 0, 5), запись событий (ядро 1, 6). Кольцо — один писатель и независимые читатели по абсолютному номеру кадра. Если окно или звук события успели затереться, это видно в `lost_windows` и `quality_flag`.

### Где модель

`nn1_fieldnorm.espdl` вшивается во flash в составе приложения (rodata, выравнивание 16 байт через `target_add_aligned_binary_data` из ESP-DL). `components/nn1/CMakeLists.txt` берёт файл из `components/nn1/model/nn1_fieldnorm.espdl`. Это побайтовая копия `ml/models/nn1_fieldnorm/nn1_fieldnorm.espdl`, рядом лежат карточка и golden vectors. Отдельный раздел не понадобился: модель 151 840 байт (148.3 КБ), раздел приложения 4 МБ (`partitions.csv`), всё прошивается одним `idf.py flash`.

## Настройки

`idf.py menuconfig` → «AI-bird sensor»: `device_id`, шаг окна, режим порога, прогон golden vectors при старте.

Режим порога по карточке `ml/models/nn1_fieldnorm/MODEL_CARD.md`. Прошивка принимает решение по INT8-выходу, поэтому режимы поля и клипа используют пороги столбца INT8:

| Режим | Порог | Когда |
|---|---:|---|
| `default` | 0.5 | единый порог, **значение по умолчанию** |
| `field` | 0.41 | dual, поле (NES); в карточке для FP32 — 0.39 |
| `clip` | 0.88 | dual, клип (Source); в карточке для FP32 — 0.85 |
| свой порог | задаётся в тысячных | например 390 = 0.39 или 850 = 0.85, пороги FP32 из карточки |

Поверх них — необязательный `sensor.cfg` в корне карты:

```text
threshold_mode=default   # default, field или clip
threshold=0.5            # свой порог, 0 < t < 1; включает режим «свой порог»
hop_ms=1000              # 1000, 2000 или 500
device_id=gs-01
```

Если в файле есть и `threshold_mode`, и `threshold`, действует ключ, который стоит ниже. Если в файле есть ошибка, он не применяется целиком, и об этом пишется в лог. Действующие порог и режим записываются в `session.txt`.

## Файлы на карте

Каталог сессии `/sdcard/sensor/NNNN/`, новый при каждом включении:

| Файл | Что |
|---|---|
| `eNNNNNN.wav` | событие: 441 000 кадров, 4 канала N,E,S,W, 16 бит, 44.1 кГц |
| `events.jsonl` | строка на событие: поля `MVP_SPEC.md` §2.1 и служебные |
| `windows.csv` | строка на окно NN1 |
| `session.txt` | действующие настройки, режим порога, модель `nn1_fieldnorm.espdl` и её размер |
| `golden.csv` | только при включённой самопроверке: выходы ESP-DL на 20 golden vectors |

`events.jsonl`: `event_id` (UUID v4), `timestamp_utc`, `device_id`, `battery_v`, `temperature_c`, `bird_flag`, `bird_probability` (максимум NN1 по окнам события), `azimuth_geo_deg`, `azimuth_confidence`, `track_id`, `quality_flag`. Служебные поля: `event_index`, `wav`, `start_sample`, `trigger_sample`, `first_window`, `last_window`, `bird_windows`, `uptime_ms`, `threshold`, `hop_samples`.

Пока DOA нет: `azimuth_geo_deg = 0`, `azimuth_confidence = 0`, `track_id = ""`. Батарея и температура не измеряются (делитель VBAT в схеме не описан), поэтому `battery_v` и `temperature_c` равны `null`. RTC не читается: пока часы не выставлены, `timestamp_utc = null`, время события — `uptime_ms`.

`quality_flag` — битовая маска, 0 — всё в порядке:

| Бит | Значение |
|---|---|
| `0x01` | часы не выставлены |
| `0x02` | часть звука события затёрта в кольце, там нули |
| `0x04` | WAV не записан или не закрыт |
| `0x08` | на карте нет места под WAV |
| `0x10` | батарея и температура не измерены |
| `0x20` | DOA нет, азимут и `track_id` — заглушки |

`windows.csv`: `window, start_sample, q_no_bird, q_bird, probability, bird, event, spec_ms, infer_ms, free_heap, free_psram, lag_frames, lost_windows, dma_overflows`. `spec_ms` — среднее каналов + log-mel + field-norm + квантование, `infer_ms` — `Model::run`. `free_heap` — внутренняя RAM, `free_psram` — PSRAM, в байтах.

## Сборка

В каталоге `firmware/sensor` уже лежат библиотеки и модель, нужные для сборки:

| Что | Где |
|---|---|
| ESP-DL 3.1.5, лицензия MIT | `components/esp-dl/` |
| esp_new_jpeg 0.6.1, зависимость ESP-DL, лицензия Espressif MIT | `components/esp_new_jpeg/` |
| Модель `nn1_fieldnorm.espdl`, карточка, golden vectors | `components/nn1/model/` |

Для сборки на компьютере нужен установленный ESP-IDF ≥ 5.3. Сам ESP-IDF в поставку проекта не входит.

ESP-IDF ≥ 5.3:

```text
cd firmware/sensor
idf.py set-target esp32s3
idf.py build flash monitor
```

В этом пакете `idf.py` не запускался: на машине агента ESP-IDF нет.

## Проверка без платы

Нужны numpy, librosa, pandas, tqdm (как для `ml/`) и C-компилятор хоста: gcc, clang или tcc.

```text
python contracts/check_window_config.py
python firmware/sensor/host/check_contract.py
python firmware/sensor/host/test_log_mel.py
python firmware/sensor/host/test_nn1_input.py
python firmware/sensor/host/test_pipeline.py
```

| Скрипт | Что проверяет |
|---|---|
| `check_contract.py` | `window_contract.h` = `window_config.yaml`; пины = `gadget_simple`; SHA-256 и размер `nn1_fieldnorm.espdl` = карточка; экспоненты, scale, field-norm, пороги и индекс `bird` = карточка; режимы порога в menuconfig и `sensor.cfg`; 20 golden vectors field-norm в C-порядке; копия модели в `components/nn1/model/` совпадает с `ml/models/nn1_fieldnorm/`; локальные библиотеки `esp-dl` и `esp_new_jpeg` на месте |
| `test_log_mel.py` | C-код через кольцо и среднее 4 каналов против `wav_to_log_mel(..., mix_channels=True)` на синтетическом сигнале; число окон при шаге 1.0, 2.0 и 0.5 с |
| `test_nn1_input.py` | field-norm и квантование C на `NN_logmel` из `ml/models/nn1_fieldnorm/golden_vectors/` дают `NN_input_norm` и `NN_input_int8` побайтно; вероятность и порог — по формуле карточки со scale 0.03125, включая dual-пороги 0.41 и 0.88. Golden vectors `ml/models/nn1_int8/` с z-score не используются |
| `test_pipeline.py` | кольцо → окна → склейка → WAV с pre-roll → `events.jsonl` и `windows.csv`; выходы NN1 подставлены. Плюс разбор `sensor.cfg`, включая `threshold_mode` |

ESP-DL на хосте не собирается, поэтому выходы модели на golden vectors проверяются только на плате: `CONFIG_SENSOR_GOLDEN_SELFTEST=y` пишет `golden.csv`. Допуск по карточке — 1 младший разряд, решение `q[1] > q[0]` должно совпасть во всех 20 окнах.

## Открыто до платы

- Время log-mel и инференса на окно, медиана и максимум, порог ≤ 300 мс (колонки `spec_ms`, `infer_ms`).
- Размер прошивки во flash, пик RAM и PSRAM.
- Выходы ESP-DL на 20 golden vectors на устройстве (`golden.csv`).
- Прогон не меньше часа: окна, события, `lost_windows`, `dma_overflows`.
- Сборка `idf.py build` и версия ESP-DL в `dependencies.lock`.
