**ML-008 (2026-12-15):** качество ML-007 на NES **не превзойдено** в рамках контракта z-score; см. `ml/nn1_nes_quality_report.md` (лучший z-score NES-test F1 0.514; с нормализацией помощника — 0.721, но ломает Source и контракт входа).

# NN1 + Zenodo NES (ML-007)

Дата: 2026-12-15  
Пакет: `doc_v2/packets/ML-007.md`  
Ветка: `ml/nn1-zenodo-nes`  
Основание: `doc_v2/analysis/drive-20261215-for-project-lead.md`

**Прогон тестовый. Полевой DoD MVP (F1 ≥ 0.90 на наших точках) этим корпусом не закрывается и здесь не заявляется.**

## Attribution (CC BY 4.0)

Álvaro Vega-Hidalgo, Stefan Kahl, Laurel B. Symes, Viviana Ruiz-Gutiérrez, Ingrid Molina-Mora, Fernando Cediel, Luis Sandoval, Holger Klinck.  
*A collection of fully-annotated soundscape recordings from neotropical coffee farms in Colombia and Costa Rica.*  
DOI: https://doi.org/10.5281/zenodo.7525349 · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

Окна `origin=zenodo_nes` нарезаны из 16 часовых FLAC. Метки окон выведены автоматически из экспертных интервалов Raven; исходные авторы метки окон **не подтверждали**. См. также `data/fragments/ATTRIBUTION_zenodo_nes.md`.

## Что собрано

| | |
|---|---|
| Сырьё | `Source/drive-download-20261215T082147Z-1-003/` (вне git) |
| Восстановление | только `fragments-01…06.zip`, SHA-256 по `Project/SHA256SUMS.txt` совпал; raw FLAC и чужие NPY не брались |
| Спектры | только `ml/generate_spectrograms.py` → `data/work_tmp/nn1_zenodo_nes/spec` (вне git) |
| Манифест | `data/fragments/manifest_nn1_zenodo_nes.csv` = ML-005 full + NES |
| Скрипт сборки | `ml/build_nn1_zenodo_nes.py` |
| Обучение | `ml/train_nn1.py` (архитектура и окно без изменений) + эксперимент `ml/train_nn1_nes_select.py` |
| Веса | `data/work_tmp/nn1_zenodo_nes/model/nn1_best.pth` (вне git) |

### Окна по origin × split

| origin | train | val | test | skip |
|---|---:|---:|---:|---:|
| final | 3808 | 673 | 0 | 0 |
| rec72 | 778 | 158 | 146 | 4 |
| bap | 95 | 30 | 0 | 2 |
| sample_hn | 176 | 0 | 121 | 0 |
| zenodo_nes | 6000 | 2000 | 2000 | 64 unsure |
| **итого train/val/test** | **10857** | **2861** | **2267** | |

zenodo_nes: 5000 bird / 5000 no_bird; unsure 64 → skip. Их group-split сохранён. Test-записи NES: `NES_016`, `NES_029`, `NES_030`.

### Утечка по записи

`train∩test = 0`, `val∩test = 0`, `train∩val = 0` (по `source_file` на всём манифесте).

## Метрики (основная модель)

Чекпоинт: early stop по **смешанному** val F1 (эпоха 4, val F1 0.834). Параметры 134 146 (~524 КБ FP32, ~131 КБ INT8 оценка). Порог по умолчанию 0.5.

| Тест | n | P | R | F1 | FP на no_bird |
|---|---:|---:|---:|---:|---:|
| **NES-test** (чужой биом) | 2000 | 0.918 | 0.301 | **0.453** | 27 / 1000 |
| **Source-test** (ML-005 holdout) | 267 | 0.680 | 0.880 | **0.767** | 31 / 192 |
| Source clean-noise | 157 | — | — | — | 9 / 157 |

Сравнение:

| Ориентир | F1 |
|---|---:|
| Помощник на NES-test (их CNN) | ~0.76 |
| ML-005 на Source-test | 0.823 |
| Этот прогон NES-test | 0.453 |
| Этот прогон Source-test | 0.767 |

Порог 0.39 (лучший F1 на NES-val) поднимает NES-test до F1 0.568 (R 0.411), Source-test падает до 0.740. В отчёт по умолчанию — 0.5.

### NES-test по типу окна (@0.5)

| type | n | recall |
|---|---:|---:|
| dense | 400 | 0.445 |
| sparse | 400 | 0.225 |
| truncated | 200 | 0.165 |
| no_bird | 1000 | FP rate 0.027 |

Слабое место то же, что у помощника: sparse и truncated. Плюс сильный разрыв NES-val F1 0.778 ↔ NES-test 0.453 — holdout-записи заметно труднее val.

### Регрессия Source

F1 0.823 → 0.767 (−0.056). Precision просела (больше ложных на `no_bird` внутри записей с птицами и на части шума: 9 FP на clean-noise против 1 в ML-005). Recall на Source почти тот же (0.88).

## Решение по обучению

1. **Основная сдача** — `train_nn1.py` на полном манифесте, early stop по смешанному val. Это даёт лучший NES-test из двух попыток (0.453).
2. Эксперимент `train_nn1_nes_select.py` (веса origin + отбор чекпоинта по NES-val) **не улучшил** NES-test (F1 0.338), зато вернул Source-test ≈ 0.828. В прод-ветку веса этого прогона не кладу; скрипт оставлен для повтора.
3. Смешение с лёгким пулом FINAL тянет границу решения к «уверенной птице» и режет recall на полевом NES-holdout. Для следующего пакета имеет смысл: fine-tune только на NES после Source-претрейна, или отдельная голова/порог под поле — без смены окна и архитектуры.

## Опционально (не сделано / сделано частично)

| Пункт | Статус |
|---|---|
| Донарезка ~17.9k окон с 16 FLAC | **Не делал**: raw-архивы не распаковывал (диск/время). Кандидат в следующий пакет: приоритет no_bird + sparse/truncated только в train/val. |
| 18 недостающих FLAC с Zenodo | **Не качал** (граница пакета / решение CEO по диску). |
| Выборка для орнитолога | **Сделано**: `data/fragments/manifest_l1_nes_ornithologist_candidates.csv` — 300 окон (150 NES-test + 150 truncated). Метки не правил. Пакет `ORN-002` отдельно. |

## Файлы в git

- `ml/build_nn1_zenodo_nes.py`
- `ml/train_nn1_nes_select.py`
- `data/fragments/manifest_nn1_zenodo_nes.csv`
- `data/fragments/ATTRIBUTION_zenodo_nes.md`
- `data/fragments/manifest_l1_nes_ornithologist_candidates.csv`
- `ml/nn1_zenodo_nes_report.md` (этот файл)

Вне diff: WAV, NPY, `.pth`, zip, `Source/`.

## Проверки

```text
python contracts/check_window_config.py
python -m compileall -q ml contracts
```
