#include "board_pins.h"
#include "log_mel.h"
#include "slice.h"
#include "store.h"
#include "window_contract.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "driver/i2s_std.h"
#include "driver/sdmmc_host.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "sdmmc_cmd.h"

static const char *TAG = "gadget4";

static const size_t RING_SAMPLES = (size_t)WINDOW_SAMPLES + (size_t)CUT_HOP_SAMPLES * 4;

static void *alloc_buffer(size_t bytes)
{
    void *ptr = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!ptr) {
        ptr = heap_caps_malloc(bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    }
    return ptr;
}

static int mount_sd(void)
{
    sdmmc_card_t *card = NULL;
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
    esp_vfs_fat_sdmmc_mount_config_t mount = {
        .format_if_mount_failed = false,
        .max_files = 8,
        .allocation_unit_size = 16 * 1024,
    };
    esp_err_t err;

    host.max_freq_khz = SDMMC_FREQ_DEFAULT;
    slot.clk = GADGET_SD_CLK;
    slot.cmd = GADGET_SD_CMD;
    slot.d0 = GADGET_SD_D0;
    slot.width = 1;
    slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;

    err = esp_vfs_fat_sdmmc_mount("/sdcard", &host, &slot, &mount, &card);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "карта не смонтирована: %s", esp_err_to_name(err));
        return -1;
    }
    sdmmc_card_print_info(stdout, card);
    return 0;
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
    esp_err_t err;

    std_sw.gpio_cfg.din = GADGET_I2S_DIN_SW;
    cfg_ne.dma_desc_num = 8;
    cfg_ne.dma_frame_num = 256;
    cfg_sw.dma_desc_num = 8;
    cfg_sw.dma_frame_num = 256;

    err = i2s_new_channel(&cfg_ne, NULL, ne);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S NE: %s", esp_err_to_name(err));
        return -1;
    }
    err = i2s_new_channel(&cfg_sw, NULL, sw);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S SW: %s", esp_err_to_name(err));
        return -1;
    }
    err = i2s_channel_init_std_mode(*ne, &std_ne);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S NE mode: %s", esp_err_to_name(err));
        return -1;
    }
    err = i2s_channel_init_std_mode(*sw, &std_sw);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S SW mode: %s", esp_err_to_name(err));
        return -1;
    }
    err = i2s_channel_enable(*ne);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S NE enable: %s", esp_err_to_name(err));
        return -1;
    }
    err = i2s_channel_enable(*sw);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S SW enable: %s", esp_err_to_name(err));
        return -1;
    }
    return 0;
}

static void skip_overwritten(const AudioRing *ring, uint64_t *start)
{
    size_t capacity = ring_capacity(ring);
    uint64_t total = ring_total(ring);
    uint64_t oldest;
    uint64_t behind;
    uint64_t steps;

    if (total < capacity) {
        return;
    }
    oldest = total - capacity;
    if (*start >= oldest) {
        return;
    }
    behind = oldest - *start;
    steps = (behind + (uint64_t)CUT_HOP_SAMPLES - 1) / (uint64_t)CUT_HOP_SAMPLES;
    *start += steps * (uint64_t)CUT_HOP_SAMPLES;
    ESP_LOGW(TAG, "кольцо затёрло окна: %" PRIu64 ", следующий start=%" PRIu64, steps, *start);
}

