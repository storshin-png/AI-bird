#include "rec_ring.h"

#include <string.h>

#define LOAD_ACQ(p) __atomic_load_n((p), __ATOMIC_ACQUIRE)
#define STORE_REL(p, v) __atomic_store_n((p), (v), __ATOMIC_RELEASE)

int rec_ring_init(RecRing *r, int16_t *storage, uint32_t cap_frames)
{
    if (!r || !storage || cap_frames == 0 || (cap_frames & (cap_frames - 1)) != 0) {
        return -1;
    }
    r->pcm = storage;
    r->cap_frames = cap_frames;
    r->head = 0;
    r->tail = 0;
    r->dropped_frames = 0;
    return 0;
}

size_t rec_ring_push(RecRing *r, const int16_t *frames, size_t count)
{
    uint32_t head = r->head;
    uint32_t tail = LOAD_ACQ(&r->tail);
    uint32_t room = r->cap_frames - (head - tail);
    uint32_t put = count < room ? (uint32_t)count : room;
    uint32_t at = head & (r->cap_frames - 1);
    uint32_t first = r->cap_frames - at;
    size_t frame_samples = (size_t)AUDIO_CHANNELS;

    if (first > put) {
        first = put;
    }
    memcpy(r->pcm + (size_t)at * frame_samples, frames, (size_t)first * frame_samples * sizeof(int16_t));
    if (put > first) {
        memcpy(r->pcm, frames + (size_t)first * frame_samples,
               (size_t)(put - first) * frame_samples * sizeof(int16_t));
    }
    STORE_REL(&r->head, head + put);
    if (put < count) {
        STORE_REL(&r->dropped_frames, r->dropped_frames + (uint32_t)(count - put));
    }
    return put;
}

size_t rec_ring_peek(const RecRing *r, const int16_t **out)
{
    uint32_t head = LOAD_ACQ(&r->head);
    uint32_t tail = r->tail;
    uint32_t used = head - tail;
    uint32_t at = tail & (r->cap_frames - 1);
    uint32_t contig = r->cap_frames - at;

    *out = r->pcm + (size_t)at * (size_t)AUDIO_CHANNELS;
    return used < contig ? used : contig;
}

void rec_ring_consume(RecRing *r, size_t count)
{
    STORE_REL(&r->tail, r->tail + (uint32_t)count);
}

uint32_t rec_ring_used(const RecRing *r)
{
    return LOAD_ACQ(&r->head) - LOAD_ACQ(&r->tail);
}

uint32_t rec_ring_dropped(const RecRing *r)
{
    return LOAD_ACQ(&r->dropped_frames);
}
