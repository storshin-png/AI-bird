#include "rec_wav.h"

#include <stdio.h>
#include <string.h>

static void write_u16(unsigned char *dst, uint16_t value)
{
    dst[0] = (unsigned char)(value & 0xff);
    dst[1] = (unsigned char)((value >> 8) & 0xff);
}

static void write_u32(unsigned char *dst, uint32_t value)
{
    dst[0] = (unsigned char)(value & 0xff);
    dst[1] = (unsigned char)((value >> 8) & 0xff);
    dst[2] = (unsigned char)((value >> 16) & 0xff);
    dst[3] = (unsigned char)((value >> 24) & 0xff);
}

void rec_wav_header(unsigned char out[REC_WAV_HEADER_BYTES], uint32_t frames)
{
    uint32_t data_bytes = frames * (uint32_t)REC_FRAME_BYTES;

    memset(out, 0, REC_WAV_HEADER_BYTES);
    memcpy(out, "RIFF", 4);
    write_u32(out + 4, 36u + data_bytes);
    memcpy(out + 8, "WAVE", 4);
    memcpy(out + 12, "fmt ", 4);
    write_u32(out + 16, 16);
    write_u16(out + 20, 1);
    write_u16(out + 22, AUDIO_CHANNELS);
    write_u32(out + 24, SAMPLE_RATE);
    write_u32(out + 28, SAMPLE_RATE * (uint32_t)REC_FRAME_BYTES);
    write_u16(out + 32, REC_FRAME_BYTES);
    write_u16(out + 34, 16);
    memcpy(out + 36, "data", 4);
    write_u32(out + 40, data_bytes);
}

int rec_wav_name(char *out, size_t size, const char *dir, uint32_t index, const char *ext)
{
    int n = snprintf(out, size, "%s/r%06u.%s", dir, (unsigned)index, ext);

    return (n > 0 && (size_t)n < size) ? 0 : -1;
}
