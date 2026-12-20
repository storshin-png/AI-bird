#include "board_pins.h"
#include "event_merge.h"
#include "log_mel.h"
#include "nn1.h"
#include "nn1_prep.h"
#include "rec_wav.h"
#include "sensor_cfg.h"
#include "sensor_ring.h"
#include "telemetry.h"
#include "window_contract.h"

#include <dirent.h>
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "bootloader_random.h"
#include "driver/i2s_std.h"
#include "driver/sdmmc_host.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include "sdmmc_cmd.h"

static const char *TAG = "sensor";

#define SD_MOUNT "/sdcard"
#define SENSOR_ROOT SD_MOUNT "/sensor"
#define CFG_PATH SD_MOUNT "/sensor.cfg"
/* 2^19 кадров ≈ 11.9 с, 4 МБ PSRAM: pre-roll 2 с + окно 2.5 с + запас на расчёт окна и задержки SD. */
#define RING_FRAMES (1u << 19)
#define READ_FRAMES 256
#define WAV_CHUNK_FRAMES 4096
#define WAV_BYTES ((uint64_t)REC_WAV_HEADER_BYTES + (uint64_t)EVENT_WAV_SAMPLES * REC_FRAME_BYTES)
#define SD_RESERVE_BYTES ((uint64_t)4 * 1024 * 1024)
#define MOUNT_RETRY_MS 5000
#define CSV_SYNC_ROWS 10
/* 2024-01-01: раньше этого часы считаются не выставленными. */
#define CLOCK_VALID_SEC 1704067200

CONTRACT_STATIC_ASSERT(RING_FRAMES - SRING_MAX_PUSH > PRE_ROLL_SAMPLES + WINDOW_SAMPLES + 2 * SAMPLE_RATE,
                       "ring keeps pre-roll, window and 2 s of lag");
CONTRACT_STATIC_ASSERT(READ_FRAMES <= SRING_MAX_PUSH, "capture chunk fits ring guard");

enum { MSG_OPEN = 1, MSG_SEAL = 2 };

typedef struct {
    int kind;
    EventInfo info;
    char timestamp_utc[TIMESTAMP_LEN];
    int64_t uptime_ms;
} EventMsg;

static SensorRing g_ring;
static SensorCfg g_cfg;
static QueueHandle_t g_events;
static uint32_t g_dma_ovf;
static uint8_t g_salt[16];
static char g_dir[48];

static int64_t uptime_ms(void)
{
    return esp_timer_get_time() / 1000;
}

static void *alloc_psram(size_t bytes)
{
    return heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

static void *alloc_fast(size_t bytes)
{
    void *ptr = heap_caps_malloc(bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    return ptr ? ptr : alloc_psram(bytes);
}

static void halt(const char *why)
{
    for (;;) {
        ESP_LOGE(TAG, "датчик остановлен: %s", why);
        vTaskDelay(pdMS_TO_TICKS(60000));
    }
}

static int mount_sd(void)
{
    sdmmc_card_t *card = NULL;
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
    esp_vfs_fat_sdmmc_mount_config_t mount = {
        .format_if_mount_failed = false,
        .max_files = 6,
        .allocation_unit_size = 16 * 1024,
    };
    esp_err_t err;

    host.max_freq_khz = SDMMC_FREQ_DEFAULT;
    slot.clk = GADGET_SD_CLK;
    slot.cmd = GADGET_SD_CMD;
    slot.d0 = GADGET_SD_D0;
    slot.width = 1;
    slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;

    err = esp_vfs_fat_sdmmc_mount(SD_MOUNT, &host, &slot, &mount, &card);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "SD: карта не смонтирована (%s), повтор через %d с", esp_err_to_name(err),
                 MOUNT_RETRY_MS / 1000);
        return -1;
    }
    sdmmc_card_print_info(stdout, card);
    return 0;
}

