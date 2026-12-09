#include "event_wav.h"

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

int event_capture_begin(EventCapture *ev, int16_t *storage)
{
    if (!ev || !storage) {
        return -1;
    }
    ev->pcm = storage;
    ev->frames_written = 0;
    memset(storage, 0, (size_t)EVENT_WAV_SAMPLES * (size_t)AUDIO_CHANNELS * sizeof(int16_t));
    return 0;
}

int event_capture_seed_preroll(EventCapture *ev, const int16_t *preroll, size_t frames)
{
    size_t use;

    if (!ev || !ev->pcm || (!preroll && frames > 0)) {
        return -1;
    }
    use = frames;
    if (use > PRE_ROLL_SAMPLES) {
        use = PRE_ROLL_SAMPLES;
    }
    if (use > EVENT_WAV_SAMPLES) {
        use = EVENT_WAV_SAMPLES;
    }
    memcpy(ev->pcm, preroll, use * (size_t)AUDIO_CHANNELS * sizeof(int16_t));
    ev->frames_written = use;
    return 0;
}

int event_capture_append(EventCapture *ev, const int16_t *interleaved, size_t frames)
{
    size_t room;
    size_t use;

    if (!ev || !ev->pcm || (!interleaved && frames > 0)) {
        return -1;
    }
    if (ev->frames_written >= EVENT_WAV_SAMPLES) {
        return 0;
    }
    room = EVENT_WAV_SAMPLES - ev->frames_written;
    use = frames < room ? frames : room;
    memcpy(ev->pcm + ev->frames_written * (size_t)AUDIO_CHANNELS, interleaved,
           use * (size_t)AUDIO_CHANNELS * sizeof(int16_t));
    ev->frames_written += use;
    return 0;
}

int event_capture_complete(const EventCapture *ev)
{
    return (ev && ev->pcm && ev->frames_written == EVENT_WAV_SAMPLES) ? 1 : 0;
}

int event_wav_write(const char *path, const int16_t *pcm, size_t frames)
{
    unsigned char header[44];
    uint32_t data_bytes;
    FILE *file;
    size_t wrote;
    size_t sample_count;

    if (!path || !pcm || frames == 0) {
        return -1;
    }
    data_bytes = (uint32_t)frames * (uint32_t)AUDIO_CHANNELS * 2u;
    sample_count = frames * (size_t)AUDIO_CHANNELS;

    memset(header, 0, sizeof header);
    memcpy(header, "RIFF", 4);
    write_u32(header + 4, 36u + data_bytes);
    memcpy(header + 8, "WAVE", 4);
    memcpy(header + 12, "fmt ", 4);
    write_u32(header + 16, 16);
    write_u16(header + 20, 1);
    write_u16(header + 22, AUDIO_CHANNELS);
    write_u32(header + 24, SAMPLE_RATE);
    write_u32(header + 28, SAMPLE_RATE * AUDIO_CHANNELS * 2u);
    write_u16(header + 32, AUDIO_CHANNELS * 2u);
    write_u16(header + 34, 16);
    memcpy(header + 36, "data", 4);
    write_u32(header + 40, data_bytes);

    file = fopen(path, "wb");
    if (!file) {
        return -1;
    }
    wrote = fwrite(header, 1, sizeof header, file);
    if (wrote == sizeof header) {
        wrote = fwrite(pcm, sizeof(int16_t), sample_count, file);
    } else {
        wrote = 0;
    }
    if (fclose(file) != 0 || wrote != sample_count) {
        return -1;
    }
    return 0;
}