void app_main(void)
{
    i2s_chan_handle_t ne = NULL;
    i2s_chan_handle_t sw = NULL;
    AudioRing *rings[AUDIO_CHANNELS] = {0};
    LogMel *mel = NULL;
    int16_t *mono[AUDIO_CHANNELS] = {0};
    int16_t *interleaved = NULL;
    float *specs = NULL;
    uint64_t start = 0;
    uint32_t index = 1;
    size_t per_spec = (size_t)N_MELS * (size_t)N_FRAMES;
    int ch;

    ESP_LOGI(
        TAG,
        "4 mic gadget-simple, window 2.5 s, %d Hz, hop cut %d, SDMMC 1-bit",
        SAMPLE_RATE,
        CUT_HOP_SAMPLES);

    if (mount_sd() != 0 || store_open("/sdcard/gadget") != 0) {
        ESP_LOGE(TAG, "SD не готова");
        return;
    }
    ESP_LOGI(TAG, "сессия %s", store_dir());

    if (log_mel_init(&mel) != 0) {
        ESP_LOGE(TAG, "не собрать mel-фильтр");
        return;
    }
    for (ch = 0; ch < AUDIO_CHANNELS; ch++) {
        int16_t *storage = alloc_buffer(RING_SAMPLES * sizeof(int16_t));
        if (!storage || ring_init(&rings[ch], storage, RING_SAMPLES) != 0) {
            ESP_LOGE(TAG, "нет PSRAM под кольцо канала %d", ch);
            return;
        }
        mono[ch] = alloc_buffer(WINDOW_SAMPLES * sizeof(int16_t));
        if (!mono[ch]) {
            ESP_LOGE(TAG, "нет буфера окна канала %d", ch);
            return;
        }
    }
    interleaved = alloc_buffer(WINDOW_SAMPLES * (size_t)AUDIO_CHANNELS * sizeof(int16_t));
    specs = alloc_buffer(per_spec * (size_t)AUDIO_CHANNELS * sizeof(float));
    if (!interleaved || !specs) {
        ESP_LOGE(TAG, "нет буферов упаковки, включите Octal PSRAM");
        return;
    }
    if (start_i2s_pair(&ne, &sw) != 0) {
        return;
    }

    while (1) {
        int32_t raw_ne[256];
        int32_t raw_sw[256];
        int16_t push[AUDIO_CHANNELS][128];
        size_t bytes_ne = 0;
        size_t bytes_sw = 0;
        size_t frames;
        size_t i;
        esp_err_t err;

        err = i2s_channel_read(ne, raw_ne, sizeof raw_ne, &bytes_ne, portMAX_DELAY);
        if (err != ESP_OK || bytes_ne < 8) {
            ESP_LOGE(TAG, "I2S NE: %s", esp_err_to_name(err));
            continue;
        }
        err = i2s_channel_read(sw, raw_sw, sizeof raw_sw, &bytes_sw, pdMS_TO_TICKS(20));
        if (err != ESP_OK || bytes_sw < 8) {
            ESP_LOGE(TAG, "I2S SW: %s", esp_err_to_name(err));
            continue;
        }
        frames = bytes_ne / (2 * sizeof(int32_t));
        if (bytes_sw / (2 * sizeof(int32_t)) < frames) {
            frames = bytes_sw / (2 * sizeof(int32_t));
        }
        if (frames > 128) {
            frames = 128;
        }
        for (i = 0; i < frames; i++) {
            push[CH_N][i] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            push[CH_E][i] = (int16_t)(raw_ne[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
            push[CH_S][i] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_LEFT] >> I2S_PCM_SHIFT);
            push[CH_W][i] = (int16_t)(raw_sw[i * 2 + I2S_SLOT_RIGHT] >> I2S_PCM_SHIFT);
        }
        for (ch = 0; ch < AUDIO_CHANNELS; ch++) {
            ring_push(rings[ch], push[ch], frames);
        }
        skip_overwritten(rings[CH_N], &start);

        while (window_ready(ring_total(rings[CH_N]), start, WINDOW_SAMPLES)) {
            WindowMeta meta;
            int64_t t0;
            size_t f;
            int ok = 1;

            if (start > UINT32_MAX) {
                ESP_LOGE(TAG, "сессия длиннее поля start_sample");
                return;
            }
            for (ch = 0; ch < AUDIO_CHANNELS; ch++) {
                if (ring_copy(rings[ch], start, mono[ch], WINDOW_SAMPLES) != 0) {
                    ok = 0;
                    break;
                }
            }
            if (!ok) {
                ESP_LOGW(TAG, "окно start=%" PRIu64 " уже затёрто", start);
                start += CUT_HOP_SAMPLES;
                continue;
            }

            t0 = esp_timer_get_time();
            meta.rms_n = pcm_rms(mono[CH_N], WINDOW_SAMPLES);
            meta.rms_e = pcm_rms(mono[CH_E], WINDOW_SAMPLES);
            meta.rms_s = pcm_rms(mono[CH_S], WINDOW_SAMPLES);
            meta.rms_w = pcm_rms(mono[CH_W], WINDOW_SAMPLES);
            for (ch = 0; ch < AUDIO_CHANNELS; ch++) {
                if (log_mel_compute(mel, mono[ch], WINDOW_SAMPLES, specs + (size_t)ch * per_spec) != 0) {
                    ESP_LOGE(TAG, "сбой спектрограммы ch=%d", ch);
                    return;
                }
            }
            for (f = 0; f < WINDOW_SAMPLES; f++) {
                interleaved[f * 4 + CH_N] = mono[CH_N][f];
                interleaved[f * 4 + CH_E] = mono[CH_E][f];
                interleaved[f * 4 + CH_S] = mono[CH_S][f];
                interleaved[f * 4 + CH_W] = mono[CH_W][f];
            }

            meta.index = index;
            meta.start_sample = (uint32_t)start;
            meta.hop_samples = CUT_HOP_SAMPLES;
            meta.compute_ms = (int32_t)((esp_timer_get_time() - t0) / 1000);
            if (store_write_window(
                    &meta,
                    interleaved,
                    WINDOW_SAMPLES,
                    specs,
                    per_spec * (size_t)AUDIO_CHANNELS) != 0) {
                ESP_LOGE(TAG, "запись на SD остановилась");
                return;
            }
            ESP_LOGI(
                TAG,
                "окно %u start=%u rms N=%.4f E=%.4f S=%.4f W=%.4f %d мс",
                meta.index,
                meta.start_sample,
                meta.rms_n,
                meta.rms_e,
                meta.rms_s,
                meta.rms_w,
                meta.compute_ms);
            start += CUT_HOP_SAMPLES;
            index++;
        }
    }
}