static uint64_t free_bytes(void)
{
    uint64_t total = 0;
    uint64_t free_b = 0;

    if (esp_vfs_fat_info(SD_MOUNT, &total, &free_b) != ESP_OK) {
        return 0;
    }
    return free_b;
}

static int session_open(void)
{
    DIR *dir;
    struct dirent *entry;
    unsigned long last = 0;

    if (mkdir(SENSOR_ROOT, 0775) != 0 && errno != EEXIST) {
        ESP_LOGE(TAG, "не создать %s: errno %d", SENSOR_ROOT, errno);
        return -1;
    }
    dir = opendir(SENSOR_ROOT);
    if (!dir) {
        return -1;
    }
    while ((entry = readdir(dir)) != NULL) {
        char *end = NULL;
        unsigned long value = strtoul(entry->d_name, &end, 10);
        if (strlen(entry->d_name) == 4 && end && *end == '\0' && value > last) {
            last = value;
        }
    }
    closedir(dir);
    if (last >= 9999) {
        ESP_LOGE(TAG, "в %s уже 9999 сессий", SENSOR_ROOT);
        return -1;
    }
    snprintf(g_dir, sizeof g_dir, "%s/%04lu", SENSOR_ROOT, last + 1);
    if (mkdir(g_dir, 0775) != 0) {
        ESP_LOGE(TAG, "не создать %s: errno %d", g_dir, errno);
        return -1;
    }
    return 0;
}

static void load_cfg_file(void)
{
    FILE *file = fopen(CFG_PATH, "r");
    char text[1024];
    char err[96] = "";
    size_t n;
    int applied;

    if (!file) {
        ESP_LOGI(TAG, "%s нет, настройки из menuconfig", CFG_PATH);
        return;
    }
    n = fread(text, 1, sizeof text - 1, file);
    fclose(file);
    text[n] = '\0';
    applied = sensor_cfg_parse(&g_cfg, text, err, sizeof err);
    if (applied < 0) {
        ESP_LOGE(TAG, "%s не принят (%s), настройки из menuconfig", CFG_PATH, err);
    } else {
        ESP_LOGI(TAG, "%s: применено ключей %d", CFG_PATH, applied);
    }
}

static void wall_clock_at(uint64_t frames_ago, char out[TIMESTAMP_LEN])
{
    struct timeval tv;
    struct tm tm_utc;
    int64_t us;
    time_t sec;

    out[0] = '\0';
    gettimeofday(&tv, NULL);
    if (tv.tv_sec < CLOCK_VALID_SEC) {
        return;
    }
    us = (int64_t)tv.tv_sec * 1000000 + tv.tv_usec - (int64_t)(frames_ago * 1000000u / SAMPLE_RATE);
    sec = (time_t)(us / 1000000);
    gmtime_r(&sec, &tm_utc);
    snprintf(out, TIMESTAMP_LEN, "%04d-%02d-%02dT%02d:%02d:%02d.%03dZ", tm_utc.tm_year + 1900, tm_utc.tm_mon + 1,
             tm_utc.tm_mday, tm_utc.tm_hour, tm_utc.tm_min, tm_utc.tm_sec, (int)((us / 1000) % 1000));
}

static void new_event_id(char out[EVENT_ID_LEN])
{
    uint8_t b[16];
    int64_t now = esp_timer_get_time();
    int i;

    esp_fill_random(b, sizeof b);
    for (i = 0; i < 16; i++) {
        b[i] ^= g_salt[i];
    }
    for (i = 0; i < 8; i++) {
        b[8 + i] ^= (uint8_t)(now >> (8 * i));
    }
    telemetry_uuid4(b, out);
}

