# NN1 ярус 2: field_ls из Bird_practic

> F1 0.87 отозван из-за утечки: `field_ls` и `colab` — одни и те же записи. См. `ml/nn1_recording_split_report.md`.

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
| sample_hn | 317 | 196 | 0 | 121 | 0 |
| **всего** | **6343** | **3113** | **1164** | **544** | **1522** |

- `origin=field_ls` для всех 817 с локальным wav.
- Colab и for_review в test не клались.
- Бывший test FINAL (`field_002` / `004` / `008`, почти сплошной no_bird) переведён в train/val, иначе снова ломает F1.
- FINAL без wav по-прежнему `skip`.
- `origin=sample_hn`: hard-negatives из `Source/Sample` — часть в train, holdout в test.

## Сплит

По целому `source_file`. Утечка train↔test / val↔test: **0**.

Полевой test (`field_ls`), источники:

`field_025`, `field_028`, `field_031`, `field_033`, `field_036`, `field_040`, `field_042`, `field_047`, `field_049`, `field_051`.

Полевой test: **184 bird / 239 no_bird**. Sample HN holdout: **121 no_bird**. Итого test **544**.

### Sample hard-negatives

Вход: `Source/Sample/`. Нарезка `cut_fragments.py` (окно 2.5 с, hop 2.5 с, mono). Скрипт: `ml/add_sample_hn_test.py`.

Взяты помехи: ручей, ветер, цикады, сверчок, пчёлы, мотоцикл, crackling/forest-noise.  
Не брались: XC-записи птиц, `living-summer-morning-forest` (сомнительная метка), дубликат `forest-stream (1)`, клип короче 2.5 с.

**Train (196):** `forest-stream-3d-surround-sound`, цикады, сверчок, forest-noise, пчёлы, «мотоцикл не заводится».  
**Test holdout (121):** `forest-stream` (другой файл ручья), ветер, «мотоцикл проезжает», crackling.

| тип | train | test holdout |
|---|---:|---:|
| hn_stream | 97 | 20 |
| hn_wind | 0 | 93 |
| hn_cicada | 53 | 0 |
| hn_forest_noise | 20 | 0 |
| hn_bee | 17 | 0 |
| hn_cricket | 8 | 0 |
| hn_motorcycle | 1 | 7 |
| hn_crack | 0 | 1 |

Отдельного holdout для цикад/сверчка нет (по одному файлу на тип — целиком в train).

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

### v1 — без Sample в train

`ml/train_nn1.py`, CPU, 15 эпох. Веса: `data/work_tmp/nn1_field_ls/nn1_best.pth`.

| | field test | Sample HN (все 317 в test) |
|---|---:|---:|
| F1 | 0.796 | — |
| FP rate на no_bird | 0.268 | **0.407** |

До дообучения: ручей FP 0.66, цикады 0.43, сверчок/forest-noise 1.0; ветер/пчёлы 0.

### v2 — дообучение с Sample HN в train

Тот же скрипт, train 3113 / val 1164 / test 544, 20 эпох, early stop. Лучшая по val F1 (эпоха 10).  
Веса: `data/work_tmp/nn1_field_ls_hn/nn1_best.pth` (вне git).

| | |
|---|---|
| val F1 | **0.971** |
| test F1 (field + HN holdout) | **0.870** |
| test precision | 0.850 |
| test recall | 0.891 |
| field-only F1 | **0.870** |
| field FP rate | 0.121 (29/239) |
| Sample HN holdout FP | **0.000** (0/121) |
| параметры | 134 146 |
| FP32 / INT8 оценка | 524 / 131 КБ |

Holdout по типам после дообучения: stream 0/20, wind 0/93, motorcycle 0/7, crack 0/1.

Скрипт: `PASS` (val F1 ≥ 0.85). Цель MVP **test F1 ≥ 0.90** на полевом test **ещё не достигнута** (0.870).

## Итог для CEO

1. `Source/Bird_practic` + `Source/Sample` подключены нашим пайплайном.
2. Дообучение на 196 Sample HN улучшило полевой F1 **0.80 → 0.87** и обнулило FP на holdout ручей/ветер/мотоцикл.
3. Цикады/сверчок были только в train (нет второго файла для holdout) — обобщение на новые записи этих классов ещё не доказано.
4. DoD F1 ≥ 0.90 не закрыт; следующий рычаг — больше разнородных HN / разметка остальных Bird_practic / FINAL wav.
