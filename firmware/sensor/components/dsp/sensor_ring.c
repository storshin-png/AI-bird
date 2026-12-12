#include "sensor_ring.h"

#include <string.h>

#if defined(__GNUC__) && !defined(__TINYC__)
#define LOAD_ACQ(p) __atomic_load_n((p), __ATOMIC_ACQUIRE)
#define STORE_REL(p, v) __atomic_store_n((p), (v), __ATOMIC_RELEASE)
#else
#define LOAD_ACQ(p) (*(volatile const uint32_t *)(p))
#define STORE_REL(p, v) (*(volatile uint32_t *)(p) = (v))
#endif

int sring_init(SensorRing *r, int16_t *storage, uint32_t cap_frames)
{
    if (!r || !storage || cap_frames <= 2u * SRING_MAX_PUSH || (cap_frames & (cap_frames - 1u)) != 0) {
        return -1;
    }
    r->pcm = storage;
    r->cap_frames = cap_frames;
    r->head = 0;
    return 0;
}

void sring_push(SensorRing *r, const int16_t *frames, size_t count)
{
    uint32_t head = r->head;
    uint32_t at = head & (r->cap_frames - 1u);
    uint32_t first = r->cap_frames - at;
    size_t frame_samples = (size_t)AUDIO_CHANNELS;

    if (count > SRING_MAX_PUSH) {
        count = SRING_MAX_PUSH;
    }
    if (first > (uint32_t)count) {
        first = (uint32_t)count;
    }
    memcpy(r->pcm + (size_t)at * frame_samples, frames, (size_t)first * frame_samples * sizeof(int16_t));
    if ((uint32_t)count > first) {
        memcpy(r->pcm, frames + (size_t)first * frame_samples,
               ((size_t)count - first) * frame_samples * sizeof(int16_t));
    }
    STORE_REL(&r->head, head + (uint32_t)count);
}

uint64_t sring_total(const SensorRing *r, uint64_t at)
{
    uint32_t head = LOAD_ACQ(&r->head);
    int32_t ahead = (int32_t)(head - (uint32_t)at);

    return (uint64_t)((int64_t)at + ahead);
}

uint64_t sring_oldest(const SensorRing *r, uint64_t at)
{
    uint64_t total = sring_total(r, at);
    uint64_t keep = (uint64_t)r->cap_frames - SRING_MAX_PUSH;

    return total > keep ? total - keep : 0;
}

static int check_range(const SensorRing *r, uint64_t start, uint32_t frames)
{
    if (sring_total(r, start) < start + frames) {
        return SRING_NOT_READY;
    }
    if (start < sring_oldest(r, start)) {
        return SRING_LOST;
    }
    return SRING_OK;
}

int sring_read(const SensorRing *r, uint64_t start, int16_t *dst, uint32_t frames)
{
    size_t frame_samples = (size_t)AUDIO_CHANNELS;
    uint32_t at = (uint32_t)start & (r->cap_frames - 1u);
    uint32_t first = r->cap_frames - at;
    int rc = check_range(r, start, frames);

    if (rc != SRING_OK) {
        return rc;
    }
    if (first > frames) {
        first = frames;
    }
    memcpy(dst, r->pcm + (size_t)at * frame_samples, (size_t)first * frame_samples * sizeof(int16_t));
    if (frames > first) {
        memcpy(dst + (size_t)first * frame_samples, r->pcm, (size_t)(frames - first) * frame_samples * sizeof(int16_t));
    }
    return start < sring_oldest(r, start) ? SRING_LOST : SRING_OK;
}

int sring_read_mono(const SensorRing *r, uint64_t start, float *dst, uint32_t frames)
{
    uint32_t mask = r->cap_frames - 1u;
    uint32_t i;
    int rc = check_range(r, start, frames);

    if (rc != SRING_OK) {
        return rc;
    }
    for (i = 0; i < frames; i++) {
        const int16_t *f = r->pcm + (size_t)(((uint32_t)start + i) & mask) * (size_t)AUDIO_CHANNELS;
        int32_t sum = (int32_t)f[CH_N] + (int32_t)f[CH_E] + (int32_t)f[CH_S] + (int32_t)f[CH_W];
        dst[i] = (float)sum / 131072.0f;
    }
    return start < sring_oldest(r, start) ? SRING_LOST : SRING_OK;
}