/* WAV события из кольца: .tmp -> fsync -> rename. Возвращает биты quality_flag. */
static uint32_t write_event_wav(const EventInfo *ev, int16_t *chunk, char name[WAV_NAME_LEN])
{
    char tmp_path[80];
    char wav_path[80];
    unsigned char header[REC_WAV_HEADER_BYTES];
    uint32_t quality = 0;
    uint64_t pos = ev->start_frame;
    FILE *wav;

    name[0] = '\0';
    if (free_bytes() < WAV_BYTES + SD_RESERVE_BYTES) {
        ESP_LOGE(TAG, "событие %" PRIu32 ": на карте нет места под WAV", ev->index);
        return QF_NO_SPACE | QF_WAV_FAILED;
    }
    snprintf(tmp_path, sizeof tmp_path, "%s/e%06" PRIu32 ".tmp", g_dir, ev->index);
    snprintf(wav_path, sizeof wav_path, "%s/e%06" PRIu32 ".wav", g_dir, ev->index);
    wav = fopen(tmp_path, "wb");
    if (!wav) {
        return QF_WAV_FAILED;
    }
    rec_wav_header(header, (uint32_t)EVENT_WAV_SAMPLES);
    if (fwrite(header, 1, sizeof header, wav) != sizeof header) {
        fclose(wav);
        return QF_WAV_FAILED;
    }
    while (pos < ev->end_frame) {
        uint32_t n = (uint32_t)(ev->end_frame - pos);
        int rc;
        if (n > WAV_CHUNK_FRAMES) {
            n = WAV_CHUNK_FRAMES;
        }
        rc = sring_read(&g_ring, pos, chunk, n);
        if (rc == SRING_NOT_READY) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        if (rc == SRING_LOST) {
            memset(chunk, 0, (size_t)n * REC_FRAME_BYTES);
            quality |= QF_AUDIO_LOST;
        }
        if (fwrite(chunk, REC_FRAME_BYTES, n, wav) != n) {
            fclose(wav);
            return quality | QF_WAV_FAILED;
        }
        pos += n;
    }
    if (fflush(wav) != 0 || fsync(fileno(wav)) != 0) {
        fclose(wav);
        return quality | QF_WAV_FAILED;
    }
    if (fclose(wav) != 0 || rename(tmp_path, wav_path) != 0) {
        return quality | QF_WAV_FAILED;
    }
    snprintf(name, WAV_NAME_LEN, "e%06" PRIu32 ".wav", ev->index);
    if (quality & QF_AUDIO_LOST) {
        ESP_LOGW(TAG, "событие %" PRIu32 ": часть звука уже затёрта в кольце, там нули", ev->index);
    }
    return quality;
}

