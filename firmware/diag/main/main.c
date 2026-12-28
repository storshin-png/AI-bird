#include "board_pins.h"
#include "diag.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "driver/gpio.h"
#include "esp_chip_info.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_idf_version.h"
#include "esp_psram.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#define BOOT_GPIO GPIO_NUM_0
#define METER_FRAMES 11025
#define METER_BAR 20
/* Рекордер и sensor пишут 4 канала × 2 байта × 44 100 Гц. */
#define STREAM_MB_S (4.0 * 2.0 * 44100.0 / 1048576.0)

static char g_text[8192];
static size_t g_len;

void diag_report(const char *fmt, ...)
{
    char line[256];
    va_list ap;
    size_t n;

    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    printf("%s\n", line);
    n = strlen(line);
    if (g_len + n + 2 < sizeof g_text) {
        memcpy(g_text + g_len, line, n);
        g_len += n;
        g_text[g_len++] = '\n';
        g_text[g_len] = '\0';
    }
}

void diag_report_reset(void)
{
    g_len = 0;
    g_text[0] = '\0';
}

const char *diag_report_text(void)
{
    return g_text;
}

static const char *reset_reason(esp_reset_reason_t r)
{
    switch (r) {
    case ESP_RST_POWERON:
        return "включение питания";
    case ESP_RST_SW:
        return "программный перезапуск";
    case ESP_RST_PANIC:
        return "паника прошивки";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
        return "сторожевой таймер";
    case ESP_RST_BROWNOUT:
        return "ПРОСАДКА ПИТАНИЯ (brownout)";
    case ESP_RST_EXT:
        return "кнопка EN";
    case ESP_RST_DEEPSLEEP:
        return "выход из сна";
    default:
        return "другая";
    }
}

