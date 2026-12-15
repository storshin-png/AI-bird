# NN1 field-norm + NES expansion (CEO 2026-12-15)

Ветка: `ml/nn1-nes-fieldnorm`  
Решение CEO: прошивка/CTO не держат контракт z-score; действовать по схеме field-norm + донарезка + Source-якорь.

**DoD полевой MVP не заявляется.** Attribution Zenodo NES CC BY 4.0 — `data/fragments/ATTRIBUTION_zenodo_nes.md`.

## Итог

| Тест | Цель (ориентир) | Результат @0.5 | @ лучший NES-val thr |
|---|---|---:|---:|
| NES-test F1 | ≥ 0.70 (помощник ~0.76) | **0.675** | 0.696 (thr 0.41) |
| NES-test recall | ≥ 0.55 | **0.585** | 0.634 |
| Source-test F1 | ≥ 0.78 (ML-005 0.823) | **0.680** | 0.66 |

Победитель: **S2** (веса `data/work_tmp/nn1_nes_fieldnorm/model/nn1_best.pth`, вне git).  
Нормализация входа: **mean по мел-полосе / 10, clip [−3, 4]** (как у помощника), не z-score окна.

Сравнение с прошлым:

| | NES F1 | NES R | Source F1 |
|---|---:|---:|---:|
| ML-007 (z-score, смесь) | 0.453 | 0.301 | 0.767 |
| ML-008 лучший z-score (D) | 0.514 | 0.361 | 0.692 |
| ML-008 helper-norm NES-only (E) | 0.721 | 0.764 | 0.444 |
| **Этот прогон S2** | **0.675** | **0.585** | **0.680** |

Recall на NES и баланс доменов заметно лучше ML-007/008-z-score; F1 NES чуть ниже «чистого» E, но Source не развален до 0.44.

## Данные

- Манифест: `data/fragments/manifest_nn1_nes_fieldnorm.csv`
- База ML-007 + **+4900** окон с 16 FLAC (ресемпл 32→44.1 кГц): 4000 no_bird + 400 sparse + 500 truncated, **только train** (unused sparse/truncated на val-записях мало; test-записи не нарезались)
- Утечка `source_file` train↔test = 0
- Спектры: `ml/generate_spectrograms.py`
- Скрипты: `ml/build_nn1_nes_fieldnorm.py`, `ml/train_nn1_fieldnorm.py`

### NES-test recall по типу (@0.5, S2)

| dense | sparse | truncated |
|---:|---:|---:|
| 0.685 | 0.535 | 0.485 |

(раньше ~0.45 / 0.23 / 0.17)

## Протокол обучения

1. **S1:** Source (final ≤ 22% train) под field-norm, init ML-005, early stop Source-val  
2. **S2:** fine-tune NES (+extra), lr 2e-4, upweight sparse/truncated, early stop NES-val → **победитель**  
3. **S3:** смесь 1:1 NES:Source без final — Source 0.767, NES 0.564 — хуже по NES, не взят  
4. **S4 (перебаланс):** 3:1 NES:Source с S2 — Source **0.789**, NES **0.496** — отклонён (ломает полевой recall)

## Аудит орнитолога

Очередь без изменений: `data/fragments/manifest_l1_nes_ornithologist_candidates.csv` (300 окон). WAV: `data/work_tmp/nn1_nes_fieldnorm/wav/` (и прежний `nn1_zenodo_nes/wav`).

## Что осталось узким местом

Одновременно ≥0.70 NES F1 и ≥0.78 Source на одном чекпоинте не взяли. Рычаги дальше: больше разнообразия записей (18 FLAC Zenodo), ORN-правки меток, или отдельный порог/голова под домен — уже продуктовое решение.

## Проверки

```text
python contracts/check_window_config.py
python -m compileall -q ml contracts
```
