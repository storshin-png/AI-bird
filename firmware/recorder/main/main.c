#include "board_pins.h"
#include "rec_ring.h"
#include "rec_split.h"
#include "rec_wav.h"
#include "window_contract.h"

#include <dirent.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "driver/i2s_std.h"
#include "driver/sdmmc_host.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdmmc_cmd.h"

static const char *TAG = "recorder";

#define SD_MOUNT "/sdcard"
#define REC_ROOT SD_MOUNT "/rec"
/* 2^18 кадров ≈ 5.9 с звука, 2 МБ в PSRAM: столько SD может «думать» без потерь. */
#define RING_FRAMES (1u << 18)
#define READ_FRAMES 256
/* 8192 кадра = 64 КБ за один fwrite. */
#define WRITE_CHUNK_FRAMES 8192
#define MOUNT_RETRY_MS 5000

static RecRing g_ring;
static uint32_t g_dma_ovf;
static volatile int g_capture_run = 1;
static char g_dir[48];

static int64_t uptime_ms(void)
{
    return esp_timer_get_time() / 1000;
}

static int mount_sd(void)
{
    sdmmc_card_t *card = NULL;
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
    esp_vfs_fat_sdmmc_mount_config_t mount = {
        .format_if_mount_failed = false,
        .max_files = 4,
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
        ESP_LOGE(
            TAG,
            "SD: карта не смонтирована (%s). Запись НЕ идёт. Проверьте карту (FAT32), повтор через %d с",
            esp_err_to_name(err),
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

    if (mkdir(REC_ROOT, 0775) != 0 && errno != EEXIST) {
        ESP_LOGE(TAG, "не создать %s: errno %d", REC_ROOT, errno);
        return -1;
    }
    dir = opendir(REC_ROOT);
    if (!dir) {
        ESP_LOGE(TAG, "не открыть %s", REC_ROOT);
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
        ESP_LOGE(TAG, "в %s уже 9999 сессий", REC_ROOT);
        return -1;
    }
    snprintf(g_dir, sizeof g_dir, "%s/%04lu", REC_ROOT, last + 1);
    if (mkdir(g_dir, 0775) != 0) {
        ESP_LOGE(TAG, "не создать %s: errno %d", g_dir, errno);
        return -1;
    }
    return 0;
}

static void csv_row(
    FILE *csv,
    uint32_t file,
    uint64_t first,
    uint32_t frames,
    int64_t ms,
    uint64_t free_b,
    const char *event)
{
    if (!csv) {
        return;
    }
    fprintf(
        csv,
        "%" PRIu32 ",%" PRIu64 ",%" PRIu32 ",%" PRId64 ",%" PRIu64 ",%" PRIu32 ",%" PRIu32 ",%s\n",
        file,
        first,
        frames,
        ms,
        free_b,
        __atomic_load_n(&g_dma_ovf, __ATOMIC_RELAXED),
        rec_ring_dropped(&g_ring),
        event);
    fflush(csv);
    fsync(fileno(csv));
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

    while (g_capture_run) {
        size_t got_ne = 0;
        size_t got_sw = 0;
        size_t count;
        size_t i;

        if (i2s_channel_read(pair[0], raw_ne, sizeof raw_ne, &got_ne, portMAX_DELAY) != ESP_OK ||
            i2s_channel_read(pair[1], raw_sw, sizeof raw_sw, &got_sw, portMAX_DELAY) != ESP_OK ||
            got_ne != sizeof raw_ne || got_sw != sizeof raw_sw) {
            ESP_LOGE(TAG, "I2S: неполное чтение NE=%u SW=%u", (unsigned)got_ne, (unsigned)got_sw);
            continue;
        }
        count = READ_FRAMES;
        for (i = 0; i < count; i++) {
            frames[i * AUDIO_CHANNELS + CH_N] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_E] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_S] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            frames[i * AUDIO_CHANNELS + CH_W] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
        }
        rec_ring_push(&g_ring, frames, count);
    }
    i2s_channel_disable(pair[0]);
    i2s_channel_disable(pair[1]);
    ESP_LOGI(TAG, "захват остановлен");
    vTaskDelete(NULL);
}

static const char *abort_file(FILE *wav, const RecSplit *split, FILE *csv, const char *event)
{
    unsigned char header[REC_WAV_HEADER_BYTES];

    /* Недописанный файл остаётся .tmp, но с заголовком под реально записанные кадры. */
    rec_wav_header(header, split->file_frames);
    if (fseek(wav, 0, SEEK_SET) == 0) {
        fwrite(header, 1, sizeof header, wav);
    }
    fflush(wav);
    fsync(fileno(wav));
    fclose(wav);
    csv_row(csv, split->file_index, rec_split_first(split), split->file_frames, uptime_ms(), free_bytes(), event);
    return event;
}

static int close_file(FILE *wav, const char *tmp_path, const char *wav_path)
{
    if (fflush(wav) != 0 || fsync(fileno(wav)) != 0) {
        return -1;
    }
    if (fclose(wav) != 0) {
        return -1;
    }
    return rename(tmp_path, wav_path) == 0 ? 0 : -1;
}

