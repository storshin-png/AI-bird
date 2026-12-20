/*
 * Хост-обвязка тех же исходников components/dsp, что идут в прошивку.
 * ESP-IDF и ESP-DL не нужны; NN1 в конвейере заменена готовыми выходами.
 *
 *   sensor_host windows  in.raw hop out_logmel.f32 out_input.i8
 *   sensor_host prep     in_logmel.f32 out_norm.f32 out_input.i8
 *   sensor_host pipeline in.raw q.txt hop threshold out_dir
 *   sensor_host decide   threshold
 *   sensor_host cfg      file
 *
 * in.raw — interleaved int16 N,E,S,W, 44.1 кГц. q.txt — по строке "q_no_bird q_bird" на окно.
 */

#include "event_merge.h"
#include "log_mel.h"
#include "nn1_prep.h"
#include "rec_wav.h"
#include "sensor_cfg.h"
#include "sensor_ring.h"
#include "telemetry.h"
#include "window_contract.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define HOST_RING_FRAMES (1u << 19)
#define HOST_PUSH 256u

static int16_t *read_raw(const char *path, size_t *frames)
{
    FILE *f = fopen(path, "rb");
    long bytes;
    int16_t *pcm;

    if (!f) {
        fprintf(stderr, "не открыть %s\n", path);
        return NULL;
    }
    fseek(f, 0, SEEK_END);
    bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (bytes <= 0 || bytes % REC_FRAME_BYTES != 0) {
        fprintf(stderr, "%s: размер не кратен кадру 4x16 бит\n", path);
        fclose(f);
        return NULL;
    }
    pcm = malloc((size_t)bytes);
    if (!pcm || fread(pcm, 1, (size_t)bytes, f) != (size_t)bytes) {
        free(pcm);
        fclose(f);
        return NULL;
    }
    fclose(f);
    *frames = (size_t)bytes / REC_FRAME_BYTES;
    return pcm;
}

static int cmd_windows(const char *raw, uint32_t hop, const char *out_f32, const char *out_i8)
{
    size_t frames = 0;
    int16_t *pcm = read_raw(raw, &frames);
    int16_t *storage = malloc((size_t)HOST_RING_FRAMES * REC_FRAME_BYTES);
    float *mono = malloc(WINDOW_SAMPLES * sizeof(float));
    float *spec = malloc(NN1_INPUT_LEN * sizeof(float));
    int8_t *qin = malloc(NN1_INPUT_LEN);
    FILE *fs = fopen(out_f32, "wb");
    FILE *fq = fopen(out_i8, "wb");
    SensorRing ring;
    LogMel *mel = NULL;
    size_t pushed = 0;
    uint64_t start = 0;
    int windows = 0;

    if (!pcm || !storage || !mono || !spec || !qin || !fs || !fq || sring_init(&ring, storage, HOST_RING_FRAMES) != 0 ||
        log_mel_init(&mel) != 0) {
        fprintf(stderr, "не подготовить буферы\n");
        return 1;
    }
    while (pushed < frames) {
        size_t n = frames - pushed < HOST_PUSH ? frames - pushed : HOST_PUSH;
        sring_push(&ring, pcm + pushed * AUDIO_CHANNELS, n);
        pushed += n;
        while (sring_total(&ring, start) >= start + WINDOW_SAMPLES) {
            if (sring_read_mono(&ring, start, mono, WINDOW_SAMPLES) != SRING_OK ||
                log_mel_compute(mel, mono, WINDOW_SAMPLES, spec) != 0) {
                fprintf(stderr, "окно start=%llu не посчитано\n", (unsigned long long)start);
                return 1;
            }
            nn1_normalize_quantize(spec, NN1_INPUT_LEN, NULL, qin);
            fwrite(spec, sizeof(float), NN1_INPUT_LEN, fs);
            fwrite(qin, 1, NN1_INPUT_LEN, fq);
            start += hop;
            windows++;
        }
    }
    fclose(fs);
    fclose(fq);
    log_mel_free(mel);
    printf("windows=%d\n", windows);
    return windows > 0 ? 0 : 1;
}

static int cmd_prep(const char *in_f32, const char *out_norm, const char *out_i8)
{
    float *spec = malloc(NN1_INPUT_LEN * sizeof(float));
    float *norm = malloc(NN1_INPUT_LEN * sizeof(float));
    int8_t *qin = malloc(NN1_INPUT_LEN);
    FILE *f = fopen(in_f32, "rb");
    FILE *fn;
    FILE *fq;

    if (!spec || !norm || !qin || !f || fread(spec, sizeof(float), NN1_INPUT_LEN, f) != NN1_INPUT_LEN) {
        fprintf(stderr, "не прочитать %s\n", in_f32);
        return 1;
    }
    fclose(f);
    nn1_normalize_quantize(spec, NN1_INPUT_LEN, norm, qin);
    fn = fopen(out_norm, "wb");
    fq = fopen(out_i8, "wb");
    if (!fn || !fq) {
        return 1;
    }
    fwrite(norm, sizeof(float), NN1_INPUT_LEN, fn);
    fwrite(qin, 1, NN1_INPUT_LEN, fq);
    fclose(fn);
    fclose(fq);
    return 0;
}

