#ifndef REC_RING_H
#define REC_RING_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Кольцо кадров N, E, S, W между задачей захвата (пишет) и задачей записи
 * на SD (читает). Один писатель, один читатель. Ёмкость — степень двойки,
 * счётчики head/tail 32-битные и переполняются без потери смысла.
 * Если кольцо полно, лишние кадры не кладутся и копятся в dropped_frames.
 */

typedef struct {
    int16_t *pcm;
    uint32_t cap_frames;
    uint32_t head;
    uint32_t tail;
    uint32_t dropped_frames;
} RecRing;

int rec_ring_init(RecRing *r, int16_t *storage, uint32_t cap_frames);
size_t rec_ring_push(RecRing *r, const int16_t *frames, size_t count);
/* Непрерывный кусок готовых кадров без перехода через конец буфера. */
size_t rec_ring_peek(const RecRing *r, const int16_t **out);
void rec_ring_consume(RecRing *r, size_t count);
uint32_t rec_ring_used(const RecRing *r);
uint32_t rec_ring_dropped(const RecRing *r);

#endif
