#include "event_merge.h"

#include <string.h>

void event_merge_init(EventMerge *m)
{
    memset(m, 0, sizeof(*m));
}

int event_merge_step(EventMerge *m, uint32_t window_index, uint64_t window_start, int is_bird, float probability,
                     EventInfo *sealed)
{
    int flags = 0;

    if (m->active && window_start >= m->cur.end_frame) {
        if (sealed) {
            *sealed = m->cur;
        }
        m->last_end = m->cur.end_frame;
        m->active = 0;
        flags |= EVENT_STEP_SEAL;
    }
    if (!is_bird) {
        return flags;
    }
    if (m->active) {
        m->cur.last_window = window_index;
        m->cur.bird_windows++;
        if (probability > m->cur.max_probability) {
            m->cur.max_probability = probability;
        }
        return flags | EVENT_STEP_MERGE;
    }

    m->opened++;
    memset(&m->cur, 0, sizeof(m->cur));
    m->cur.index = m->opened;
    m->cur.start_frame = window_start > (uint64_t)PRE_ROLL_SAMPLES ? window_start - (uint64_t)PRE_ROLL_SAMPLES : 0;
    if (m->cur.start_frame < m->last_end) {
        m->cur.start_frame = m->last_end;
    }
    m->cur.end_frame = m->cur.start_frame + (uint64_t)EVENT_WAV_SAMPLES;
    m->cur.trigger_frame = window_start;
    m->cur.first_window = window_index;
    m->cur.last_window = window_index;
    m->cur.bird_windows = 1;
    m->cur.max_probability = probability;
    m->active = 1;
    return flags | EVENT_STEP_OPEN;
}

int event_merge_flush(EventMerge *m, EventInfo *sealed)
{
    if (!m->active) {
        return 0;
    }
    if (sealed) {
        *sealed = m->cur;
    }
    m->last_end = m->cur.end_frame;
    m->active = 0;
    return 1;
}