static uint32_t g_rng = 0x2545F491u;

static void host_random16(uint8_t out[16])
{
    int i;
    for (i = 0; i < 16; i++) {
        g_rng ^= g_rng << 13;
        g_rng ^= g_rng >> 17;
        g_rng ^= g_rng << 5;
        out[i] = (uint8_t)(g_rng >> 24);
    }
}

typedef struct {
    int pending;
    EventInfo info;
    uint32_t quality;
    char wav[WAV_NAME_LEN];
} HostWav;

static int write_wav(const SensorRing *ring, const char *dir, HostWav *w)
{
    char path[512];
    unsigned char header[REC_WAV_HEADER_BYTES];
    int16_t *chunk = malloc(4096u * REC_FRAME_BYTES);
    uint64_t pos = w->info.start_frame;
    FILE *f;

    snprintf(path, sizeof path, "%s/e%06u.wav", dir, (unsigned)w->info.index);
    f = fopen(path, "wb");
    if (!f || !chunk) {
        return -1;
    }
    rec_wav_header(header, (uint32_t)EVENT_WAV_SAMPLES);
    fwrite(header, 1, sizeof header, f);
    while (pos < w->info.end_frame) {
        uint32_t n = (uint32_t)(w->info.end_frame - pos);
        if (n > 4096u) {
            n = 4096u;
        }
        if (sring_read(ring, pos, chunk, n) != SRING_OK) {
            memset(chunk, 0, (size_t)n * REC_FRAME_BYTES);
            w->quality |= QF_AUDIO_LOST;
        }
        fwrite(chunk, REC_FRAME_BYTES, n, f);
        pos += n;
    }
    fclose(f);
    free(chunk);
    snprintf(w->wav, sizeof w->wav, "e%06u.wav", (unsigned)w->info.index);
    w->pending = 0;
    return 0;
}

static void write_event(FILE *jsonl, const EventInfo *ev, const HostWav *w, float threshold, uint32_t hop)
{
    EventRecord rec;
    uint8_t rnd[16];
    char line[640];
    int n;

    memset(&rec, 0, sizeof rec);
    host_random16(rnd);
    telemetry_uuid4(rnd, rec.event_id);
    snprintf(rec.device_id, sizeof rec.device_id, "host-sim");
    rec.battery_v = NAN;
    rec.temperature_c = NAN;
    rec.bird_flag = 1;
    rec.bird_probability = ev->max_probability;
    rec.azimuth_geo_deg = 0.0f;
    rec.azimuth_confidence = 0.0f;
    rec.quality_flag = w->quality | QF_NO_POWER_DATA | QF_NO_DOA | QF_CLOCK_UNSET;
    rec.event_index = ev->index;
    snprintf(rec.wav, sizeof rec.wav, "%s", w->wav);
    rec.start_sample = ev->start_frame;
    rec.trigger_sample = ev->trigger_frame;
    rec.first_window = ev->first_window;
    rec.last_window = ev->last_window;
    rec.bird_windows = ev->bird_windows;
    rec.uptime_ms = (int64_t)(ev->trigger_frame * 1000u / SAMPLE_RATE);
    rec.threshold = threshold;
    rec.hop_samples = hop;
    n = telemetry_event_json(&rec, line, sizeof line);
    if (n > 0) {
        fwrite(line, 1, (size_t)n, jsonl);
    }
}

