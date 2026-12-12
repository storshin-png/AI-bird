#ifndef TELEMETRY_H
#define TELEMETRY_H

#include <stddef.h>
#include <stdint.h>

/*
 * Строка events.jsonl на событие: поля MVP_SPEC.md §2.1 плюс служебные.
 * Неизмеренные числа (NAN) и пустые строки времени пишутся как null.
 * Строка windows.csv на каждое окно NN1.
 */

#define EVENT_ID_LEN 37 /* "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx\0" */
#define DEVICE_ID_LEN 32
#define TRACK_ID_LEN 32
#define TIMESTAMP_LEN 25 /* "2026-12-11T15:54:53.038Z\0" */
#define WAV_NAME_LEN 16

/* quality_flag — битовая маска, 0 — всё в порядке. */
#define QF_CLOCK_UNSET 0x01u   /* часы не выставлены, timestamp_utc = null */
#define QF_AUDIO_LOST 0x02u    /* часть звука события затёрта в кольце, там нули */
#define QF_WAV_FAILED 0x04u    /* WAV не записан или не закрыт */
#define QF_NO_SPACE 0x08u      /* на карте нет места под WAV */
#define QF_NO_POWER_DATA 0x10u /* battery_v и temperature_c не измерены */
#define QF_NO_DOA 0x20u        /* DOA нет: азимут и track_id — заглушки */

typedef struct {
    char event_id[EVENT_ID_LEN];
    char timestamp_utc[TIMESTAMP_LEN];
    char device_id[DEVICE_ID_LEN];
    float battery_v;
    float temperature_c;
    uint8_t bird_flag;
    float bird_probability;
    float azimuth_geo_deg;
    float azimuth_confidence;
    char track_id[TRACK_ID_LEN];
    uint32_t quality_flag;

    uint32_t event_index;
    char wav[WAV_NAME_LEN];
    uint64_t start_sample;
    uint64_t trigger_sample;
    uint32_t first_window;
    uint32_t last_window;
    uint32_t bird_windows;
    int64_t uptime_ms;
    float threshold;
    uint32_t hop_samples;
} EventRecord;

typedef struct {
    uint32_t window;
    uint64_t start_sample;
    int8_t q_no_bird;
    int8_t q_bird;
    float probability;
    uint8_t bird;
    uint32_t event_index; /* 0 — окно вне события */
    int32_t spec_ms;
    int32_t infer_ms;
    uint32_t free_heap;
    uint32_t free_psram;
    uint32_t lag_frames;  /* насколько захват ушёл вперёд конца окна */
    uint32_t lost_windows;
    uint32_t dma_overflows;
} WindowRow;

/* UUID v4 из 16 случайных байт: версия 4, вариант RFC 4122. */
void telemetry_uuid4(const uint8_t random16[16], char out[EVENT_ID_LEN]);
/* Строка JSON с '\n' в конце. Длина без '\0' или -1. */
int telemetry_event_json(const EventRecord *r, char *out, size_t size);
const char *telemetry_windows_header(void);
int telemetry_window_csv(const WindowRow *w, char *out, size_t size);

#endif
