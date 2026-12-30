# ML-012. Записи BirdStudy: нарезка, очередь разметки и проверка NN1

Дата: 2026-12-30.
Пакет: `ML-012`, ветка `ml/birdstudy-cut`.
Модель: NN1 field-norm ML-011, прогон A, `ml/models/nn1_orn003/`.
Веса FP32: `data/work_tmp/nn1_orn003/run_A/S2_best.pth`, локально, вне git.

Метки окон не ставились. Обучение не проводилось. Вероятность `bird` — подсказка для очереди, не метка.
Полевую метрику MVP и DoD этот отчёт не заявляет. Test NES, Source и отложенные записи практики не менялись.

## Лицензия

В манифесте: `Open Source: решение CEO 2026-12-29, авторы BirdStudy и AIBirds сообщили, что источники записей открытые`.
Брался один комплект: `Source/BirdStudy/BirdVoices/`. Побайтная копия `Source/AIBirds/BirdVoices/` второй раз не нарезалась.
Код, WAV, спектрограммы, split и веса BirdStudy и AIBirds не использовались.

## Отбор записей

В комплекте 55 MP3. В нарезку вошли **44** записи, **672** окон.
Список всех файлов: `data/fragments/birdstudy_recordings.csv`.

### Семь совпадений с rec72

Совпадение подтверждено по звуку: MD5 либо хрома-отпечаток при близкой длительности.

| Файл BirdStudy | Запись rec72 | Метод | Оценка |
|---|---|---|---:|
| `crow-croaks.mp3` | `rec72:crow-croaks` | md5 | 1.0 |
| `dove-sound-pigeon-cooing.mp3` | `rec72:dove-sound-pigeon-cooing` | md5 | 1.0 |
| `ivolga-zvuk-ivolgi.mp3` | `rec72:Ivolga` | chroma | 0.955 |
| `pesnya-zhavoronka.mp3` | `rec72:song-of-the-lark` | chroma | 0.866 |
| `ptitsa-zyablik.mp3` | `rec72:Zjablik` | chroma | 0.923 |
| `rannee-utro-samets-na-vetke.mp3` | `rec72:rannee-utro-samets-na-vetke` | md5 | 1.0 |
| `repeating-melodic-chirping.mp3` | `rec72:repeating-melodic-chirping` | md5 | 1.0 |

`ptitsa-zyablik.mp3` — копия `Zjablik`, которая стоит в test. В train она не добавлялась.

### Повтор ястреба и короткие файлы

- `krik-yastreba-1.mp3` побайтно повторяет `krik-yastreba.mp3` и не нарезался.
- `yastreb-krichit.mp3` включён с общим ключом `birdstudy:krik-yastreba`. Хрома-отпечаток с `krik-yastreba.mp3` дал 0.266: обработка другая, общий ключ взят по пакету. Обе записи стоят в одной части деления.
- Короче 2.5 с, окон нет: `bass-drum-silent-muffled.mp3`, `the-sound-of-a-white-eyed-vireo-singing.mp3`, `zaryanka-malinovka-repolov-robin.mp3`.

Сверка оставшихся записей по звуку с `Sound sample`, практикой Звягинцева, `sample_hn` и `zenodo_nes` дополнительных совпадений не дала.

## Нарезка

Окно 2.5 с, шаг 2.5 с, 44.1 кГц, моно, как в ML-010. Тихие окна сохранены. Хвост короче окна отброшен.
Спектрограммы посчитаны `ml/generate_spectrograms.py` по `config/window_config.yaml`.
Манифест: `data/fragments/manifest_birdstudy.csv`. Колонка `label` пустая. `origin=birdstudy`.
Метка автора BirdStudy, если она была в их учебной разметке, лежит в справочной колонке `author_label` и на нашу сетку окон не переносилась.

Записи ниже 44.1 кГц приведены к 44.1 кГц; полоса выше половины исходной частоты пустая:

- `the-howl-of-a-loon-against-the-background-of-the-murmur-of-water.mp3`: 22050 Гц, 2 окон

## Деление

Деление по целым записям, только train и val: train 36, val 8.
Ключ записи, включая пару ястреба, в две части не попадает. Совпадений с test-записями нет.

## Проверка NN1

Порог по умолчанию 0.5. Для справки также доля при пороге Source-val модели ML-011 (0.55).
Окон, названных птицей при 0.5: 555 из 672 (0.826).

