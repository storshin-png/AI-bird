#ifndef REC_WAV_H
#define REC_WAV_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

#define REC_WAV_HEADER_BYTES 44
#define REC_FRAME_BYTES ((AUDIO_CHANNELS) * 2)

/* PCM 16 бит, AUDIO_CHANNELS каналов, SAMPLE_RATE. Размеры — под frames кадров. */
void rec_wav_header(unsigned char out[REC_WAV_HEADER_BYTES], uint32_t frames);

/* "<dir>/r000001.wav", ext без точки. 0 — успех. */
int rec_wav_name(char *out, size_t size, const char *dir, uint32_t index, const char *ext);

#endif
