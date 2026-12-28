#include "board_pins.h"
#include "diag.h"

#include <math.h>
#include <string.h>

#include "driver/i2s_std.h"
#include "freertos/FreeRTOS.h"

#define MIC_RATE 44100
#define READ_FRAMES 256
#define READ_TIMEOUT_MS 500
/* Ниже этого уровня у SPH0645 в комнате не бывает: порт закрыт или линия мёртвая. */
#define QUIET_DBFS (-85.0)

static i2s_chan_handle_t g_ne;
static i2s_chan_handle_t g_sw;

int diag_mic_start(void)
{
    i2s_chan_config_t cfg_ne = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    i2s_chan_config_t cfg_sw = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_SLAVE);
    i2s_std_config_t std_ne = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(MIC_RATE),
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

    std_sw.gpio_cfg.din = GADGET_I2S_DIN_SW;
    cfg_ne.dma_desc_num = 8;
    cfg_ne.dma_frame_num = READ_FRAMES;
    cfg_sw.dma_desc_num = 8;
    cfg_sw.dma_frame_num = READ_FRAMES;

    if (i2s_new_channel(&cfg_ne, NULL, &g_ne) != ESP_OK || i2s_new_channel(&cfg_sw, NULL, &g_sw) != ESP_OK ||
        i2s_channel_init_std_mode(g_ne, &std_ne) != ESP_OK || i2s_channel_init_std_mode(g_sw, &std_sw) != ESP_OK ||
        i2s_channel_enable(g_sw) != ESP_OK || i2s_channel_enable(g_ne) != ESP_OK) {
        diag_mic_stop();
        return -1;
    }
    return 0;
}

void diag_mic_stop(void)
{
    if (g_ne) {
        i2s_channel_disable(g_ne);
        i2s_del_channel(g_ne);
        g_ne = NULL;
    }
    if (g_sw) {
        i2s_channel_disable(g_sw);
        i2s_del_channel(g_sw);
        g_sw = NULL;
    }
}

int diag_mic_measure(DiagMicStat stat[DIAG_CHANNELS], uint32_t frames)
{
    static int32_t raw_ne[READ_FRAMES * 2];
    static int32_t raw_sw[READ_FRAMES * 2];
    double sum[DIAG_CHANNELS] = {0};
    double sq[DIAG_CHANNELS] = {0};
    int ch;

    if (!g_ne || !g_sw) {
        return -1;
    }
    for (ch = 0; ch < DIAG_CHANNELS; ch++) {
        memset(&stat[ch], 0, sizeof stat[ch]);
        stat[ch].min = INT16_MAX;
        stat[ch].max = INT16_MIN;
    }
    while (stat[0].frames < frames) {
        size_t got_ne = 0;
        size_t got_sw = 0;
        size_t n;
        size_t i;

        if (i2s_channel_read(g_ne, raw_ne, sizeof raw_ne, &got_ne, pdMS_TO_TICKS(READ_TIMEOUT_MS)) != ESP_OK ||
            i2s_channel_read(g_sw, raw_sw, sizeof raw_sw, &got_sw, pdMS_TO_TICKS(READ_TIMEOUT_MS)) != ESP_OK) {
            return -2;
        }
        n = (got_ne < got_sw ? got_ne : got_sw) / (2 * sizeof(int32_t));
        for (i = 0; i < n; i++) {
            const int32_t raw[DIAG_CHANNELS] = {
                raw_ne[i * 2 + I2S_SLOT_LEFT],
                raw_ne[i * 2 + I2S_SLOT_RIGHT],
                raw_sw[i * 2 + I2S_SLOT_LEFT],
                raw_sw[i * 2 + I2S_SLOT_RIGHT],
            };

            for (ch = 0; ch < DIAG_CHANNELS; ch++) {
                int16_t s = (int16_t)(raw[ch] >> I2S_PCM_SHIFT);

                if (raw[ch] == 0) {
                    stat[ch].raw_zero++;
                } else if (raw[ch] == -1) {
                    stat[ch].raw_ones++;
                }
                if (s < stat[ch].min) {
                    stat[ch].min = s;
                }
                if (s > stat[ch].max) {
                    stat[ch].max = s;
                }
                sum[ch] += s;
                sq[ch] += (double)s * (double)s;
                stat[ch].frames++;
            }
        }
    }
    for (ch = 0; ch < DIAG_CHANNELS; ch++) {
        double n = (double)stat[ch].frames;
        double var;

        stat[ch].mean = sum[ch] / n;
        var = sq[ch] / n - stat[ch].mean * stat[ch].mean;
        stat[ch].rms_ac = var > 0.0 ? sqrt(var) : 0.0;
    }
    return 0;
}

double diag_dbfs(double rms)
{
    if (rms < 1.0) {
        return -96.0;
    }
    return 20.0 * log10(rms / 32768.0);
}

const char *diag_mic_verdict(const DiagMicStat *s)
{
    if (s->frames == 0) {
        return "нет данных I2S";
    }
    if (s->raw_zero == s->frames) {
        return "одни нули: микрофон не отвечает (VDD, BCLK, WS, DATA, SELECT)";
    }
    if (s->raw_ones == s->frames) {
        return "DATA всё время в 1";
    }
    if (s->max - s->min <= 2) {
        return "постоянный уровень, звука нет";
    }
    if (diag_dbfs(s->rms_ac) < QUIET_DBFS) {
        return "подозрительно тихо: порт закрыт или микрофон не тот";
    }
    if (s->max >= 32767 || s->min <= -32768) {
        return "есть перегруз до полной шкалы";
    }
    return "OK";
}
