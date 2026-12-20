#include "sensor_cfg.h"

#include "nn1_prep.h"
#include "window_contract.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

uint32_t sensor_cfg_hop_samples(uint32_t hop_ms)
{
    switch (hop_ms) {
    case 1000:
        return HOP_INFERENCE_BASE_SAMPLES;
    case 2000:
        return HOP_INFERENCE_ADAPTIVE_SAMPLES;
    case 500:
        return HOP_INFERENCE_HIGH_SAMPLES;
    default:
        return 0;
    }
}

float sensor_cfg_mode_threshold(SensorThresholdMode mode)
{
    switch (mode) {
    case SENSOR_THR_FIELD:
        return NN1_FIELD_THRESHOLD;
    case SENSOR_THR_CLIP:
        return NN1_CLIP_THRESHOLD;
    default:
        return NN1_DEFAULT_THRESHOLD;
    }
}

const char *sensor_cfg_mode_name(SensorThresholdMode mode)
{
    switch (mode) {
    case SENSOR_THR_DEFAULT:
        return "default";
    case SENSOR_THR_FIELD:
        return "field";
    case SENSOR_THR_CLIP:
        return "clip";
    case SENSOR_THR_CUSTOM:
        return "custom";
    default:
        return "unknown";
    }
}

static int device_id_ok(const char *id)
{
    size_t n = strlen(id);
    size_t i;

    if (n == 0 || n >= DEVICE_ID_LEN) {
        return 0;
    }
    for (i = 0; i < n; i++) {
        char c = id[i];
        int ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' ||
                 c == '-' || c == '.';
        if (!ok) {
            return 0;
        }
    }
    return 1;
}

int sensor_cfg_defaults(SensorCfg *c, SensorThresholdMode threshold_mode, float threshold, uint32_t hop_ms,
                        const char *device_id)
{
    uint32_t hop = sensor_cfg_hop_samples(hop_ms);

    if (!c || hop == 0 || !device_id || !device_id_ok(device_id)) {
        return -1;
    }
    if (threshold_mode < SENSOR_THR_DEFAULT || threshold_mode > SENSOR_THR_CUSTOM) {
        return -1;
    }
    if (threshold_mode == SENSOR_THR_CUSTOM) {
        if (!(threshold > 0.0f && threshold < 1.0f)) {
            return -1;
        }
        c->threshold = threshold;
    } else {
        c->threshold = sensor_cfg_mode_threshold(threshold_mode);
    }
    c->threshold_mode = threshold_mode;
    c->hop_samples = hop;
    snprintf(c->device_id, sizeof c->device_id, "%s", device_id);
    return 0;
}

static void trim(char *s)
{
    size_t n = strlen(s);
    size_t start = 0;

    while (n > 0 && (s[n - 1] == ' ' || s[n - 1] == '\t' || s[n - 1] == '\r')) {
        s[--n] = '\0';
    }
    while (s[start] == ' ' || s[start] == '\t') {
        start++;
    }
    if (start > 0) {
        memmove(s, s + start, n - start + 1);
    }
}

static int parse_mode(const char *value, SensorThresholdMode *mode)
{
    if (strcmp(value, "default") == 0) {
        *mode = SENSOR_THR_DEFAULT;
    } else if (strcmp(value, "field") == 0) {
        *mode = SENSOR_THR_FIELD;
    } else if (strcmp(value, "clip") == 0) {
        *mode = SENSOR_THR_CLIP;
    } else {
        return -1;
    }
    return 0;
}

int sensor_cfg_parse(SensorCfg *c, const char *text, char *err, size_t err_size)
{
    SensorCfg next;
    int applied = 0;
    int line_no = 0;
    const char *p = text;

    if (!c || !text) {
        return -1;
    }
    next = *c;
    while (*p) {
        char line[96];
        size_t len = strcspn(p, "\n");
        char *eq;
        char *hash;
        char *key;
        char *value;

        line_no++;
        if (len >= sizeof line) {
            snprintf(err, err_size, "строка %d длиннее %u символов", line_no, (unsigned)(sizeof line - 1));
            return -1;
        }
        memcpy(line, p, len);
        line[len] = '\0';
        p += len;
        if (*p == '\n') {
            p++;
        }
        hash = strchr(line, '#');
        if (hash) {
            *hash = '\0';
        }
        trim(line);
        if (line[0] == '\0') {
            continue;
        }
        eq = strchr(line, '=');
        if (!eq) {
            snprintf(err, err_size, "строка %d: нет '='", line_no);
            return -1;
        }
        *eq = '\0';
        key = line;
        value = eq + 1;
        trim(key);
        trim(value);

        if (strcmp(key, "threshold") == 0) {
            char *end = NULL;
            float t = (float)strtod(value, &end);
            if (!end || *end != '\0' || !(t > 0.0f && t < 1.0f)) {
                snprintf(err, err_size, "строка %d: threshold должен быть в (0; 1)", line_no);
                return -1;
            }
            next.threshold = t;
            next.threshold_mode = SENSOR_THR_CUSTOM;
        } else if (strcmp(key, "threshold_mode") == 0) {
            SensorThresholdMode mode;
            if (parse_mode(value, &mode) != 0) {
                snprintf(err, err_size, "строка %d: threshold_mode только default, field или clip", line_no);
                return -1;
            }
            next.threshold_mode = mode;
            next.threshold = sensor_cfg_mode_threshold(mode);
        } else if (strcmp(key, "hop_ms") == 0) {
            char *end = NULL;
            unsigned long ms = strtoul(value, &end, 10);
            uint32_t hop = (end && *end == '\0') ? sensor_cfg_hop_samples((uint32_t)ms) : 0;
            if (hop == 0) {
                snprintf(err, err_size, "строка %d: hop_ms только 1000, 2000 или 500", line_no);
                return -1;
            }
            next.hop_samples = hop;
        } else if (strcmp(key, "device_id") == 0) {
            if (!device_id_ok(value)) {
                snprintf(err, err_size, "строка %d: device_id 1..31 символ [A-Za-z0-9_.-]", line_no);
                return -1;
            }
            snprintf(next.device_id, sizeof next.device_id, "%s", value);
        } else {
            snprintf(err, err_size, "строка %d: неизвестный ключ %.24s", line_no, key);
            return -1;
        }
        applied++;
    }
    *c = next;
    return applied;
}