static void writer_task(void *arg)
{
    char path[64];
    char line[640];
    EventMsg open_msg;
    EventMsg msg;
    EventRecord rec;
    char wav_name[WAV_NAME_LEN] = "";
    uint32_t wav_quality = 0;
    int16_t *chunk = heap_caps_malloc((size_t)WAV_CHUNK_FRAMES * REC_FRAME_BYTES, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    FILE *jsonl;

    (void)arg;
    if (!chunk) {
        chunk = alloc_psram((size_t)WAV_CHUNK_FRAMES * REC_FRAME_BYTES);
    }
    snprintf(path, sizeof path, "%s/events.jsonl", g_dir);
    jsonl = fopen(path, "a");
    if (!chunk || !jsonl) {
        halt("не открыть events.jsonl или нет буфера записи WAV");
    }
    memset(&open_msg, 0, sizeof open_msg);

    for (;;) {
        int n;
        if (xQueueReceive(g_events, &msg, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        if (msg.kind == MSG_OPEN) {
            open_msg = msg;
            ESP_LOGI(TAG, "событие %" PRIu32 ": окно %" PRIu32 ", WAV с кадра %" PRIu64, msg.info.index,
                     msg.info.first_window, msg.info.start_frame);
            wav_quality = write_event_wav(&msg.info, chunk, wav_name);
            continue;
        }
        if (msg.info.index != open_msg.info.index) {
            ESP_LOGE(TAG, "закрытие события %" PRIu32 " без открытия", msg.info.index);
            continue;
        }

        memset(&rec, 0, sizeof rec);
        new_event_id(rec.event_id);
        snprintf(rec.timestamp_utc, sizeof rec.timestamp_utc, "%s", open_msg.timestamp_utc);
        snprintf(rec.device_id, sizeof rec.device_id, "%s", g_cfg.device_id);
        rec.battery_v = NAN;
        rec.temperature_c = NAN;
        rec.bird_flag = 1;
        rec.bird_probability = msg.info.max_probability;
        rec.azimuth_geo_deg = 0.0f;
        rec.azimuth_confidence = 0.0f;
        rec.track_id[0] = '\0';
        rec.quality_flag = wav_quality | QF_NO_POWER_DATA | QF_NO_DOA |
                           (open_msg.timestamp_utc[0] == '\0' ? QF_CLOCK_UNSET : 0u);
        rec.event_index = msg.info.index;
        snprintf(rec.wav, sizeof rec.wav, "%s", wav_name);
        rec.start_sample = msg.info.start_frame;
        rec.trigger_sample = msg.info.trigger_frame;
        rec.first_window = msg.info.first_window;
        rec.last_window = msg.info.last_window;
        rec.bird_windows = msg.info.bird_windows;
        rec.uptime_ms = open_msg.uptime_ms;
        rec.threshold = g_cfg.threshold;
        rec.hop_samples = g_cfg.hop_samples;

        n = telemetry_event_json(&rec, line, sizeof line);
        if (n < 0 || fwrite(line, 1, (size_t)n, jsonl) != (size_t)n || fflush(jsonl) != 0 ||
            fsync(fileno(jsonl)) != 0) {
            ESP_LOGE(TAG, "событие %" PRIu32 ": строка events.jsonl не записана", msg.info.index);
            continue;
        }
        ESP_LOGI(TAG, "событие %" PRIu32 " закрыто: %s, окон птицы %" PRIu32 ", p=%.3f, quality=0x%02" PRIx32,
                 rec.event_index, rec.wav[0] ? rec.wav : "без WAV", rec.bird_windows, (double)rec.bird_probability,
                 rec.quality_flag);
    }
}

static void post_event(int kind, const EventInfo *info, uint64_t total)
{
    EventMsg msg;

    memset(&msg, 0, sizeof msg);
    msg.kind = kind;
    msg.info = *info;
    if (kind == MSG_OPEN) {
        uint64_t ago = total > info->trigger_frame ? total - info->trigger_frame : 0;
        wall_clock_at(ago, msg.timestamp_utc);
        msg.uptime_ms = uptime_ms() - (int64_t)(ago * 1000u / SAMPLE_RATE);
    }
    xQueueSend(g_events, &msg, portMAX_DELAY);
}

static void dsp_task(void *arg)
{
    LogMel *mel = arg;
    float *mono = alloc_psram((size_t)WINDOW_SAMPLES * sizeof(float));
    float *spec = alloc_fast(NN1_INPUT_LEN * sizeof(float));
    int8_t *qin = alloc_fast(NN1_INPUT_LEN);
    const uint64_t hop = g_cfg.hop_samples;
    EventMerge merge;
    EventInfo sealed;
    uint64_t start = 0;
    uint32_t index = 1;
    uint32_t lost_windows = 0;
    uint32_t rows = 0;
    char path[64];
    char line[160];
    FILE *csv;

    if (!mono || !spec || !qin) {
        halt("нет памяти под окно NN1, нужен модуль N8R8 и CONFIG_SPIRAM");
    }
    snprintf(path, sizeof path, "%s/windows.csv", g_dir);
    csv = fopen(path, "w");
    if (!csv) {
        halt("не открыть windows.csv");
    }
    fputs(telemetry_windows_header(), csv);
    event_merge_init(&merge);

    for (;;) {
        WindowRow row;
        int8_t q[NN1_OUTPUT_LEN];
        uint64_t total = sring_total(&g_ring, start);
        uint64_t oldest = sring_oldest(&g_ring, start);
        int64_t t0;
        int64_t t1;
        int64_t t2;
        int flags;
        int n;

        if (total < start + WINDOW_SAMPLES) {
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        if (start < oldest || sring_read_mono(&g_ring, start, mono, WINDOW_SAMPLES) == SRING_LOST) {
            uint64_t behind = sring_oldest(&g_ring, start) - start;
            uint64_t steps = (behind + hop - 1) / hop;
            if (steps == 0) {
                steps = 1;
            }
            start += steps * hop;
            index += (uint32_t)steps;
            lost_windows += (uint32_t)steps;
            ESP_LOGW(TAG, "окна затёрты в кольце: %" PRIu64 ", всего %" PRIu32, steps, lost_windows);
            continue;
        }

        t0 = esp_timer_get_time();
        if (log_mel_compute(mel, mono, WINDOW_SAMPLES, spec) != 0) {
            halt("сбой log-mel");
        }
        nn1_normalize_quantize(spec, NN1_INPUT_LEN, NULL, qin);
        t1 = esp_timer_get_time();
        if (nn1_run(qin, q) != 0) {
            halt("сбой NN1");
        }
        t2 = esp_timer_get_time();

        memset(&row, 0, sizeof row);
        row.window = index;
        row.start_sample = start;
        row.q_no_bird = q[NN1_OUT_NO_BIRD];
        row.q_bird = q[NN1_OUT_BIRD];
        row.probability = nn1_bird_probability(row.q_no_bird, row.q_bird);
        row.bird = (uint8_t)nn1_is_bird(row.q_no_bird, row.q_bird, g_cfg.threshold);

        total = sring_total(&g_ring, start);
        flags = event_merge_step(&merge, index, start, row.bird, row.probability, &sealed);
        if (flags & EVENT_STEP_SEAL) {
            post_event(MSG_SEAL, &sealed, total);
        }
        if (flags & EVENT_STEP_OPEN) {
            post_event(MSG_OPEN, &merge.cur, total);
        }

        row.event_index = (flags & (EVENT_STEP_OPEN | EVENT_STEP_MERGE)) ? merge.cur.index : 0;
        row.spec_ms = (int32_t)((t1 - t0) / 1000);
        row.infer_ms = (int32_t)((t2 - t1) / 1000);
        row.free_heap = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
        row.free_psram = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
        row.lag_frames = (uint32_t)(total - (start + WINDOW_SAMPLES));
        row.lost_windows = lost_windows;
        row.dma_overflows = __atomic_load_n(&g_dma_ovf, __ATOMIC_RELAXED);

        n = telemetry_window_csv(&row, line, sizeof line);
        if (n > 0) {
            fwrite(line, 1, (size_t)n, csv);
            fflush(csv);
            if (++rows % CSV_SYNC_ROWS == 0) {
                fsync(fileno(csv));
            }
        }
        ESP_LOGD(TAG, "окно %" PRIu32 " p=%.3f спектр %d мс, NN1 %d мс", index, (double)row.probability,
                 (int)row.spec_ms, (int)row.infer_ms);
        start += hop;
        index++;
    }
}

static bool IRAM_ATTR on_dma_ovf(i2s_chan_handle_t handle, i2s_event_data_t *event, void *ctx)
{
    (void)handle;
    (void)event;
    (void)ctx;
    __atomic_add_fetch(&g_dma_ovf, 1, __ATOMIC_RELAXED);
    return false;
}

static int start_i2s_pair(i2s_chan_handle_t *ne, i2s_chan_handle_t *sw)
{
    i2s_chan_config_t cfg_ne = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    i2s_chan_config_t cfg_sw = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_SLAVE);
    i2s_std_config_t std_ne = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SAMPLE_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = GADGET_I2S_BCLK,
            .ws = GADGET_I2S_WS,
            .dout = I2S_GPIO_UNUSED,
            .din = GADGET_I2S_DIN_NE,
            .invert_flags = {.mclk_inv = false, .bclk_inv = false, .ws_inv = false},
        },
    };
    i2s_std_config_t std_sw = std_ne;
    i2s_event_callbacks_t cbs = {
        .on_recv = NULL,
        .on_recv_q_ovf = on_dma_ovf,
        .on_sent = NULL,
        .on_send_q_ovf = NULL,
    };

    std_sw.gpio_cfg.din = GADGET_I2S_DIN_SW;
    cfg_ne.dma_desc_num = 16;
    cfg_ne.dma_frame_num = READ_FRAMES;
    cfg_sw.dma_desc_num = 16;
    cfg_sw.dma_frame_num = READ_FRAMES;

    if (i2s_new_channel(&cfg_ne, NULL, ne) != ESP_OK || i2s_new_channel(&cfg_sw, NULL, sw) != ESP_OK) {
        ESP_LOGE(TAG, "I2S: не создать каналы");
        return -1;
    }
    if (i2s_channel_init_std_mode(*ne, &std_ne) != ESP_OK || i2s_channel_init_std_mode(*sw, &std_sw) != ESP_OK) {
        ESP_LOGE(TAG, "I2S: не настроить режим");
        return -1;
    }
    if (i2s_channel_register_event_callback(*ne, &cbs, NULL) != ESP_OK ||
        i2s_channel_register_event_callback(*sw, &cbs, NULL) != ESP_OK) {
        ESP_LOGE(TAG, "I2S: не повесить счётчик переполнений DMA");
        return -1;
    }
    /* Slave первым: он ждёт BCLK/WS мастера, оба канала стартуют на одном такте. */
    if (i2s_channel_enable(*sw) != ESP_OK || i2s_channel_enable(*ne) != ESP_OK) {
        ESP_LOGE(TAG, "I2S: не включить каналы");
        return -1;
    }
    return 0;
}

static void capture_task(void *arg)
{
    i2s_chan_handle_t *pair = arg;
    static int32_t raw_ne[READ_FRAMES * 2];
    static int32_t raw_sw[READ_FRAMES * 2];
    static int16_t frames[READ_FRAMES * AUDIO_CHANNELS];

    for (;;) {
        size_t got_ne = 0;
        size_t got_sw = 0;
        size_t i;

        if (i2s_channel_read(pair[0], raw_ne, sizeof raw_ne, &got_ne, portMAX_DELAY) != ESP_OK ||
            i2s_channel_read(pair[1], raw_sw, sizeof raw_sw, &got_sw, portMAX_DELAY) != ESP_OK ||
            got_ne != sizeof raw_ne || got_sw != sizeof raw_sw) {
            ESP_LOGE(TAG, "I2S: неполное чтение NE=%u SW=%u", (unsigned)got_ne, (unsigned)got_sw);
            continue;
        }
        for (i = 0; i < READ_FRAMES; i++) {
            frames[i * AUDIO_CHANNELS + CH_N] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_E] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_S] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_W] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
        }
        sring_push(&g_ring, frames, READ_FRAMES);
    }
}