static void report_system(int run)
{
    esp_chip_info_t chip;
    uint32_t flash = 0;

    esp_chip_info(&chip);
    esp_flash_get_size(NULL, &flash);
    diag_report("=== AI-bird diag, прогон %d ===", run);
    diag_report(
        "[0] ESP32-S3 rev %d.%d, ядер %d, flash %" PRIu32 " МБ, PSRAM %u КБ, ESP-IDF %s",
        chip.revision / 100,
        chip.revision % 100,
        chip.cores,
        flash / (1024 * 1024),
        esp_psram_is_initialized() ? (unsigned)(esp_psram_get_size() / 1024) : 0u,
        esp_get_idf_version());
    diag_report(
        "  свободно: внутренняя %u КБ, PSRAM %u КБ; причина старта: %s",
        (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
        (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024),
        reset_reason(esp_reset_reason()));
    diag_report(
        "  пины SD: CLK %d, CMD %d, DAT0 %d, DAT3/CS %d",
        CONFIG_DIAG_PIN_CLK,
        CONFIG_DIAG_PIN_CMD,
        CONFIG_DIAG_PIN_D0,
        CONFIG_DIAG_PIN_CS);
}

static bool mic_test(DiagMicStat stat[DIAG_CHANNELS])
{
    static const char *const NAMES[DIAG_CHANNELS] = {"N", "E", "S", "W"};
    int ch;
    int err;

    diag_report("[3] Микрофоны, 1 с");
    if (diag_mic_start() != 0) {
        diag_report("  !! I2S не запустился");
        return false;
    }
    err = diag_mic_measure(stat, 44100);
    diag_mic_stop();
    if (err != 0) {
        diag_report("  !! I2S не отдаёт данные (%d)", err);
        return false;
    }
    for (ch = 0; ch < DIAG_CHANNELS; ch++) {
        diag_report(
            "  %s: %6.1f дБFS, DC %7.0f, мин %6d, макс %6d  %s",
            NAMES[ch],
            diag_dbfs(stat[ch].rms_ac),
            stat[ch].mean,
            stat[ch].min,
            stat[ch].max,
            diag_mic_verdict(&stat[ch]));
    }
    return true;
}

static int summarize_lines(const DiagLines *lines)
{
    int issues = 0;
    int i;

    for (i = 0; i < lines->count; i++) {
        const DiagLine *l = &lines->line[i];

        if (l->stuck_low) {
            diag_report(
                "- %s (GPIO%d, на модуле %s) прижата к GND: замыкание, карта без питания или держит линию",
                l->name,
                l->gpio,
                l->spi_name);
            issues++;
        } else if (l->pullup_required && !l->external_pullup) {
            diag_report(
                "- %s (GPIO%d, на модуле %s): поставить 10 кОм к 3V3. Для SDMMC обязательно, внутренней ~45 кОм мало",
                l->name,
                l->gpio,
                l->spi_name);
            issues++;
        }
    }
    if (lines->shorts > 0) {
        diag_report("- замыкания между линиями SD: см. блок [1]");
        issues++;
    }
    return issues;
}

static int summarize_sd(const DiagSd *sd)
{
    if (sd->sdmmc_slow.err != ESP_OK) {
        if (sd->sdmmc_slow.err == ESP_ERR_TIMEOUT) {
            diag_report("- SDMMC: карта молчит на CMD (0x107)");
        }
        if (sd->spi_slow.tried && sd->spi_slow.err == ESP_OK) {
            diag_report("- карта жива и отвечает по SPI, но не по SDMMC. Причины по частоте:");
            diag_report("  1) нет подтяжки 10 кОм на CMD (DI/MOSI);");
            diag_report("  2) модуль с буфером уровней (74LVC125, 74HC4050): через него SDMMC не работает,");
            diag_report("     нужно гнездо без буфера или прошивка в режиме SPI.");
        } else {
            diag_report(
                "- карта не отвечает по SDMMC%s. Проверить по порядку:",
                sd->spi_slow.tried ? " и по SPI" : " (SPI не пробовали: CS не заведён или проба выключена)");
            diag_report("  3V3 и GND на гнезде, карта вставлена до щелчка, другая карта,");
            diag_report("  провода CLK/CMD/DAT0 по пинам из блока [0], DAT3/CS к 3V3.");
            if (sd->spi_left_from_last_run) {
                diag_report("  Карта могла остаться в SPI: снять питание и повторить.");
            }
        }
        return 1;
    }
    if (sd->sdmmc_fast.tried && sd->sdmmc_fast.err != ESP_OK) {
        diag_report("- карта отвечает на 400 кГц, но не на 20 МГц: длинные провода или макетка,");
        diag_report("  нет 22-33 Ом в CLK. recorder, sensor и gadget_simple работают на 20 МГц и упадут.");
    }
    if (sd->mount.err == ESP_FAIL) {
        diag_report("- карта видна, но FAT не найден: отформатировать в FAT32 (SD Card Formatter)");
        return 1;
    }
    if (sd->mount.err != ESP_OK) {
        diag_report("- монтирование не прошло ни на одной частоте: см. блок [2]");
        return 1;
    }
    if (sd->write.err != ESP_OK) {
        diag_report("- запись или сверка не прошли: карта или контакт ненадёжны, заменить карту");
        return 1;
    }
    if (sd->write_mb_s < STREAM_MB_S * 2.0) {
        diag_report(
            "- запись %.2f МБ/с при потоке 4 каналов %.2f МБ/с: запаса меньше 2 раз, будут потери",
            sd->write_mb_s,
            STREAM_MB_S);
        return 1;
    }
    return sd->sdmmc_fast.err != ESP_OK ? 1 : 0;
}

static void run_once(int run)
{
    DiagLines lines;
    DiagSd sd;
    DiagMicStat mic[DIAG_CHANNELS];
    bool mic_ok = true;
    int issues = 0;
    int ch;

    diag_report_reset();
    report_system(run);
    diag_lines_run(&lines);
    diag_sd_run(&sd);
#ifdef CONFIG_DIAG_MIC
    mic_ok = mic_test(mic);
#endif

    diag_report("=== Итог ===");
    issues += summarize_lines(&lines);
    issues += summarize_sd(&sd);
#ifdef CONFIG_DIAG_MIC
    if (!mic_ok) {
        diag_report(
            "- I2S: проверить BCLK %d, WS %d, DIN_NE %d, DIN_SW %d и питание микрофонов",
            GADGET_I2S_BCLK,
            GADGET_I2S_WS,
            GADGET_I2S_DIN_NE,
            GADGET_I2S_DIN_SW);
        issues++;
    } else {
        for (ch = 0; ch < DIAG_CHANNELS; ch++) {
            if (strcmp(diag_mic_verdict(&mic[ch]), "OK") != 0) {
                diag_report("- микрофон %c: %s", "NESW"[ch], diag_mic_verdict(&mic[ch]));
                issues++;
            }
        }
    }
#else
    (void)mic;
    (void)mic_ok;
    (void)ch;
#endif
    if (issues == 0) {
        diag_report("Всё в порядке: SD на 20 МГц, запись с запасом, 4 микрофона живы");
    }
    diag_sd_save_report(diag_report_text());
    diag_sd_unmount();
}

static bool boot_pressed(void)
{
    return gpio_get_level(BOOT_GPIO) == 0;
}

static void meter_line(const DiagMicStat stat[DIAG_CHANNELS])
{
    char out[160];
    size_t pos = 0;
    int ch;

    for (ch = 0; ch < DIAG_CHANNELS; ch++) {
        double db = diag_dbfs(stat[ch].rms_ac);
        int fill = (int)((db + 80.0) / 80.0 * METER_BAR);
        int i;

        if (fill < 0) {
            fill = 0;
        }
        if (fill > METER_BAR) {
            fill = METER_BAR;
        }
        pos += (size_t)snprintf(out + pos, sizeof out - pos, "%c %4.0f [", "NESW"[ch], db);
        for (i = 0; i < METER_BAR && pos + 4 < sizeof out; i++) {
            out[pos++] = i < fill ? '#' : '.';
        }
        pos += (size_t)snprintf(out + pos, sizeof out - pos, "] ");
    }
    printf("%s\n", out);
}

static void wait_boot(void)
{
    DiagMicStat stat[DIAG_CHANNELS];
    bool meter = false;

#ifdef CONFIG_DIAG_MIC
    meter = diag_mic_start() == 0;
#endif
    printf("\nИндикатор уровня: постучите по каждому микрофону и проверьте сторону света.\n");
    printf("BOOT — повторить диагностику.\n\n");
    while (!boot_pressed()) {
        if (meter && diag_mic_measure(stat, METER_FRAMES) == 0) {
            meter_line(stat);
        } else {
            vTaskDelay(pdMS_TO_TICKS(100));
        }
    }
    diag_mic_stop();
    while (boot_pressed()) {
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void app_main(void)
{
    int run = 1;

    gpio_reset_pin(BOOT_GPIO);
    gpio_set_direction(BOOT_GPIO, GPIO_MODE_INPUT);
    gpio_set_pull_mode(BOOT_GPIO, GPIO_PULLUP_ONLY);

    while (1) {
        run_once(run++);
        wait_boot();
    }
}
