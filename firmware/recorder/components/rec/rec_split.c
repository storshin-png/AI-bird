#include "rec_split.h"

void rec_split_init(RecSplit *s)
{
    s->stream_frames = 0;
    s->files_opened = 0;
    s->file_index = 0;
    s->file_frames = 0;
}

uint32_t rec_split_open(RecSplit *s)
{
    s->files_opened++;
    s->file_index = s->files_opened;
    s->file_frames = 0;
    return s->file_index;
}

size_t rec_split_take(const RecSplit *s, size_t avail)
{
    size_t room;

    if (s->file_index == 0 || s->file_frames >= REC_FILE_FRAMES) {
        return 0;
    }
    room = (size_t)(REC_FILE_FRAMES - s->file_frames);
    return avail < room ? avail : room;
}

void rec_split_advance(RecSplit *s, size_t frames)
{
    s->file_frames += (uint32_t)frames;
    s->stream_frames += frames;
}

int rec_split_full(const RecSplit *s)
{
    return (s->file_index != 0 && s->file_frames == REC_FILE_FRAMES) ? 1 : 0;
}

uint64_t rec_split_first(const RecSplit *s)
{
    return s->stream_frames - s->file_frames;
}

void rec_split_close(RecSplit *s)
{
    s->file_index = 0;
    s->file_frames = 0;
}

int rec_space_ok(uint64_t free_bytes)
{
    return free_bytes >= REC_FILE_BYTES + REC_RESERVE_BYTES ? 1 : 0;
}