static void write_session_info(void)
{
    char path[64];
    FILE *file;

    snprintf(path, sizeof path, "%s/session.txt", g_dir);
    file = fopen(path, "w");
    if (!file) {
        return;
    }
    fprintf(file,
            "device_id=%s\nthreshold=%.3f\nthreshold_mode=%s\nhop_samples=%" PRIu32 "\nwindow_samples=%d\n"
            "pre_roll_samples=%d\nevent_samples=%d\nmodel=nn1_fieldnorm.espdl\ninput_norm=field-norm\n"
            "model_bytes=%u\nring_frames=%u\n",
            g_cfg.device_id, (double)g_cfg.threshold, sensor_cfg_mode_name(g_cfg.threshold_mode), g_cfg.hop_samples,
            WINDOW_SAMPLES, PRE_ROLL_SAMPLES,
            EVENT_WAV_SAMPLES, (unsigned)nn1_model_bytes(), (unsigned)RING_FRAMES);
    fclose(file);
}

static void run_golden_selftest(void)
{
#if CONFIG_SENSOR_GOLDEN_SELFTEST
    char path[64];
    FILE *file;
    int failures;

    snprintf(path, sizeof path, "%s/golden.csv", g_dir);
    file = fopen(path, "w");
    failures = nn1_golden_selftest(file);
    if (file) {
        fclose(file);
    }
    if (failures == 0) {
        ESP_LOGI(TAG, "golden vectors: 20 из 20 совпали");
    } else {
        ESP_LOGE(TAG, "golden vectors: расхождений %d (-1 — сбой прогона)", failures);
    }
#endif
}

