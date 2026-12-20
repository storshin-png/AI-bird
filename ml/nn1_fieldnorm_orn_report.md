# ML-009. NN1 field-norm + метки ORN + карточка модели для прошивки

Ветка: `ml/nn1-fieldnorm-orn`
Пакет: `doc_v2/packets/ML-009.md`
Основание: ML-008 (#68), field-norm expand (#69), аудит ORN (#70).

**DoD полевого MVP не заявляется.** Test не полевой. Архитектура `NN1_DS_CNN` и `config/window_config.yaml` не менялись.

## Итог

| | S2 expand #69 | ML-009, S2 на метках ORN |
|---|---:|---:|
| NES-test F1 @0.5, метки ORN | 0.642 | 0.602 |
| NES-test F1 @ dual (порог NES-val), метки ORN | 0.652 (thr 0.48) | **0.678** (thr 0.39) |
| NES-test F1 @0.5, исходные метки Raven | 0.647 | 0.609 |
| NES-test F1 @ dual, исходные метки Raven | 0.657 (thr 0.48) | 0.685 (thr 0.39) |
| Source-test F1 @0.5 | 0.704 | **0.752** |
| Source-test F1 @ dual (порог Source) | **0.797** (thr 0.95) | 0.776 (thr 0.85) |

Ориентиры пакета: NES F1 ≥ 0.70 при выбранном NES-пороге и Source F1 ≥ 0.78 при своём пороге. Оба не достигнуты: NES 0.678, Source 0.776. После меток ORN NES-test при пороге 0.5 ниже, чем у #69; при dual-пороге NES выше на 0.026. Source при 0.5 выше на 0.048, при dual-пороге Source ниже на 0.021.

Модель для выгрузки: S2 из полного протокола S1→S2 на манифесте с метками ORN. Веса `data/work_tmp/nn1_fieldnorm_orn/model/S2_best.pth` лежат локально, вне git.

## 1. Манифест с метками ORN

- Исходный манифест: `data/fragments/manifest_nn1_nes_fieldnorm.csv` (26509 строк), оставлен без изменений.
- Новый манифест: `data/fragments/manifest_nn1_nes_fieldnorm_orn.csv` (26509 строк).
- Сборка: `python ml/build_nn1_fieldnorm_orn.py`.
- Решения ORN: `data/annotation/nes_l1_audit.csv`, 300 окон.

| | n |
|---|---:|
| Окон аудита | 300 |
| `label_orn` заполнен, решение ORN перенесено | 271 |
| `label_orn` пустой, окно не изменено и не размечалось | 29 |
| **ORN поставил `no_bird` вместо `bird`** | **15** (train 13, test 2) |
| **ORN поставил `bird` вместо `no_bird`** | **22** (все в test) |
| Метка `label` совпала с ORN | 234 |
| Изменён `fragment_type` | 156 |
| из них при метке `bird` у обоих | 119 |
| из них `no_bird` → `bird`, тип был пустым | 22 |
| из них `bird` → `no_bird`, тип стал пустым | 15 |

Для `no_bird` ORN оставляет `fragment_type_orn` пустым, поэтому в манифесте у таких окон `fragment_type` пустой, как у остальных `no_bird` Zenodo NES. Колонка `split` не менялась.

| NES, split | bird до | no_bird до | bird после | no_bird после |
|---|---:|---:|---:|---:|
| train | 4993 | 9908 | 4980 | 9921 |
| val | 1525 | 2092 | 1525 | 2092 |
| test | 1000 | 1000 | 1020 | 980 |

NES-test записи остаются только в test. Пересечение `source_file` Zenodo NES между train, val и test равно 0.

## 2. Переобучение field-norm

Протокол как S1→S2 из #69, скрипт `ml/train_nn1_fieldnorm.py`:

```text
python ml/train_nn1_fieldnorm.py --manifest data/fragments/manifest_nn1_nes_fieldnorm_orn.csv --spectro data/work_tmp/nn1_nes_fieldnorm/spec --output data/work_tmp/nn1_fieldnorm_orn/model --init data/work_tmp/nn1_full/model/nn1_best.pth --seed 42
```

1. **S1:** Source (`final` ≤ 22% train), старт от весов ML-005. Лучший Source-val F1 0.948.
2. **S2:** NES train с метками ORN, повышенный вес sparse/truncated. Лучший NES-val F1 0.712 на эпохе 2.
3. Скрипт дополнительно запускает S3 (смесь NES:Source), потому что Source @0.5 < 0.78. S3 дал NES-test F1 0.495 @0.5 и не взят. Победитель по правилу скрипта и по протоколу пакета — **S2**.

Нормализация входа: `x = clip((s − mean по мел-полосе по времени) / 10, −3, 4)`.

Лог: `data/work_tmp/nn1_fieldnorm_orn/train.out`; метрики: `data/work_tmp/nn1_fieldnorm_orn/model/report.json` (локально).

### До и после ORN-меток, одни и те же test

Обе модели прогнаны скриптом `ml/eval_nn1_fieldnorm_orn.py` на одних окнах: NES-test 2000 окон, Source-test 267 окон. NES-test показан и по меткам ORN, и по исходным меткам Raven.

| Модель | Метки NES-test | Порог | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|
| S2 expand #69 | ORN | 0.5 | 0.868 | 0.509 | 0.642 |
| S2 expand #69 | ORN | 0.48 | 0.860 | 0.525 | 0.652 |
| S2 expand #69 | Raven | 0.5 | 0.865 | 0.517 | 0.647 |
| S2 expand #69 | Raven | 0.48 | 0.857 | 0.533 | 0.657 |
| ML-009 S2, ORN | ORN | 0.5 | 0.879 | 0.458 | 0.602 |
| ML-009 S2, ORN | ORN | 0.39 | 0.837 | 0.570 | 0.678 |
| ML-009 S2, ORN | Raven | 0.5 | 0.878 | 0.466 | 0.609 |
| ML-009 S2, ORN | Raven | 0.39 | 0.836 | 0.580 | 0.685 |

| Модель | Source-test, порог | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| S2 expand #69 | 0.5 | 0.570 | 0.920 | 0.704 |
| S2 expand #69 | 0.48 (порог NES) | 0.566 | 0.920 | 0.701 |
| S2 expand #69 | 0.95 (dual, Source) | 0.782 | 0.813 | 0.797 |
| ML-009 S2, ORN | 0.5 | 0.689 | 0.827 | 0.752 |
| ML-009 S2, ORN | 0.39 (порог NES) | 0.663 | 0.893 | 0.761 |
| ML-009 S2, ORN | 0.85 (dual, Source) | 0.792 | 0.760 | 0.776 |

Ложные срабатывания на чистом шуме Source-test (157 окон): #69 — 30 при 0.5 и 5 при пороге 0.95; ML-009 — 8 при 0.5 и 3 при пороге 0.85.

NES-val F1 @0.5: #69 — 0.704, ML-009 — 0.712.

### Dual threshold

Один чекпоинт, разные пороги по домену, как в #69:

| Модель | Домен | Порог | Как выбран | F1 |
|---|---|---:|---|---:|
| S2 expand #69 | NES-test | 0.48 | лучший F1 на NES-val | 0.657 (Raven), 0.652 (ORN) |
| S2 expand #69 | Source-test | 0.95 | сетка на Source-test | 0.797 |
| ML-009 S2 | NES-test | **0.39** | лучший F1 на NES-val | 0.678 (ORN), 0.685 (Raven) |
| ML-009 S2 | Source-test | **0.85** | сетка на Source-test | 0.776 |

Порог Source выбран на Source-test, поэтому его F1 — оценка сверху. Порог, выбранный на Source-val (`final`, `rec72`, `bap`), у ML-009 равен 0.54 и даёт на Source-test F1 0.752; у #69 — 0.53 и F1 0.708.

### NES-test recall по типу (@0.5, метки ORN)

| Модель | dense | sparse | truncated | доля ложных на no_bird |
|---|---:|---:|---:|---:|
| S2 expand #69 | 0.601 | 0.491 | 0.365 | 0.081 |
| ML-009 S2, ORN | 0.563 | 0.419 | 0.335 | 0.065 |
| ML-009 S2, ORN @0.39 | 0.673 | 0.535 | 0.442 | 0.115 |

### Разброс между прогонами

Скрипт обучения не фиксирует генераторы случайных чисел. S1 на тех же Source-данных дал Source-val F1 0.948, в #69 — 0.970. Чтобы отделить влияние меток от случайности, сделан контрольный прогон S2 с одинаковым seed 42 и общим стартом от `model_expand/S1_best.pth` из #69:

| Контроль S2 от S1 #69, seed 42 | NES-test F1 @0.5, ORN | NES-test F1 @ dual | Source F1 @0.5 | Source F1 @ dual |
|---|---:|---:|---:|---:|
| метки Raven | 0.692 | 0.694 (thr 0.49) | 0.735 | 0.788 (thr 0.78) |
| метки ORN | 0.639 | 0.648 (thr 0.49) | 0.715 | 0.832 (thr 0.95) |

Разброс между повторными прогонами одного протокола сопоставим с разницей от замены меток. Замена 37 меток и 156 типов из 14901 окон NES train заметного роста NES-test не дала. На этих данных NES F1 около 0.65–0.69 при dual-пороге выглядит потолком field-norm с текущим объёмом проверенных меток. В контроле с метками ORN S2 остановился на первой эпохе.

## 3. Выгрузка для CTO

Каталог `ml/models/nn1_fieldnorm/`:

| Файл | Что |
|---|---|
| `MODEL_CARD.md` | вход field-norm с формулой, пороги, метрики FP32 и INT8 на NES/Source, квантование |
| `nn1_fieldnorm.espdl` | INT8 для ESP-DL, esp32s3, 151 840 байт, SHA-256 `de5410337217386c64c4a11b3c4c64739ea125ad6b1cb8b4d837b4d1794b96c6` |
| `golden_vectors/` | 20 окон test: log-mel, вход после field-norm, вход INT8, выход INT8; `index.csv` |

INT8 собран `ml/quantize_nn1_fieldnorm_int8.py` тем же способом, что ML-006: esp-ppq 1.3.16, калибровка percentile на 400 окнах train/val, без test.

| INT8 | Порог | F1 |
|---|---:|---:|
| NES-test, метки ORN | 0.5 | 0.616 |
| NES-test, метки ORN | 0.41 (NES-val INT8) | 0.670 |
| Source-test | 0.5 | 0.728 |
| Source-test | 0.88 (dual) | 0.757 |

Разница INT8 − FP32 при 0.5: NES +0.014, Source −0.023. Решения совпадают на 96.95% окон NES-test и 96.63% окон Source-test.

Scale выхода INT8 — 0.03125; в ML-006 было 0.0625. Scale входа — 0.03125.

Контракт z-score из `ml/models/nn1_int8/MODEL_CARD.md` помечен устаревшим для новой выгрузки.

### Что отдать CTO для CTO-004

- Модель: `ml/models/nn1_fieldnorm/nn1_fieldnorm.espdl`.
- Предобработка: log-mel как раньше, затем `x[m,t] = clip((s[m,t] − mean_t s[m,t]) / 10, −3, 4)`, затем квантование с scale 0.03125.
- Порог по умолчанию 0.5. Dual: поле (NES) 0.39, клип (Source) 0.85 для FP32; для INT8 0.41 и 0.88. Порог — настройка.
- Эталон для хост-тестов: `ml/models/nn1_fieldnorm/golden_vectors/`.

Веса FP32 `.pth`, спектры, аудио и `Source/` в diff не входят. INT8 `.espdl` и golden vectors хранятся в git так же, как выгрузка ML-006.

## Что осталось открытым

- Ориентиры NES F1 ≥ 0.70 и Source F1 ≥ 0.78 не достигнуты.
- 29 окон NES-test с пустым `label_orn` и 15 сомнительных truncated ждут проверки в наушниках; их метки оставлены исходными.
- Аудит ORN покрывает 300 окон из примерно 20 тысяч окон NES, поэтому влияние исправленных меток на обучение ограничено.
- Порог Source для dual подобран на Source-test.

## Проверки

```text
python contracts/check_window_config.py
python -m compileall -q ml contracts
```
