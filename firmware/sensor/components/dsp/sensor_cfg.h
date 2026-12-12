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
 *   threshold=0.5      порог вероятности птицы, 0 < t < 1
 *   hop_ms=1000        шаг окна: 1000 базовый, 2000 adaptive, 500 высокая чувствительность
 *   device_id=gs-01    до 31 символа [A-Za-z0-9_.-]
 */

typedef struct {
    float threshold;
    uint32_t hop_samples;
    char device_id[DEVICE_ID_LEN];
} SensorCfg;

/* 0 — hop_ms не из трёх режимов window_config.yaml. */
uint32_t sensor_cfg_hop_samples(uint32_t hop_ms);
int sensor_cfg_defaults(SensorCfg *c, float threshold, uint32_t hop_ms, const char *device_id);
/* Число применённых ключей или -1; при ошибке *c не меняется, причина в err. */
int sensor_cfg_parse(SensorCfg *c, const char *text, char *err, size_t err_size);

#endif
