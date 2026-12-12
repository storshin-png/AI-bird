#include "telemetry.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

void telemetry_uuid4(const uint8_t random16[16], char out[EVENT_ID_LEN])
{
    static const char hex[] = "0123456789abcdef";
    uint8_t b[16];
    int i;
    int pos = 0;

    memcpy(b, random16, sizeof b);
    b[6] = (uint8_t)((b[6] & 0x0fu) | 0x40u);
    b[8] = (uint8_t)((b[8] & 0x3fu) | 0x80u);
    for (i = 0; i < 16; i++) {
        if (i == 4 || i == 6 || i == 8 || i == 10) {
            out[pos++] = '-';
        }
        out[pos++] = hex[b[i] >> 4];
        out[pos++] = hex[b[i] & 0x0fu];
    }
    out[pos] = '\0';
}

static void put_number(char *dst, size_t size, float value, int digits)
{
    if (isnan(value) || isinf(value)) {
        snprintf(dst, size, "null");
    } else {
        snprintf(dst, size, "%.*f", digits, (double)value);
    }
}

static void put_string(char *dst, size_t size, const char *value)
{
    size_t pos = 0;

    if (!value || value[0] == '\0') {
        snprintf(dst, size, "null");
        return;
    }
    if (size < 3) {
        dst[0] = '\0';
        return;
    }
    dst[pos++] = '"';
    for (; *value && pos + 2 < size; value++) {
        unsigned char c = (unsigned char)*value;
        if (c == '"' || c == '\\' || c < 0x20) {
            continue;
        }
        dst[pos++] = (char)c;
    }
    dst[pos++] = '"';
    dst[pos] = '\0';
}

int telemetry_event_json(const EventRecord *r, char *out, size_t size)
{
    char ts[TIMESTAMP_LEN + 4];
    char dev[DEVICE_ID_LEN + 4];
    char track[TRACK_ID_LEN + 4];
    char wav[WAV_NAME_LEN + 4];
    char battery[24];
    char temp[24];
    char prob[24];
    char az[24];
    char azc[24];
    char thr[24];
    int n;

    put_string(ts, sizeof ts, r->timestamp_utc);
    put_string(dev, sizeof dev, r->device_id);
    put_string(wav, sizeof wav, r->wav);
    snprintf(track, sizeof track, "\"%s\"", r->track_id);
    put_number(battery, sizeof battery, r->battery_v, 2);
    put_number(temp, sizeof temp, r->temperature_c, 1);
    put_number(prob, sizeof prob, r->bird_probability, 4);
    put_number(az, sizeof az, r->azimuth_geo_deg, 1);
    put_number(azc, sizeof azc, r->azimuth_confidence, 2);
    put_number(thr, sizeof thr, r->threshold, 3);

    n = snprintf(
        out,
        size,
        "{\"event_id\":\"%s\",\"timestamp_utc\":%s,\"device_id\":%s,\"battery_v\":%s,\"temperature_c\":%s,"
        "\"bird_flag\":%u,\"bird_probability\":%s,\"azimuth_geo_deg\":%s,\"azimuth_confidence\":%s,"
        "\"track_id\":%s,\"quality_flag\":%u,"
        "\"event_index\":%u,\"wav\":%s,\"start_sample\":%llu,\"trigger_sample\":%llu,\"first_window\":%u,"
        "\"last_window\":%u,\"bird_windows\":%u,\"uptime_ms\":%lld,\"threshold\":%s,\"hop_samples\":%u}\n",
        r->event_id,
        ts,
        dev,
        battery,
        temp,
        (unsigned)r->bird_flag,
        prob,
        az,
        azc,
        track,
        (unsigned)r->quality_flag,
        (unsigned)r->event_index,
        wav,
        (unsigned long long)r->start_sample,
        (unsigned long long)r->trigger_sample,
        (unsigned)r->first_window,
        (unsigned)r->last_window,
        (unsigned)r->bird_windows,
        (long long)r->uptime_ms,
        thr,
        (unsigned)r->hop_samples);
    return (n > 0 && (size_t)n < size) ? n : -1;
}

const char *telemetry_windows_header(void)
{
    return "window,start_sample,q_no_bird,q_bird,probability,bird,event,spec_ms,infer_ms,free_heap,free_psram,"
           "lag_frames,lost_windows,dma_overflows\n";
}

int telemetry_window_csv(const WindowRow *w, char *out, size_t size)
{
    int n = snprintf(
        out,
        size,
        "%u,%llu,%d,%d,%.4f,%u,%u,%d,%d,%u,%u,%u,%u,%u\n",
        (unsigned)w->window,
        (unsigned long long)w->start_sample,
        (int)w->q_no_bird,
        (int)w->q_bird,
        (double)w->probability,
        (unsigned)w->bird,
        (unsigned)w->event_index,
        (int)w->spec_ms,
        (int)w->infer_ms,
        (unsigned)w->free_heap,
        (unsigned)w->free_psram,
        (unsigned)w->lag_frames,
        (unsigned)w->lost_windows,
        (unsigned)w->dma_overflows);
    return (n > 0 && (size_t)n < size) ? n : -1;
}
