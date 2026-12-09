# Направление: расширенный набор для NN1 (Source → ML-004)

Дата: 2026-12-09
Кто выдал: CEO / advisor → руководитель проекта (`project-lead`)
Исполнитель направления: `ml-agent` (через пакет `ML-004`)
Вливает: CEO, GitHub `storshin-png`
Действует до: закрытия `ML-004` и приёмки CEO

## Контекст

- `ML-003` сдан в `main` (#27). Цель test F1 ≥ 0.90 **не достигнута** (test: 1× bird / 541× no_bird → F1 = 0). Бумажный статус `ML-003` закрыт как «сдан, цель не достигнута».
- Лицензии в журнале `IMPLEMENTATION_PLAN.md` §8: Open Source (2026-12-09). Сырое аудио в git не класть.
- Папка `Source/` в `.gitignore`. В PR её не копировать.

## Что лежит в `Source` (уникальные пулы)

| Пул | Метки | Звук / спектр на диске | Решение |
|---|---|---|---|
| **Colab** = `bird_classifier_project` = корневой `fragments` | 500 (316/178/6 unsure), 22.05 кГц | wav есть; уже в `manifest_nn1_merged` как `origin=colab` | **Не считать новым.** Дедуп. Спектры только через `ml/generate_spectrograms.py` → 44.1 |
| **for_review 128** (`manifest_all_44100_128_split.csv`) | 72 bird / 54 no_bird / 2 unsure; сплит без утечки `source_file` | **128/128 wav есть**, 44.1 кГц, 2.5 с | **Новый пул.** Папки `fragments_xc10`, `fragments_nature`, `fragments_new*` — подмножества, не плюсовать отдельно |
| **field L1 817** (`Bird_project/final_dataset.csv`) | 432 bird / 385 no_bird; 40× `field_*`; почти не пересекается с FINAL (кроме `field_002`) | **Нет** `fragment_*.wav` и **нет** `fragment_*.npy` | В обучение **только после** появления wav или спектров, пересчитанных нашим пайплайном |
| `processed_*` / `raw_*` / длинные nature | не окна 2.5 с | есть | Сырьё для нарезки; не дублировать рядом с уже нарезанными окнами |
| `Sound sample/` | нет L1 | 14 файлов | Не брать без разметки |
| Скрипты/`train.csv`/`README` корня `Bird_project` | — | 22 кГц, утечка train↔test | **Не использовать** |

Чужие `.npy` for_review (126 шт.) — к 817 field **не относятся**. Скрипт `make_spectrograms.py` в `Bird_project` считает mel на **22050 Гц** — в NN1 проекта такие спектры не принимать.

## Ярусы данных

1. **Сейчас (звук есть):** Colab bird/no_bird + for_review 126 (unsure → skip). Итого ≈ 620 окон со звуком.
2. **Как появится звук:** +817 `final_dataset` (`origin=field_ls`) — главный рычаг для нормального полевого test.
3. **FINAL 4581:** строки уже в merged; wav на этой машине не найдены → `skip/no_audio` или путь от CEO, не подменять.

## Обязательные правила

- Манифест в формате проекта + колонка `origin`.
- Сплит **по `source_file`**, утечка train↔test = 0.
- Test: полевые `field_*` с **обоими** классами в заметном числе; Colab и XC/nature в test не класть (если нужен полевой DoD).
- Спектры только `ml/generate_spectrograms.py` + `config/window_config.yaml`.
- Обучение только `ml/train_nn1.py`. Цель F1 ≥ 0.90 на заявленном test; без полевого яруса 2 — не закрывать метрику MVP.
- Окно / API / схему БД не менять. NN3 / Open-Set / DOA не трогать.

## Блок для человека (CEO)

Пока нет пути к wav/`npy` контракта для 817 field (и желательно к FINAL-wav) — полевой test и DoD F1 не обещать. CSV с метками без входа модели в датасет не увеличивает обучение.

## Пакет

`doc_v2/packets/ML-004.md` → ветка `ml/nn1-expanded` → исполнитель `ml-agent` → вливает `storshin-png`.
