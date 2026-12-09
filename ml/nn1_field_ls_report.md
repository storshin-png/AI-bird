# NN1 ярус 2: field_ls из Bird_practic

Продолжение ML-004 §5. Источник звука: локально `Source/Bird_practic/` (в git не входит). База — `manifest_nn1_expanded.csv`.

## Исследование входа

| | |
|---|---|
| Папка | `Source/Bird_practic/` |
| Манифест | `final_dataset.csv` — **817** строк |
| Метки | bird 432 / no_bird 385 (unsure нет) |
| Wav | `fragments/fragment_*.wav` — **817/817** на месте |
| Длина | 2.5 с, моно |
| Sample rate на диске | **22050** Гц |
| Их spectrograms/ | mel 22 кГц, форма (128, 108) — **отвергнуты** |
| Их train/val/test.csv | не использовались (риск утечки / чужой пайплайн) |

Пересечение `fragment_id` с expanded: **0**. Общий `source_file` только `field_002` (другие окна). Это закрывает блокер яруса 2 из отчёта ML-004.

## Манифест

Файл: `data/fragments/manifest_nn1_field_ls.csv`. Сборка: `ml/build_nn1_field_ls.py`.

| origin | строк | train | val | test | skip |
|---|---:|---:|---:|---:|---:|
| final | 4581 | 2251 | 816 | 0 | 1514 |
| colab | 500 | 403 | 91 | 0 | 6 |
| for_review | 128 | 114 | 12 | 0 | 2 |
| field_ls | 817 | 149 | 245 | 423 | 0 |
| sample_hn | 317 | 0 | 0 | 317 | 0 |
| **всего** | **6343** | **2917** | **1164** | **740** | **1522** |

- `origin=field_ls` для всех 817 с локальным wav.
- Colab и for_review в test не клались.
- Бывший test FINAL (`field_002` / `004` / `008`, почти сплошной no_bird) переведён в train/val, иначе снова ломает F1.
- FINAL без wav по-прежнему `skip`.
- `origin=sample_hn`: hard-negatives из `Source/Sample` (только test, все `no_bird`).

## Сплит

По целому `source_file`. Утечка train↔test / val↔test: **0**.

Полевой test (`field_ls`), источники:

`field_025`, `field_028`, `field_031`, `field_033`, `field_036`, `field_040`, `field_042`, `field_047`, `field_049`, `field_051`.

Полевой test: **184 bird / 239 no_bird**. Плюс Sample HN: **317 no_bird**. Итого test **740** (184 bird / 556 no_bird).

### Sample hard-negatives

Вход: `Source/Sample/`. Нарезка `cut_fragments.py` (окно 2.5 с, hop 2.5 с, mono). Скрипт дописи: `ml/add_sample_hn_test.py`.

Взяты помехи: ручей, ветер, цикады, сверчок, пчёлы, мотоцикл, crackling/forest-noise.  
Не брались: XC-записи птиц, `living-summer-morning-forest` (сомнительная метка), дубликат `forest-stream (1)`, клип короче 2.5 с.

| тип (`fragment_type`) | окон |
|---|---:|
| hn_stream | 117 |
| hn_wind | 93 |
| hn_cicada | 53 |
| hn_forest_noise | 20 |
| hn_bee | 17 |
| hn_cricket | 8 |
| hn_motorcycle | 8 |
| hn_crack | 1 |

## Спектрограммы

Только `ml/generate_spectrograms.py` + `config/window_config.yaml` (44.1 кГц, форма `(128, 216)`).

- final: повторно использованы npy ML-003/004 из `data/work_tmp/spectrograms`
- colab: пересчитаны с wav `data/fragments/colab_labeled_500/wav` (чужие 22 кГц npy не брались)
- for_review: пересчитаны с wav из подпапок `BirdAudioProject_for_review` (чужие mel-npy не брались)
- field_ls: пересчитаны с `Source/Bird_practic/fragments` (resample 22050 → 44100 в librosa)
- sample_hn: пересчитаны с нарезки `data/work_tmp/sample_hn_fragments`

Локально: `data/work_tmp/spectrograms_nn1_field_ls/` (в git не входит). На 4821 окно train/val/test спектры есть; 1522 skip без npy — ожидаемо.

## validate_dataset

Пройдено 6, предупреждение 1 (npy < строк из‑за skip), ошибки 2 (DVC и лицензии — вне зоны). Конфиг окна совпал, test только полевой, баланс no_bird/bird 0.92.

## Обучение

`ml/train_nn1.py`, CPU, 15 эпох, early stop. Лучшая модель по val F1 (эпоха 5).

| | |
|---|---|
| val F1 | 0.960 |
| test F1 (только field) | **0.796** |
| test precision (field) | 0.719 |
| test recall (field) | 0.891 |
| test F1 (field + Sample HN) | **0.606** |
| Sample HN FP rate | **0.407** (129/317) |
| параметры | 134 146 |
| FP32 | 524 КБ |
| оценка INT8 | 131 КБ |

Скрипт пишет `PASS` по своему порогу val F1 ≥ 0.85. Цель MVP **test F1 ≥ 0.90** на полевом test **не достигнута** (0.796). Относительно яруса 1 (test F1 = 0 при 1× bird) полевой test стал осмысленным.

### Отсечение Sample HN текущей моделью (без дообучения)

| тип | n | FP rate |
|---|---:|---:|
| hn_wind | 93 | **0.000** |
| hn_bee | 17 | **0.000** |
| hn_crack | 1 | **0.000** |
| hn_motorcycle | 8 | 0.125 |
| hn_cicada | 53 | 0.434 |
| hn_stream | 117 | 0.658 |
| hn_cricket | 8 | **1.000** |
| hn_forest_noise | 20 | **1.000** |

Ветер и пчёлы отсекаются; ручей/цикады/сверчок/лесной шум — нет. Модель на Sample HN не дообучалась.

Веса локально: `data/work_tmp/nn1_field_ls/nn1_best.pth` (вне git).

## Итог для CEO

1. `Source/Bird_practic` — нужный ярус 2; звук и метки согласованы.
2. Датасет и обучение прогнаны нашим пайплайном; чужие 22 кГц спектры не принимались.
3. `Source/Sample` добавлен в test как `sample_hn` (317 окон): показывает слабое отсечение ручья/цикад/сверчка.
4. DoD F1 ≥ 0.90 ещё не закрыт; следующий рычаг — дообучение на hard-negatives / разметка остальных фрагментов Bird_practic / добор FINAL wav.
