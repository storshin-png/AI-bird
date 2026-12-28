#include "diag.h"

#include <string.h>

#include "driver/gpio.h"
#include "esp_rom_sys.h"
#include "sdkconfig.h"

/* Внутренние подтяжки ESP32-S3 около 45 кОм: внешние 10 кОм их перебивают. */
#define SETTLE_US 2000

static void line_add(DiagLines *out, int gpio, const char *name, const char *spi_name, bool required)
{
    DiagLine *l;

    if (gpio < 0 || out->count >= DIAG_LINES_MAX) {
        return;
    }
    l = &out->line[out->count++];
    memset(l, 0, sizeof *l);
    l->gpio = gpio;
    l->name = name;
    l->spi_name = spi_name;
    l->pullup_required = required;
    l->level_pulldown = -1;
    l->level_pullup = -1;
}

static void as_input(int gpio, gpio_pull_mode_t pull)
{
    gpio_reset_pin((gpio_num_t)gpio);
    gpio_set_direction((gpio_num_t)gpio, GPIO_MODE_INPUT);
    gpio_set_pull_mode((gpio_num_t)gpio, pull);
}

static void probe_pulls(DiagLine *l)
{
    as_input(l->gpio, GPIO_PULLDOWN_ONLY);
    esp_rom_delay_us(SETTLE_US);
    l->level_pulldown = gpio_get_level((gpio_num_t)l->gpio);

    gpio_set_pull_mode((gpio_num_t)l->gpio, GPIO_PULLUP_ONLY);
    esp_rom_delay_us(SETTLE_US);
    l->level_pullup = gpio_get_level((gpio_num_t)l->gpio);

    gpio_set_pull_mode((gpio_num_t)l->gpio, GPIO_FLOATING);
    l->external_pullup = l->level_pulldown == 1;
    l->stuck_low = l->level_pullup == 0;
}

static int probe_shorts(DiagLines *out)
{
    int found = 0;
    int a;
    int b;

    for (a = 0; a < out->count; a++) {
        const DiagLine *drive = &out->line[a];

        if (drive->stuck_low) {
            continue;
        }
        gpio_reset_pin((gpio_num_t)drive->gpio);
        gpio_set_direction((gpio_num_t)drive->gpio, GPIO_MODE_OUTPUT);
        gpio_set_level((gpio_num_t)drive->gpio, 0);
        for (b = a + 1; b < out->count; b++) {
            const DiagLine *sense = &out->line[b];

            if (sense->stuck_low) {
                continue;
            }
            as_input(sense->gpio, GPIO_PULLUP_ONLY);
            esp_rom_delay_us(SETTLE_US);
            if (gpio_get_level((gpio_num_t)sense->gpio) == 0) {
                diag_report(
                    "  !! замыкание: %s (GPIO%d) и %s (GPIO%d)",
                    drive->name,
                    drive->gpio,
                    sense->name,
                    sense->gpio);
                found++;
            }
        }
        as_input(drive->gpio, GPIO_FLOATING);
    }
    return found;
}

void diag_lines_run(DiagLines *out)
{
    int i;

    memset(out, 0, sizeof *out);
    line_add(out, CONFIG_DIAG_PIN_CMD, "CMD", "DI/MOSI", true);
    line_add(out, CONFIG_DIAG_PIN_D0, "DAT0", "DO/MISO", true);
    line_add(out, CONFIG_DIAG_PIN_CS, "DAT3", "CS", true);
    line_add(out, CONFIG_DIAG_PIN_CLK, "CLK", "SCK/CLK", false);

    diag_report("[1] Линии SD: уровень с внутренней подтяжкой вниз / вверх");
    for (i = 0; i < out->count; i++) {
        DiagLine *l = &out->line[i];
        const char *state;

        probe_pulls(l);
        if (l->stuck_low) {
            state = "прижата к GND";
        } else if (l->external_pullup) {
            state = "внешняя подтяжка к 3V3 есть";
        } else if (l->pullup_required) {
            state = "внешней подтяжки НЕТ";
        } else {
            state = "без подтяжки (для CLK норма)";
        }
        diag_report(
            "  %-4s GPIO%-2d (%-7s) вниз=%d вверх=%d  %s",
            l->name,
            l->gpio,
            l->spi_name,
            l->level_pulldown,
            l->level_pullup,
            state);
    }
    out->shorts = probe_shorts(out);
    if (out->shorts == 0) {
        diag_report("  замыканий между линиями нет");
    }
    for (i = 0; i < out->count; i++) {
        gpio_reset_pin((gpio_num_t)out->line[i].gpio);
    }
}
