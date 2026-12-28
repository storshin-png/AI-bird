#include "diag.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "driver/sdmmc_host.h"
#include "driver/sdspi_host.h"
#include "driver/spi_common.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "sdkconfig.h"
#include "sdmmc_cmd.h"

#define SPI_HOST_ID SPI2_HOST
#define CHUNK_BYTES (32 * 1024)
#define DIAG_DIR DIAG_MOUNT "/diag"
#define SPEED_FILE DIAG_DIR "/speed.bin"

static const char *const SD_TAGS[] = {
    "sdmmc_common",
    "sdmmc_cmd",
    "sdmmc_req",
    "sdmmc_init",
    "sdmmc_sd",
    "sdmmc_periph",
    "SD_HOST",
    "sdspi_host",
    "sdspi_transaction",
    "vfs_fat_sdmmc",
};

static const uint32_t MOUNT_KHZ[] = {SDMMC_FREQ_DEFAULT, 10000, 4000, SDMMC_FREQ_PROBING};

/* Команда CMD0 при низком CS переводит карту в SPI до снятия питания. */
static bool g_spi_touched;
static sdmmc_card_t *g_card;
static DiagSdMode g_mounted;

static void sd_log_level(esp_log_level_t level)
{
    size_t i;

    for (i = 0; i < sizeof SD_TAGS / sizeof SD_TAGS[0]; i++) {
        esp_log_level_set(SD_TAGS[i], level);
    }
}

static sdmmc_slot_config_t sdmmc_slot(void)
{
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();

    slot.clk = CONFIG_DIAG_PIN_CLK;
    slot.cmd = CONFIG_DIAG_PIN_CMD;
    slot.d0 = CONFIG_DIAG_PIN_D0;
    slot.width = 1;
    slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;
    return slot;
}

static esp_err_t sdmmc_probe(uint32_t khz, sdmmc_card_t *card)
{
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = sdmmc_slot();
    esp_err_t err;

    host.max_freq_khz = khz;
    err = sdmmc_host_init();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        return err;
    }
    err = sdmmc_host_init_slot(host.slot, &slot);
    if (err == ESP_OK) {
        memset(card, 0, sizeof *card);
        err = sdmmc_card_init(&host, card);
    }
    sdmmc_host_deinit();
    return err;
}

static esp_err_t spi_bus_up(void)
{
    spi_bus_config_t bus = {
        .mosi_io_num = CONFIG_DIAG_PIN_CMD,
        .miso_io_num = CONFIG_DIAG_PIN_D0,
        .sclk_io_num = CONFIG_DIAG_PIN_CLK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 4096,
    };

    return spi_bus_initialize(SPI_HOST_ID, &bus, SPI_DMA_CH_AUTO);
}

static esp_err_t spi_probe(uint32_t khz, sdmmc_card_t *card)
{
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    sdspi_device_config_t dev = SDSPI_DEVICE_CONFIG_DEFAULT();
    sdspi_dev_handle_t handle;
    esp_err_t err;

    err = spi_bus_up();
    if (err != ESP_OK) {
        return err;
    }
    err = sdspi_host_init();
    if (err == ESP_OK || err == ESP_ERR_INVALID_STATE) {
        dev.gpio_cs = CONFIG_DIAG_PIN_CS;
        dev.host_id = SPI_HOST_ID;
        err = sdspi_host_init_device(&dev, &handle);
        if (err == ESP_OK) {
            host.slot = handle;
            host.max_freq_khz = khz;
            g_spi_touched = true;
            memset(card, 0, sizeof *card);
            err = sdmmc_card_init(&host, card);
            sdspi_host_remove_device(handle);
        }
        sdspi_host_deinit();
    }
    spi_bus_free(SPI_HOST_ID);
    return err;
}