static int cmd_pipeline(const char *raw, const char *qpath, uint32_t hop, float threshold, const char *dir)
{
    size_t frames = 0;
    int16_t *pcm = read_raw(raw, &frames);
    int16_t *storage = malloc((size_t)HOST_RING_FRAMES * REC_FRAME_BYTES);
    FILE *fqs = fopen(qpath, "r");
    char path[512];
    FILE *csv;
    FILE *jsonl;
    SensorRing ring;
    EventMerge merge;
    EventInfo sealed;
    HostWav wav;
    size_t pushed = 0;
    uint64_t start = 0;
    uint32_t index = 1;
    int events = 0;

    if (!pcm || !storage || !fqs || sring_init(&ring, storage, HOST_RING_FRAMES) != 0) {
        fprintf(stderr, "не подготовить конвейер\n");
        return 1;
    }
    snprintf(path, sizeof path, "%s/windows.csv", dir);
    csv = fopen(path, "w");
    snprintf(path, sizeof path, "%s/events.jsonl", dir);
    jsonl = fopen(path, "w");
    if (!csv || !jsonl) {
        return 1;
    }
    fputs(telemetry_windows_header(), csv);
    event_merge_init(&merge);
    memset(&wav, 0, sizeof wav);

    while (pushed < frames) {
        size_t n = frames - pushed < HOST_PUSH ? frames - pushed : HOST_PUSH;
        sring_push(&ring, pcm + pushed * AUDIO_CHANNELS, n);
        pushed += n;
        if (wav.pending && sring_total(&ring, wav.info.end_frame) >= wav.info.end_frame) {
            write_wav(&ring, dir, &wav);
        }
        while (sring_total(&ring, start) >= start + WINDOW_SAMPLES) {
            int q0;
            int q1;
            WindowRow row;
            char line[160];
            int flags;

            if (fscanf(fqs, "%d %d", &q0, &q1) != 2) {
                fprintf(stderr, "в %s меньше строк, чем окон\n", qpath);
                return 1;
            }
            memset(&row, 0, sizeof row);
            row.window = index;
            row.start_sample = start;
            row.q_no_bird = (int8_t)q0;
            row.q_bird = (int8_t)q1;
            row.probability = nn1_bird_probability(row.q_no_bird, row.q_bird);
            row.bird = (uint8_t)nn1_is_bird(row.q_no_bird, row.q_bird, threshold);
            flags = event_merge_step(&merge, index, start, row.bird, row.probability, &sealed);
            if (flags & EVENT_STEP_SEAL) {
                if (wav.pending) {
                    write_wav(&ring, dir, &wav);
                }
                write_event(jsonl, &sealed, &wav, threshold, hop);
                events++;
            }
            if (flags & EVENT_STEP_OPEN) {
                memset(&wav, 0, sizeof wav);
                wav.pending = 1;
                wav.info = merge.cur;
            }
            row.event_index = (flags & (EVENT_STEP_OPEN | EVENT_STEP_MERGE)) ? merge.cur.index : 0;
            row.lag_frames = (uint32_t)(sring_total(&ring, start) - (start + WINDOW_SAMPLES));
            if (telemetry_window_csv(&row, line, sizeof line) > 0) {
                fputs(line, csv);
            }
            start += hop;
            index++;
        }
    }
    if (event_merge_flush(&merge, &sealed)) {
        if (wav.pending) {
            write_wav(&ring, dir, &wav);
        }
        write_event(jsonl, &sealed, &wav, threshold, hop);
        events++;
    }
    fclose(csv);
    fclose(jsonl);
    printf("windows=%u events=%d\n", (unsigned)(index - 1), events);
    return 0;
}

static int cmd_decide(float threshold)
{
    int q0;
    int q1;

    for (q0 = -128; q0 <= 127; q0++) {
        for (q1 = -128; q1 <= 127; q1++) {
            printf("%d %d %.6f %d\n", q0, q1, (double)nn1_bird_probability((int8_t)q0, (int8_t)q1),
                   nn1_is_bird((int8_t)q0, (int8_t)q1, threshold));
        }
    }
    return 0;
}

static int cmd_cfg(const char *path)
{
    SensorCfg cfg;
    char text[1024];
    char err[96] = "";
    FILE *f = fopen(path, "rb");
    size_t n;
    int applied;

    if (!f) {
        return 1;
    }
    n = fread(text, 1, sizeof text - 1, f);
    fclose(f);
    text[n] = '\0';
    if (sensor_cfg_defaults(&cfg, SENSOR_THR_DEFAULT, NN1_DEFAULT_THRESHOLD, 1000, "gs-00") != 0) {
        return 1;
    }
    applied = sensor_cfg_parse(&cfg, text, err, sizeof err);
    printf("applied=%d threshold=%.3f hop_samples=%u device_id=%s threshold_mode=%s err=%s\n", applied,
           (double)cfg.threshold, (unsigned)cfg.hop_samples, cfg.device_id, sensor_cfg_mode_name(cfg.threshold_mode),
           err);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 6 && strcmp(argv[1], "windows") == 0) {
        return cmd_windows(argv[2], (uint32_t)strtoul(argv[3], NULL, 10), argv[4], argv[5]);
    }
    if (argc == 5 && strcmp(argv[1], "prep") == 0) {
        return cmd_prep(argv[2], argv[3], argv[4]);
    }
    if (argc == 7 && strcmp(argv[1], "pipeline") == 0) {
        return cmd_pipeline(argv[2], argv[3], (uint32_t)strtoul(argv[4], NULL, 10), (float)atof(argv[5]), argv[6]);
    }
    if (argc == 3 && strcmp(argv[1], "decide") == 0) {
        return cmd_decide((float)atof(argv[2]));
    }
    if (argc == 3 && strcmp(argv[1], "cfg") == 0) {
        return cmd_cfg(argv[2]);
    }
    fprintf(stderr, "использование: см. заголовок sensor_host.c\n");
    return 2;
}
