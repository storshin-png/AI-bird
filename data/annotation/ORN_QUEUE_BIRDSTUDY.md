# Очередь разметки окон BirdStudy

Пакет: `ML-012`. Разметка этой очереди: `ORN-004`.
Файл очереди: `data/annotation/orn_queue_birdstudy.csv`.
Сборка: `python ml/build_birdstudy.py --source-root <корень с Source/>`.

Колонки решения орнитолога `label_orn`, `fragment_type_orn`, `species_orn` и `comment` оставлены пустыми.
Имя файла и метки автора BirdStudy меткой окна не являются. Вероятность NN1 в `source_label` — подсказка, не метка.

## Состав

В очереди **672 окон** всех нарезанных записей BirdStudy. Отдельных шумовых записей в наборе нет: паузы внутри записей птиц после прослушивания должны получить `no_bird`.

Формат колонок тот же, что у `data/annotation/orn_queue_all.csv`.

## Порядок прослушивания

Окна в CSV уже стоят в порядке прослушивания.

1. Сначала окна, где NN1 при пороге 0.5 отвечает `no_bird`: имя записи ожидает птицу, модель с этим расходится. Таких окон сейчас 117.
2. Среди них и следом — записи, которые модель почти целиком пропускает, и записи из списка пакета: коростель, сова, сорока, утки, бекас, беркут.
3. Затем остальные окна новых записей.

Записи с долей окон `bird` не выше 0.25 при пороге 0.5: `keklik-kamennaya-kuropatka`, `krik-sovy`, `kryakane-utok-i-gusey`, `kudakhtane-kuritsy-2`, `kukabarra-gigantskiy-zimorodok`, `kukushka-2`, `ptitsa-sekretar-sagittarius-serpentarius`.

## Где лежит аудио

Колонка `audio_path` указывает путь от корня репозитория. Аудио в git не входит.
Нарезка: `data/work_tmp/birdstudy/wav/`. Исходные MP3: `Source/BirdStudy/BirdVoices/`.

Инструкция L1: `data/annotation/L1_INSTRUCTION.md`.