void app_main(void)
{
    static i2s_chan_handle_t pair[2];
    LogMel *mel = NULL;
    int16_t *storage;

    bootloader_random_enable();
    esp_fill_random(g_salt, sizeof g_salt);
    bootloader_random_disable();

#if CONFIG_SENSOR_THRESHOLD_MODE_CUSTOM
    const float menu_threshold = (float)CONFIG_SENSOR_THRESHOLD_PERMILLE / 1000.0f;
#else
    const float menu_threshold = NN1_DEFAULT_THRESHOLD;
#endif

    if (sensor_cfg_defaults(&g_cfg, (SensorThresholdMode)CONFIG_SENSOR_THRESHOLD_MODE_ID, menu_threshold,
                            CONFIG_SENSOR_HOP_MS, CONFIG_SENSOR_DEVICE_ID) != 0) {
        halt("неверные настройки в menuconfig");
    }
    while (mount_sd() != 0) {
        vTaskDelay(pdMS_TO_TICKS(MOUNT_RETRY_MS));
    }
    load_cfg_file();
    if (session_open() != 0) {
        halt("нет каталога сессии");
    }
    ESP_LOGI(TAG, "датчик %s: окно %d, шаг %" PRIu32 ", порог %.3f (%s), сессия %s", g_cfg.device_id, WINDOW_SAMPLES,
             g_cfg.hop_samples, (double)g_cfg.threshold, sensor_cfg_mode_name(g_cfg.threshold_mode), g_dir);

    if (nn1_init() != 0) {
        halt("NN1 не загружена");
    }
    write_session_info();
    run_golden_selftest();
    if (log_mel_init(&mel) != 0) {
        halt("не собрать mel-фильтр");
    }
    storage = alloc_psram((size_t)RING_FRAMES * REC_FRAME_BYTES);
    if (!storage || sring_init(&g_ring, storage, RING_FRAMES) != 0) {
        halt("нет PSRAM под кольцо, нужен модуль N8R8 и CONFIG_SPIRAM");
    }
    g_events = xQueueCreate(8, sizeof(EventMsg));
    if (!g_events) {
        halt("нет очереди событий");
    }
    if (xTaskCreatePinnedToCore(writer_task, "writer", 8192, NULL, 6, NULL, 1) != pdPASS ||
        xTaskCreatePinnedToCore(dsp_task, "dsp", 16384, mel, 5, NULL, 0) != pdPASS) {
        halt("не создать задачи");
    }
    if (start_i2s_pair(&pair[0], &pair[1]) != 0) {
        halt("I2S не запущен");
    }
    if (xTaskCreatePinnedToCore(capture_task, "capture", 4096, pair, 10, NULL, 1) != pdPASS) {
        halt("не создать задачу захвата");
    }
    ESP_LOGI(TAG, "захват запущен: 4 канала N,E,S,W, %d Гц, кольцо %u кадров в PSRAM", SAMPLE_RATE,
             (unsigned)RING_FRAMES);
}
