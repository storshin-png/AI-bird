#ifndef DIAG_H
#define DIAG_H

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#define DIAG_MOUNT "/sdcard"

/* Строка отчёта: печатается в консоль и копится для report.txt на карте. */
void diag_report(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void diag_report_reset(void);
const char *diag_report_text(void);

typedef struct {
    int gpio;
    const char *name;
    const char *spi_name;
    bool pullup_required;
    int level_pulldown;
    int level_pullup;
    bool external_pullup;
    bool stuck_low;
} DiagLine;

#define DIAG_LINES_MAX 4

typedef struct {
    DiagLine line[DIAG_LINES_MAX];
    int count;
    int shorts;
} DiagLines;

void diag_lines_run(DiagLines *out);

typedef struct {
    bool tried;
    esp_err_t err;
} DiagStep;

typedef enum {
    DIAG_SD_NONE = 0,
    DIAG_SD_SDMMC,
    DIAG_SD_SPI,
} DiagSdMode;

typedef struct {
    bool spi_left_from_last_run;
    DiagStep sdmmc_slow;
    DiagStep sdmmc_fast;
    DiagStep spi_slow;
    DiagStep mount;
    DiagSdMode mode;
    uint32_t mount_khz;
    uint64_t total_bytes;
    uint64_t free_bytes;
    DiagStep write;
    double write_mb_s;
    double read_mb_s;
    bool verify_ok;
} DiagSd;

void diag_sd_run(DiagSd *out);
bool diag_sd_mounted(void);
void diag_sd_save_report(const char *text);
void diag_sd_unmount(void);

enum { DIAG_CH_N = 0, DIAG_CH_E, DIAG_CH_S, DIAG_CH_W, DIAG_CHANNELS };

typedef struct {
    uint32_t frames;
    uint32_t raw_zero;
    uint32_t raw_ones;
    int16_t min;
    int16_t max;
    double mean;
    double rms_ac;
} DiagMicStat;

int diag_mic_start(void);
void diag_mic_stop(void);
int diag_mic_measure(DiagMicStat stat[DIAG_CHANNELS], uint32_t frames);
double diag_dbfs(double rms);
const char *diag_mic_verdict(const DiagMicStat *s);

#endif
