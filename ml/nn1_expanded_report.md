# Расширенный манифест NN1 (ярус 1)

Пакет ML-004. База — `manifest_nn1_merged.csv` (ML-003). Добавлен пул `for_review` (128 окон). Colab из `Source` не дублировался.

## Манифест

Файл: `data/fragments/manifest_nn1_expanded.csv`. Сырое аудио и `Source/` в репозиторий не входят.

| origin | строк | train | val | test | skip |
|---|---:|---:|---:|---:|---:|
| final | 4581 | 2067 | 451 | 549 | 1514 |
| colab | 500 | 403 | 91 | 0 | 6 |
| for_review | 128 | 114 | 12 | 0 | 2 |
| **всего** | **5209** | **2584** | **554** | **549** | **1522** |

- `skip` у final: нет локальных wav (в основном `*_v2` и `field_009`–`field_013`) + unsure.
- `skip` у colab/for_review: только `unsure`.
- Ярус 2 (`final_dataset.csv`, 817 field L1): wav/`npy` контракта нет → `origin=field_ls` не добавлялся.

Дедуп: пересечение `fragment_id` / `source_file` for_review с merged = 0. Папки `fragments_xc10` / `fragments_nature` / `fragments_new*` не плюсовались отдельно — взяты 128 строк из `manifest_all_44100_128_split.csv`. Чужие mel-npy и скрипты 22 кГц не использовались.

## Сплит

По целому `source_file`. Утечка train↔test: **0**. Colab и for_review в test нет. Test только `field_002`, `field_004`, `field_008`.

В test: **1 bird / 548 no_bird**. Полевой DoD (оба класса в заметном числе) **не закрыт**. Без яруса 2 со звуком цель F1 ≥ 0.90 на полевом test **не заявляется**.

## Спектрограммы

`ml/generate_spectrograms.py` + `config/window_config.yaml`. Для final/colab повторно использованы локальные спектры ML-003 того же пайплайна; for_review пересчитан заново (126 bird/no_bird). Форма `(128, 216)`. В git не входят → `validate_dataset` видит 3687 npy на 5209 строк.

## validate_dataset

Пройдено 6, предупреждение 1 (npy < строк из‑за skip), ошибки 2 (DVC и лицензии — вне пакета). Конфиг окна совпал, test только полевой, длина 2.5 с, баланс no_bird/bird 0.92.

## Обучение

`ml/train_nn1.py`, 27 эпох, early stop. Лучшая модель по val F1.

| | |
|---|---|
| val F1 | 0.956 |
| test F1 | 0.000 |
| test precision | 0.000 |
| test recall | 0.000 |
| test accuracy | 0.996 |
| параметры | 134 146 |
| FP32 | 524 КБ |
| оценка INT8 | 131 КБ |

Accuracy на test высокая из‑за почти сплошного `no_bird`. Метрика MVP F1 ≥ 0.90 на полевом test **не закрыта**.

Веса локально (`nn1_best.pth` вне git).

## Блокеры для яруса 2 / DoD

1. Путь к wav (или контрактным npy) для 817 строк `Source/Bird_project/final_dataset.csv`.
2. Wav для 1514 строк final без звука (`*_v2`, `field_009+`), если их нужно вернуть в обучение.
3. После появления звука: `origin=field_ls`, пересчёт спектров, новый сплит с полевым test обоих классов, переобучение.
