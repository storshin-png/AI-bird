# Данные и модели

Скрипты нарезки, спектрограмм и проверки читают окно анализа из `config/window_config.yaml`. Длина фрагмента, sample rate, FFT, hop, оконная функция и представление берутся из этого файла.

Вход и выход задаются аргументами командной строки.

Нарезка открытых архивов остаётся моно: файл не из 4 каналов сводится в один канал. У записи с 4 каналами каналы сохраняются в одном wav. Смешение четырёх каналов в один — только с флагом `--mix-channels`.

Локальное окружение остаётся в `Python/venv/` и в репозиторий не входит.

Зависимости: `requirements.txt`.

Аудиофайлы из `Sound sample/` в репозиторий не коммитятся, пока CEO не закроет лицензии в журнале `doc_v2/IMPLEMENTATION_PLAN.md`.

## Пример

Из корня репозитория. Нарезка пишет `manifest_fragments.csv` в родительскую папку `--output`.

```text
python ml/cut_fragments.py --input data/raw --output data/fragments
python ml/generate_spectrograms.py --input data/fragments --output data/spectrograms --manifest data/manifest_fragments.csv
```

Свести 4 канала в моно перед нарезкой:

```text
python ml/cut_fragments.py --input data/field --output data/fragments --mix-channels
```

## Модель для прошивки

`models/nn1_int8/` — NN1 INT8 для ESP-DL на ESP32-S3: `nn1.espdl`, карточка `MODEL_CARD.md` (вход, нормализация, scale входа и выхода, порог, метрики) и `golden_vectors/` для проверки прошивки. Собирается `ml/quantize_nn1_int8.py` из весов FP32, которые лежат вне git. Пакет `ML-006`. Прогон тестовый: test не полевой, метрика MVP не закрыта.
