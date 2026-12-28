#ifndef BOARD_PINS_H
#define BOARD_PINS_H

#include "driver/gpio.h"

/*
 * Плата hardware/gadget-simple (4× SPH0645LM4H-B).
 * Пины совпадают с SCHEMATIC.md.
 *
 * I2S: общий BCLK/WS, две линии DATA.
 *   DIN_NE (GPIO6): MK1 север SELECT=GND + MK2 восток SELECT=3V3
 *   DIN_SW (GPIO7): MK3 юг SELECT=GND + MK4 запад SELECT=3V3
 * microSD: 1-bit SDMMC (не SPI).
 * GPIO35/36/37 заняты Octal PSRAM — не трогать.
 */

#define GADGET_I2S_BCLK GPIO_NUM_4
#define GADGET_I2S_WS GPIO_NUM_5
#define GADGET_I2S_DIN_NE GPIO_NUM_6
#define GADGET_I2S_DIN_SW GPIO_NUM_7

#define GADGET_SD_CMD GPIO_NUM_11
#define GADGET_SD_CLK GPIO_NUM_12
#define GADGET_SD_D0 GPIO_NUM_13

#define GADGET_I2C_SDA GPIO_NUM_8
#define GADGET_I2C_SCL GPIO_NUM_9
#define GADGET_RTC_INT GPIO_NUM_10

#define GADGET_VBAT_ADC GPIO_NUM_1

/* SPH0645: 18 значащих бит в 32-битном слоте Philips; берём старшие 16. */
#define I2S_PCM_SHIFT 16
/* Левый слот WS=0 — SELECT к GND (N/S), правый WS=1 — SELECT к 3V3 (E/W). */
#define I2S_SLOT_LEFT 0
#define I2S_SLOT_RIGHT 1

#endif
