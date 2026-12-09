#ifndef TELEMETRY_H
#define TELEMETRY_H

#include <stdint.h>

/*
 * Поля LoRaWAN-телеметрии из MVP_SPEC.md §2.1.
 * event_id — UUID v4, создаётся на устройстве (см. host/run_capture_demo.py).
 */

#define EVENT_ID_LEN 37 /* "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx\0" */
#define DEVICE_ID_LEN 32
#define TRACK_ID_LEN 32

typedef struct {
    char event_id[EVENT_ID_LEN];
    char timestamp_utc[32];
    char device_id[DEVICE_ID_LEN];
    float battery_v;
    float temperature_c;
    uint8_t bird_flag;
    float bird_probability;
    float azimuth_geo_deg;
    float azimuth_confidence;
    char track_id[TRACK_ID_LEN];
    uint8_t quality_flag;
} TelemetryPacket;

#endif