static esp_err_t mount_at(DiagSdMode mode, uint32_t khz)
{
    esp_vfs_fat_sdmmc_mount_config_t mount = {
        .format_if_mount_failed = false,
        .max_files = 4,
        .allocation_unit_size = 16 * 1024,
    };
    esp_err_t err;

    if (mode == DIAG_SD_SDMMC) {
        sdmmc_host_t host = SDMMC_HOST_DEFAULT();
        sdmmc_slot_config_t slot = sdmmc_slot();

        host.max_freq_khz = khz;
        return esp_vfs_fat_sdmmc_mount(DIAG_MOUNT, &host, &slot, &mount, &g_card);
    }

    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    sdspi_device_config_t dev = SDSPI_DEVICE_CONFIG_DEFAULT();

    err = spi_bus_up();
    if (err != ESP_OK) {
        return err;
    }
    host.slot = SPI_HOST_ID;
    host.max_freq_khz = khz;
    dev.gpio_cs = CONFIG_DIAG_PIN_CS;
    dev.host_id = SPI_HOST_ID;
    err = esp_vfs_fat_sdspi_mount(DIAG_MOUNT, &host, &dev, &mount, &g_card);
    if (err != ESP_OK) {
        spi_bus_free(SPI_HOST_ID);
    }
    return err;
}

static void report_card(const sdmmc_card_t *card)
{
    uint64_t bytes = (uint64_t)card->csd.capacity * (uint64_t)card->csd.sector_size;

    diag_report(
        "  карта: %s, %.1f ГБ, частота шины %d кГц",
        card->cid.name,
        (double)bytes / 1e9,
        card->real_freq_khz);
}

static void report_step(const char *what, esp_err_t err)
{
    if (err == ESP_OK) {
        diag_report("  %s: OK", what);
    } else {
        diag_report("  %s: ОШИБКА 0x%x (%s)", what, (unsigned)err, esp_err_to_name(err));
    }
}

static uint32_t pattern_word(uint32_t index)
{
    return index * 2654435761u ^ 0xA5C3F00Fu;
}

