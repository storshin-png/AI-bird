#include "ring_buffer.h"

#include <string.h>

int ring_buffer_init(RingBuffer *rb, int16_t *storage, size_t capacity_frames)
{
    if (!rb || !storage || capacity_frames < PRE_ROLL_SAMPLES) {
        return -1;
    }
    rb->data = storage;
    rb->capacity_frames = capacity_frames;
    ring_buffer_reset(rb);
    return 0;
}

void ring_buffer_reset(RingBuffer *rb)
{
    if (!rb) {
        return;
    }
    rb->write_index = 0;
    rb->filled_frames = 0;
}

int ring_buffer_push_frames(RingBuffer *rb, const int16_t *interleaved, size_t frames)
{
    size_t i;

    if (!rb || !rb->data || (!interleaved && frames > 0)) {
        return -1;
    }
    for (i = 0; i < frames; ++i) {
        size_t offset = rb->write_index * (size_t)AUDIO_CHANNELS;
        memcpy(rb->data + offset, interleaved + i * (size_t)AUDIO_CHANNELS,
               (size_t)AUDIO_CHANNELS * sizeof(int16_t));
        rb->write_index = (rb->write_index + 1) % rb->capacity_frames;
        if (rb->filled_frames < rb->capacity_frames) {
            rb->filled_frames += 1;
        }
    }
    return 0;
}

size_t ring_buffer_filled(const RingBuffer *rb)
{
    return rb ? rb->filled_frames : 0;
}

size_t ring_buffer_copy_tail(const RingBuffer *rb, int16_t *dst, size_t max_frames)
{
    size_t frames;
    size_t start;
    size_t i;

    if (!rb || !rb->data || !dst || max_frames == 0 || rb->filled_frames == 0) {
        return 0;
    }
    frames = max_frames;
    if (frames > rb->filled_frames) {
        frames = rb->filled_frames;
    }
    if (rb->filled_frames < rb->capacity_frames) {
        start = rb->filled_frames - frames;
    } else {
        start = (rb->write_index + rb->capacity_frames - frames) % rb->capacity_frames;
    }
    for (i = 0; i < frames; ++i) {
        size_t src_i = (start + i) % rb->capacity_frames;
        memcpy(dst + i * (size_t)AUDIO_CHANNELS,
               rb->data + src_i * (size_t)AUDIO_CHANNELS,
               (size_t)AUDIO_CHANNELS * sizeof(int16_t));
    }
    return frames;
}
