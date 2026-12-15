# Очередь ORN: выборочный аудит окон Zenodo NES

Источник: `data/fragments/manifest_l1_nes_ornithologist_candidates.csv` (300 окон).
WAV (локально): `data/work_tmp/nn1_nes_fieldnorm/wav/<fragment_id>`  
(если нет — `data/work_tmp/nn1_zenodo_nes/wav/`).

## Зачем

Метки окон выведены автоматически из интервалов Raven; авторы корпуса окна не подтверждали.
Нужна выборочная проверка L1: `bird` / `no_bird`, для bird — `dense` / `sparse` / `truncated`.

## Состав

| queue_pool | n | смысл |
|---|---:|---|
| nes_test | 150 | holdout NES (75 bird + 75 no_bird) |
| truncated_non_test | 150 | truncated из train/val |

## Куда писать решения

Скопировать CSV в `data/annotation/nes_l1_audit.csv` и заполнить колонки:
`label_orn`, `fragment_type_orn`, `comment` (пустые = не слушали).

Не менять исходный `manifest_l1_nes_ornithologist_candidates.csv`.
Виды неотропики в список 50 не добавлять.
