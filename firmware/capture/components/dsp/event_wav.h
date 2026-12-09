#ifndef EVENT_WAV_H
#define EVENT_WAV_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Событие: 10 с, 4 канала, 16 бит, 44.1 кГц.
 * Начало события = pre-roll из кольца + последующий поток до EVENT_WAV_SAMPLES.
 */

typedef struct {
    int16_t *pcm;           /* interleaved, EVENT_WAV_SAMPLES * AUDIO_CHANNELS */
    size_t frames_written;  /* сколько кадров уже собрано */
} EventCapture;

int event_capture_begin(EventCapture *ev, int16_t *storage);
/* Кладёт pre-roll из кольца в начало события. */
int event_capture_seed_preroll(EventCapture *ev, const int16_t *preroll, size_t frames);
int event_capture_append(EventCapture *ev, const int16_t *interleaved, size_t frames);
int event_capture_complete(const EventCapture *ev);
int event_wav_write(const char *path, const int16_t *pcm, size_t frames);

#endif
