# AI-bird

Акустический мониторинг миграции птиц. Рабочая документация — в `doc_v2/`. Рамка MVP заморожена, календарь и журнал решений — в `doc_v2/IMPLEMENTATION_PLAN.md`. Текущее состояние зон, пакетов и прошивок — в [`doc_v2/PROJECT_STATUS.md`](doc_v2/PROJECT_STATUS.md).

Удалённый репозиторий: https://github.com/storshin-png/AI-bird.git

## Каталоги

| Каталог | Что внутри |
|---|---|
| `doc_v2/` | Актуальные спецификации, план, роли, инструкции и ТЗ агентов |
| `doc_v1/` | Предыдущая редакция документов, в работу не берётся |
| `config/` | Единый конфиг окна анализа |
| `contracts/` | Границы между треками и шаблон пакета задачи |
| `firmware/` | Прошивки. Три прошивки платы gadget-simple: первоначальная `gadget_simple/`, постоянная запись `recorder/`, окончательная с распознаванием без радио `sensor/`. Вспомогательные: `capture/`, `debug_stand/`. Описание — [`firmware/README.md`](firmware/README.md) |
| `hardware/` | Схема, корпус, стенд, закупка |
| `ml/` | Нарезка, спектрограммы, обучение |
| `cloud/` | Приём данных, пайплайн, трекинг. Демо Docker: см. пошаговую инструкцию `doc_v2/instructions/STAND_LOCAL.md` и `cloud/README.md` |
| `web/` | Карта и кабинеты (после Backend — тоже в `STAND_LOCAL.md`) |
| `data/` | Правила датасета; сами записи живут локально |

Люди управляют агентами по `doc_v2/COLLABORATION.md` и открывают pull request. В `main` вливает CEO. На каждый запрос GitHub запускает проверку `ci`.

Как вносить изменения: `CONTRIBUTING.md`.

**Локальный демо-стенд у себя:** пошагово — [`doc_v2/instructions/STAND_LOCAL.md`](doc_v2/instructions/STAND_LOCAL.md) (Backend + карта, логин демо).

## Что не коммитится

Виртуальное окружение `Python/venv/`, файлы `.env` и сырое аудио, в том числе из `Sound sample/` и `Source/`. Лицензии источников записаны в журнале `doc_v2/IMPLEMENTATION_PLAN.md` §8: 09.12.2026 приняты источники Open Source.