static void write_test(DiagSd *out)
{
    const uint32_t total = (uint32_t)CONFIG_DIAG_SD_WRITE_MB * 1024u * 1024u;
    uint32_t *buf = heap_caps_malloc(CHUNK_BYTES, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    const uint32_t words = CHUNK_BYTES / sizeof(uint32_t);
    FILE *f;
    uint32_t done;
    uint32_t i;
    int64_t t0;
    int64_t t1;

    out->write.tried = true;
    out->write.err = ESP_FAIL;
    if (!buf) {
        diag_report("  тест записи: нет 32 КБ внутренней памяти");
        return;
    }
    if (mkdir(DIAG_DIR, 0775) != 0 && errno != EEXIST) {
        diag_report("  не создать %s: errno %d", DIAG_DIR, errno);
        free(buf);
        return;
    }

    f = fopen(SPEED_FILE, "wb");
    if (!f) {
        diag_report("  не открыть %s на запись: errno %d", SPEED_FILE, errno);
        free(buf);
        return;
    }
    t0 = esp_timer_get_time();
    for (done = 0; done < total; done += CHUNK_BYTES) {
        for (i = 0; i < words; i++) {
            buf[i] = pattern_word(done / sizeof(uint32_t) + i);
        }
        if (fwrite(buf, 1, CHUNK_BYTES, f) != CHUNK_BYTES) {
            diag_report("  запись оборвалась на %u байт: errno %d", (unsigned)done, errno);
            fclose(f);
            unlink(SPEED_FILE);
            free(buf);
            return;
        }
    }
    fflush(f);
    fsync(fileno(f));
    fclose(f);
    t1 = esp_timer_get_time();
    out->write_mb_s = (double)total / 1048576.0 / ((double)(t1 - t0) / 1e6);

    f = fopen(SPEED_FILE, "rb");
    if (!f) {
        diag_report("  не открыть %s на чтение: errno %d", SPEED_FILE, errno);
        unlink(SPEED_FILE);
        free(buf);
        return;
    }
    out->verify_ok = true;
    t0 = esp_timer_get_time();
    for (done = 0; done < total; done += CHUNK_BYTES) {
        if (fread(buf, 1, CHUNK_BYTES, f) != CHUNK_BYTES) {
            out->verify_ok = false;
            break;
        }
        for (i = 0; i < words; i++) {
            if (buf[i] != pattern_word(done / sizeof(uint32_t) + i)) {
                out->verify_ok = false;
                break;
            }
        }
        if (!out->verify_ok) {
            break;
        }
    }
    t1 = esp_timer_get_time();
    fclose(f);
    unlink(SPEED_FILE);
    free(buf);
    out->read_mb_s = (double)total / 1048576.0 / ((double)(t1 - t0) / 1e6);
    out->write.err = out->verify_ok ? ESP_OK : ESP_ERR_INVALID_CRC;
    diag_report(
        "  тест %d МБ: запись %.2f МБ/с, чтение %.2f МБ/с, сверка %s",
        CONFIG_DIAG_SD_WRITE_MB,
        out->write_mb_s,
        out->read_mb_s,
        out->verify_ok ? "совпала" : "НЕ совпала");
}

void diag_sd_run(DiagSd *out)
{
    sdmmc_card_t card;
    size_t i;

    memset(out, 0, sizeof *out);
    out->spi_left_from_last_run = g_spi_touched;
    diag_report("[2] Карта SD");
    if (g_spi_touched) {
        diag_report("  !! в прошлом прогоне карта получала команды SPI: до снятия питания SDMMC может не пройти");
    }

#ifdef CONFIG_DIAG_SD_VERBOSE
    sd_log_level(ESP_LOG_DEBUG);
#endif

    out->sdmmc_slow.tried = true;
    out->sdmmc_slow.err = sdmmc_probe(SDMMC_FREQ_PROBING, &card);
    report_step("SDMMC 1 бит, 400 кГц", out->sdmmc_slow.err);
    if (out->sdmmc_slow.err == ESP_OK) {
        report_card(&card);
        out->sdmmc_fast.tried = true;
        out->sdmmc_fast.err = sdmmc_probe(SDMMC_FREQ_DEFAULT, &card);
        report_step("SDMMC 1 бит, 20 МГц (как в прошивках)", out->sdmmc_fast.err);
    }
#ifdef CONFIG_DIAG_SD_SPI_PROBE
    else if (CONFIG_DIAG_PIN_CS >= 0) {
        char what[48];

        snprintf(what, sizeof what, "SPI, 400 кГц, CS на GPIO%d", CONFIG_DIAG_PIN_CS);
        out->spi_slow.tried = true;
        out->spi_slow.err = spi_probe(SDMMC_FREQ_PROBING, &card);
        report_step(what, out->spi_slow.err);
        if (out->spi_slow.err == ESP_OK) {
            report_card(&card);
        }
    }
#endif

    sd_log_level(ESP_LOG_WARN);

    if (out->sdmmc_slow.err == ESP_OK) {
        out->mode = DIAG_SD_SDMMC;
    } else if (out->spi_slow.tried && out->spi_slow.err == ESP_OK) {
        out->mode = DIAG_SD_SPI;
    } else {
        return;
    }

    out->mount.tried = true;
    for (i = 0; i < sizeof MOUNT_KHZ / sizeof MOUNT_KHZ[0]; i++) {
        out->mount.err = mount_at(out->mode, MOUNT_KHZ[i]);
        if (out->mount.err == ESP_OK) {
            out->mount_khz = MOUNT_KHZ[i];
            g_mounted = out->mode;
            break;
        }
        if (out->mount.err == ESP_FAIL) {
            break;
        }
    }
    if (out->mount.err != ESP_OK) {
        report_step("монтирование FAT", out->mount.err);
        return;
    }
    diag_report(
        "  смонтирована через %s на %u кГц",
        out->mode == DIAG_SD_SDMMC ? "SDMMC" : "SPI",
        (unsigned)out->mount_khz);
    if (esp_vfs_fat_info(DIAG_MOUNT, &out->total_bytes, &out->free_bytes) == ESP_OK) {
        diag_report(
            "  FAT: всего %.2f ГБ, свободно %.2f ГБ",
            (double)out->total_bytes / 1e9,
            (double)out->free_bytes / 1e9);
    }
    write_test(out);
}

bool diag_sd_mounted(void)
{
    return g_mounted != DIAG_SD_NONE;
}

void diag_sd_save_report(const char *text)
{
    FILE *f;

    if (!diag_sd_mounted()) {
        return;
    }
    mkdir(DIAG_DIR, 0775);
    f = fopen(DIAG_DIR "/report.txt", "w");
    if (!f) {
        printf("report.txt не записан: errno %d\n", errno);
        return;
    }
    fputs(text, f);
    fflush(f);
    fsync(fileno(f));
    fclose(f);
    printf("отчёт записан в %s/report.txt\n", DIAG_DIR);
}

void diag_sd_unmount(void)
{
    if (!diag_sd_mounted()) {
        return;
    }
    esp_vfs_fat_sdcard_unmount(DIAG_MOUNT, g_card);
    if (g_mounted == DIAG_SD_SPI) {
        spi_bus_free(SPI_HOST_ID);
    }
    g_card = NULL;
    g_mounted = DIAG_SD_NONE;
}