| Запись | Окон | Доля bird @0.5 | Доля bird @0.55 | Средняя p_bird |
|---|---:|---:|---:|---:|
| `afrikanskiygrifaistgluhoyvozglas` | 2 | 0.500 | 0.500 | 0.543 |
| `approaching-and-receding-snipe` | 2 | 1.000 | 1.000 | 0.977 |
| `berkut` | 3 | 0.333 | 0.333 | 0.237 |
| `bird-hummingbird` | 2 | 1.000 | 1.000 | 0.999 |
| `chayki-krichat-nad-shumom-morya` | 24 | 0.625 | 0.625 | 0.551 |
| `chernyy-drozd` | 16 | 1.000 | 1.000 | 0.980 |
| `govoryashchiy-popugay` | 12 | 0.750 | 0.667 | 0.746 |
| `gusi` | 10 | 0.900 | 0.900 | 0.779 |
| `gustoy-bas-sredi-pribrejnyih-trav` | 9 | 0.444 | 0.333 | 0.435 |
| `indyuk` | 11 | 0.818 | 0.818 | 0.845 |
| `kanareyka` | 16 | 0.875 | 0.812 | 0.712 |
| `karkane-vorony` | 14 | 0.643 | 0.643 | 0.586 |
| `keklik-kamennaya-kuropatka` | 3 | 0.000 | 0.000 | 0.257 |
| `khishchnaya-ptitsa` | 15 | 0.933 | 0.933 | 0.939 |
| `korostel` | 11 | 0.727 | 0.727 | 0.723 |
| `krik-lebedya-na-fone-shuma-vody` | 19 | 0.684 | 0.684 | 0.701 |
| `krik-sovy` | 9 | 0.222 | 0.222 | 0.354 |
| `krik-yastreba` | 6 | 0.667 | 0.667 | 0.713 |
| `kriki-zhuravley` | 6 | 0.833 | 0.833 | 0.860 |
| `kryakane-utok` | 19 | 0.474 | 0.474 | 0.438 |
| `kryakane-utok-i-gusey` | 5 | 0.200 | 0.000 | 0.368 |
| `kudakhtane-kuritsy-2` | 12 | 0.250 | 0.167 | 0.377 |
| `kukabarra-gigantskiy-zimorodok` | 5 | 0.000 | 0.000 | 0.062 |
| `kukushka-2` | 3 | 0.000 | 0.000 | 0.099 |
| `kukushka-podorozhnik` | 5 | 0.800 | 0.800 | 0.737 |
| `orel-krichit` | 5 | 1.000 | 1.000 | 0.930 |
| `pavlin-2` | 3 | 1.000 | 1.000 | 0.591 |
| `penie-polevogo-zhavoronka-alauda-arvensis` | 116 | 1.000 | 1.000 | 1.000 |
| `pisk-tsyplyat` | 20 | 0.950 | 0.950 | 0.925 |
| `ptitsa-gaichka-chickadee` | 9 | 1.000 | 1.000 | 0.971 |
| `ptitsa-sekretar-sagittarius-serpentarius` | 3 | 0.000 | 0.000 | 0.376 |
| `ptitsa-soroka` | 8 | 0.625 | 0.625 | 0.597 |
| `ptitsa-yurok` | 8 | 1.000 | 1.000 | 1.000 |
| `serebristye-chayki` | 31 | 0.935 | 0.935 | 0.880 |
| `shchegol` | 26 | 0.962 | 0.962 | 0.902 |
| `solovey-penie-solovya` | 64 | 0.938 | 0.922 | 0.877 |
| `sparrows-chirping-in-the-countryside` | 56 | 1.000 | 1.000 | 0.995 |
| `staya-utok` | 18 | 0.278 | 0.278 | 0.331 |
| `svyashchennaya-mayna` | 3 | 1.000 | 1.000 | 0.996 |
| `the-howl-of-a-loon-against-the-background-of-the-murmur-of-water` | 2 | 1.000 | 1.000 | 0.966 |
| `vorobinyy-yastreb-yastreb-perepelyatnik` | 12 | 1.000 | 1.000 | 0.912 |
| `vorotnichkovyy-sokol` | 8 | 0.375 | 0.375 | 0.456 |
| `yastreb-krichit` | 7 | 1.000 | 1.000 | 0.964 |
| `zvuk-peniya-ptits-rannim-utrom-rassvet` | 34 | 1.000 | 1.000 | 0.898 |

Записи, которые модель почти целиком пропускает (доля bird @0.5 ≤ 0.25): `keklik-kamennaya-kuropatka`, `krik-sovy`, `kryakane-utok-i-gusey`, `kudakhtane-kuritsy-2`, `kukabarra-gigantskiy-zimorodok`, `kukushka-2`, `ptitsa-sekretar-sagittarius-serpentarius`.

## Очередь

`data/annotation/orn_queue_birdstudy.csv`: 672 окон, колонки решения пустые.
Порядок прослушивания: `data/annotation/ORN_QUEUE_BIRDSTUDY.md`.

Исключённые файлы:

- `bass-drum-silent-muffled.mp3`: shorter_than_window
- `crow-croaks.mp3`: duplicate_rec72, rec72:crow-croaks
- `dove-sound-pigeon-cooing.mp3`: duplicate_rec72, rec72:dove-sound-pigeon-cooing
- `ivolga-zvuk-ivolgi.mp3`: duplicate_rec72, rec72:Ivolga
- `krik-yastreba-1.mp3`: byte_duplicate, birdstudy:krik-yastreba
- `pesnya-zhavoronka.mp3`: duplicate_rec72, rec72:song-of-the-lark
- `ptitsa-zyablik.mp3`: duplicate_rec72, rec72:Zjablik
- `rannee-utro-samets-na-vetke.mp3`: duplicate_rec72, rec72:rannee-utro-samets-na-vetke
- `repeating-melodic-chirping.mp3`: duplicate_rec72, rec72:repeating-melodic-chirping
- `the-sound-of-a-white-eyed-vireo-singing.mp3`: shorter_than_window
- `zaryanka-malinovka-repolov-robin.mp3`: shorter_than_window
