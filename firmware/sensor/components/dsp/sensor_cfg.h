#ifndef SENSOR_CFG_H
#define SENSOR_CFG_H

#include "telemetry.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Настройки датчика. Значения по умолчанию — из Kconfig (menuconfig),
 * поверх них — необязательный файл sensor.cfg в корне карты:
 *
 *   # комментарий
 *   threshold_mode=default   режим порога: default, field или clip
 *   threshold=0.5            свой порог вероятности птицы, 0 < t < 1; включает режим custom
 *   hop_ms=1000              шаг окна: 1000 базовый, 2000 adaptive, 500 высокая чувствительность
 *   device_id=gs-01          до 31 символа [A-Za-z0-9_.-]
 *
 * Режимы порога по ml/models/nn1_fieldnorm/MODEL_CARD.md, столбец INT8:
 *   default — 0.5, единый порог; режим по умолчанию
 *   field   — 0.41, dual-порог для поля (NES)
 *   clip    — 0.88, dual-порог для клипов и записей типа Source
 * Если в файле есть и threshold_mode, и threshold, действует ключ, который стоит ниже.
 */

typedef enum {
    SENSOR_THR_DEFAULT = 0,
    SENSOR_THR_FIELD = 1,
    SENSOR_THR_CLIP = 2,
    SENSOR_THR_CUSTOM = 3,
} SensorThresholdMode;

typedef struct {
    float threshold;
    SensorThresholdMode threshold_mode;
    uint32_t hop_samples;
    char device_id[DEVICE_ID_LEN];
} SensorCfg;

/* 0 — hop_ms не из трёх режимов window_config.yaml. */
uint32_t sensor_cfg_hop_samples(uint32_t hop_ms);
/* Порог режима default/field/clip; для custom и неизвестного режима — 0.5. */
float sensor_cfg_mode_threshold(SensorThresholdMode mode);
const char *sensor_cfg_mode_name(SensorThresholdMode mode);
/*
 * threshold_mode задаёт режим. SENSOR_THR_CUSTOM берёт threshold как число.
 * Остальные режимы берут порог режима из карточки, аргумент threshold не используется.
 */
int sensor_cfg_defaults(SensorCfg *c, SensorThresholdMode threshold_mode, float threshold, uint32_t hop_ms,
                        const char *device_id);
/* Число применённых ключей или -1; при ошибке *c не меняется, причина в err. */
int sensor_cfg_parse(SensorCfg *c, const char *text, char *err, size_t err_size);

#endif
