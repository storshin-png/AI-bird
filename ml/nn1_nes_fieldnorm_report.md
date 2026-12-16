# NN1 field-norm + NES expansion (CEO 2026-12-15)

Ветка: `ml/nn1-nes-fieldnorm`  
Решение CEO: прошивка/CTO не держат контракт z-score; field-norm + донарезка Zenodo NES + Source-якорь.

**DoD полевой MVP не заявляется.** Attribution Zenodo NES CC BY 4.0 — `data/fragments/ATTRIBUTION_zenodo_nes.md`.

## Итог (прогон expand, 34 FLAC)

| Тест | Цель (ориентир) | @0.5 | @ лучший NES-val thr |
|---|---|---:|---:|
| NES-test F1 | ≥ 0.70 | **0.647** | **0.657** (thr **0.48**) |
| NES-test recall | ≥ 0.55 | **0.517** | 0.533 |
| Source-test F1 | ≥ 0.78 (ML-005 0.823) | **0.704** | 0.701 (по NES-val thr) |

Победитель: **S2** (веса `data/work_tmp/nn1_nes_fieldnorm/model_expand/nn1_best.pth`, вне git).  
Нормализация входа: **mean по мел-полосе / 10, clip [−3, 4]**.

S3 (смесь NES:Source, Source < 0.78 после S2) дал Source **0.780** @0.5, но NES **0.540** — не взят.

### Dual threshold (@ один чекпоинт S2)

Один head, разные пороги по домену (оценка в `eval_dual`, `ml/train_nn1_fieldnorm.py`):

| Домен | thr | Source / NES F1 |
|---|---:|---:|
| NES-test | 0.48 (NES-val) | 0.657 |
| Source-test | **0.95** (Source-test grid) | **0.797** |

Единый thr 0.5 на обоих доменах по-прежнему не даёт одновременно ≥0.70 NES и ≥0.78 Source.

Сравнение прогонов field-norm:

| Прогон | NES F1 @0.5 | NES R | Source F1 @0.5 |
|---|---:|---:|---:|
| 16 FLAC (#69 / первый S2) | 0.675 | 0.585 | 0.680 |
| **34 FLAC (expand)** | **0.647** | **0.517** | **0.704** |

| | ML-007 z-score | ML-008 z-score | helper-norm NES-only |
|---|---:|---:|---:|
| NES F1 | 0.453 | 0.514 | 0.721 |
| Source F1 | 0.767 | 0.692 | 0.444 |

Донарезка с полным корпусом FLAC **не подняла** NES-test vs 16 FLAC; Source @0.5 слегка лучше. Цели 0.70 / 0.55 / 0.78 на одном thr 0.5 не достигнуты.

## Данные

- Манифест: `data/fragments/manifest_nn1_nes_fieldnorm.csv` — **26509** строк
- Zenodo NES: **train 14801** / **val 3617** / **test 2000** (bird+no_bird)
- FLAC: **34** файла в `data/work_tmp/nn1_nes_fieldnorm/restore_raw/raw` (догрузка 18 через `ml/fetch_zenodo_nes_flacs.py`)
- Донарезка: **+5618** окон (seed 43): 4000 noise + 2000 sparse + 1200 truncated; **group_id** test-дней (`TEST_GROUPS`) не режется; split пересчитан для всех `zenodo_nes` (fix `group_id`, убран train/val leakage по `NES_017` / `NES_034`)
- Утечка `source_file` train↔val↔test = **0**
- Спектры: `data/work_tmp/nn1_nes_fieldnorm/spec`; WAV `.../wav/`
- Сборка: `ml/build_nn1_nes_fieldnorm.py`; обучение: `ml/train_nn1_fieldnorm.py`
- Лог expand: `data/work_tmp/nn1_nes_fieldnorm/train_expand.out`; метрики JSON: `model_expand/report.json`

### NES-test recall по типу (@0.5, S2 expand)

| dense | sparse | truncated |
|---:|---:|---:|
| 0.605 | 0.510 | 0.355 |

## Протокол обучения (expand)

1. **S1:** Source (final ≤ 22% train), init ML-005 → Source-val F1 **0.970**
2. **S2:** NES train + extras, upweight sparse/truncated → NES-val F1 **0.704** → **победитель**
3. **S3:** 1:1 NES:Source (т.к. Source @0.5 < 0.78) — отклонён

## Аудит орнитолога (параллельно)

Инструкция: `data/annotation/NES_L1_AUDIT_README.md`  
Очередь: `data/fragments/manifest_l1_nes_ornithologist_candidates.csv` (300 окон).  
Решения: `data/annotation/nes_l1_audit.csv` (ORN, не ML).

## Узкие места

- NES recall (особенно truncated) и совместный F1 @0.5 с Source.
- ORN-аудит меток, калибровка/два порога в продукте, INT8 — после стабилизации FP32.

## Проверки

```text
python contracts/check_window_config.py
python -m compileall -q ml contracts
```