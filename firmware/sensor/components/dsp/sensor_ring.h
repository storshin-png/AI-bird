#ifndef SENSOR_RING_H
#define SENSOR_RING_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Кольцо кадров N, E, S, W в PSRAM с перезаписью старого звука.
 * Один писатель (захват) и сколько угодно читателей по абсолютному номеру
 * кадра с начала сессии: окно NN1 и запись события читают независимо.
 * Писатель не ждёт читателей. Читатель узнаёт о потере по коду возврата.
 * head — 32 бита; номер кадра читателя 64 бита, разница с head считается
 * знаковой, поэтому читатель не должен отставать больше чем на 2^31 кадров.
 */

/* Наибольшая порция одного push: на столько кадров кольцо считается занятым при чтении. */
#define SRING_MAX_PUSH 1024u

#define SRING_OK 0
#define SRING_NOT_READY (-1)
#define SRING_LOST (-2)

typedef struct {
    int16_t *pcm;
    uint32_t cap_frames;
    uint32_t head;
} SensorRing;

int sring_init(SensorRing *r, int16_t *storage, uint32_t cap_frames);
/* count <= SRING_MAX_PUSH. */
void sring_push(SensorRing *r, const int16_t *frames, size_t count);
/* Сколько кадров записано с начала сессии; at — любой номер не дальше 2^31 от head. */
uint64_t sring_total(const SensorRing *r, uint64_t at);
/* Первый ещё не перезаписанный кадр с учётом SRING_MAX_PUSH. */
uint64_t sring_oldest(const SensorRing *r, uint64_t at);
int sring_read(const SensorRing *r, uint64_t start, int16_t *dst, uint32_t frames);
/* Среднее четырёх каналов в шкале librosa.load: (N + E + S + W) / 4 / 32768. */
int sring_read_mono(const SensorRing *r, uint64_t start, float *dst, uint32_t frames);

#endif