static const char *record(FILE *csv)
{
    RecSplit split;
    FILE *wav = NULL;
    char tmp_path[80];
    char wav_path[80];
    int64_t open_ms = 0;
    uint64_t open_free = 0;

    rec_split_init(&split);
    for (;;) {
        const int16_t *src = NULL;
        size_t avail;
        size_t take;
        uint32_t used;

        if (!wav) {
            unsigned char header[REC_WAV_HEADER_BYTES];
            uint32_t index;

            open_free = free_bytes();
            if (!rec_space_ok(open_free)) {
                csv_row(csv, split.files_opened, split.stream_frames, 0, uptime_ms(), open_free, "stop_no_space");
                return "stop_no_space";
            }
            index = rec_split_open(&split);
            if (rec_wav_name(tmp_path, sizeof tmp_path, g_dir, index, "tmp") != 0 ||
                rec_wav_name(wav_path, sizeof wav_path, g_dir, index, "wav") != 0) {
                return "stop_path";
            }
            wav = fopen(tmp_path, "wb");
            if (!wav) {
                csv_row(csv, index, split.stream_frames, 0, uptime_ms(), open_free, "stop_open_error");
                return "stop_open_error";
            }
            /* Размеры в заголовке сразу под полный файл: закрытый файл не правится повторно. */
            rec_wav_header(header, REC_FILE_FRAMES);
            if (fwrite(header, 1, sizeof header, wav) != sizeof header) {
                return abort_file(wav, &split, csv, "stop_write_error");
            }
            open_ms = uptime_ms();
        }

        used = rec_ring_used(&g_ring);
        if (used < WRITE_CHUNK_FRAMES && used < rec_split_take(&split, WRITE_CHUNK_FRAMES)) {
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        avail = rec_ring_peek(&g_ring, &src);
        if (avail > WRITE_CHUNK_FRAMES) {
            avail = WRITE_CHUNK_FRAMES;
        }
        take = rec_split_take(&split, avail);
        if (fwrite(src, REC_FRAME_BYTES, take, wav) != take) {
            return abort_file(wav, &split, csv, "stop_write_error");
        }
        rec_ring_consume(&g_ring, take);
        rec_split_advance(&split, take);

        if (rec_split_full(&split)) {
            if (close_file(wav, tmp_path, wav_path) != 0) {
                wav = NULL;
                csv_row(csv, split.file_index, rec_split_first(&split), split.file_frames, open_ms, open_free,
                        "stop_close_error");
                return "stop_close_error";
            }
            wav = NULL;
            csv_row(csv, split.file_index, rec_split_first(&split), split.file_frames, open_ms, open_free, "closed");
            ESP_LOGI(
                TAG,
                "r%06" PRIu32 ".wav закрыт: first=%" PRIu64 ", кольцо %" PRIu32 "/%u, DMA ovf %" PRIu32
                ", потеряно кадров %" PRIu32,
                split.file_index,
                rec_split_first(&split),
                rec_ring_used(&g_ring),
                RING_FRAMES,
                __atomic_load_n(&g_dma_ovf, __ATOMIC_RELAXED),
                rec_ring_dropped(&g_ring));
            rec_split_close(&split);
        }
    }
}

static void halt(const char *why)
{
    g_capture_run = 0;
    for (;;) {
        ESP_LOGE(TAG, "запись остановлена: %s. Закрытые файлы целы, перезагрузки не будет", why);
        vTaskDelay(pdMS_TO_TICKS(60000));
    }
}

void app_main(void)
{
    static i2s_chan_handle_t pair[2];
    int16_t *storage;
    FILE *csv;
    char csv_path[64];

    ESP_LOGI(
        TAG,
        "рекордер: 4 канала N,E,S,W, %d Гц, 16 бит, файл %u кадров, SDMMC 1-bit",
        SAMPLE_RATE,
        (unsigned)REC_FILE_FRAMES);

    while (mount_sd() != 0) {
        vTaskDelay(pdMS_TO_TICKS(MOUNT_RETRY_MS));
    }
    if (session_open() != 0) {
        halt("нет каталога сессии");
    }
    snprintf(csv_path, sizeof csv_path, "%s/session.csv", g_dir);
    csv = fopen(csv_path, "w");
    if (!csv) {
        halt("не открыть session.csv");
    }
    fprintf(csv, "file,first_sample,frames,uptime_ms,free_bytes,dma_overflows,ring_drop_frames,event\n");

    storage = heap_caps_malloc((size_t)RING_FRAMES * REC_FRAME_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!storage || rec_ring_init(&g_ring, storage, RING_FRAMES) != 0) {
        csv_row(csv, 0, 0, 0, uptime_ms(), free_bytes(), "stop_no_psram");
        halt("нет PSRAM под кольцо, нужен модуль N8R8 и CONFIG_SPIRAM");
    }
    csv_row(csv, 0, 0, 0, uptime_ms(), free_bytes(), "start");
    ESP_LOGI(TAG, "сессия %s, свободно %" PRIu64 " байт", g_dir, free_bytes());

    if (start_i2s_pair(&pair[0], &pair[1]) != 0) {
        csv_row(csv, 0, 0, 0, uptime_ms(), free_bytes(), "stop_i2s");
        halt("I2S не запущен");
    }
    if (xTaskCreatePinnedToCore(capture_task, "capture", 4096, pair, 10, NULL, 1) != pdPASS) {
        halt("не создать задачу захвата");
    }
    halt(record(csv));
}
