#ifndef RING_BUFFER_H
#define RING_BUFFER_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Кольцевой буфер pre-roll: не короче PRE_ROLL_SAMPLES (2 с) на каждый
 * из AUDIO_CHANNELS каналов, interleaved int16.
 */

#define RING_CAPACITY_FRAMES PRE_ROLL_SAMPLES

typedef struct {
    int16_t *data;
    size_t capacity_frames;
    size_t write_index;
    size_t filled_frames;
} RingBuffer;

int ring_buffer_init(RingBuffer *rb, int16_t *storage, size_t capacity_frames);
void ring_buffer_reset(RingBuffer *rb);
int ring_buffer_push_frames(RingBuffer *rb, const int16_t *interleaved, size_t frames);
size_t ring_buffer_filled(const RingBuffer *rb);
/* Копирует до max_frames последних кадров в dst (interleaved). Возвращает число кадров. */
size_t ring_buffer_copy_tail(const RingBuffer *rb, int16_t *dst, size_t max_frames);

#endif
