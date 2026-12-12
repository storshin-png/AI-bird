#ifndef EVENT_MERGE_H
#define EVENT_MERGE_H

#include "window_contract.h"

#include <stdint.h>

/*
 * Склейка срабатываний NN1 в события.
 * Событие — WAV ровно EVENT_WAV_SAMPLES кадров. Начало — начало окна-триггера
 * минус PRE_ROLL_SAMPLES, но не раньше конца предыдущего события: звук
 * в двух событиях не повторяется.
 * Окно «птица», начавшееся внутри открытого события, вливается в него.
 * Событие закрывается, когда приходит окно, начавшееся не раньше его конца:
 * после этого в него уже ничего не попадёт.
 */

#define EVENT_STEP_OPEN 1
#define EVENT_STEP_MERGE 2
#define EVENT_STEP_SEAL 4

typedef struct {
    uint32_t index;          /* номер события в сессии, с 1 */
    uint64_t start_frame;    /* первый кадр WAV в потоке сессии */
    uint64_t end_frame;      /* start_frame + EVENT_WAV_SAMPLES */
    uint64_t trigger_frame;  /* начало первого окна «птица» */
    uint32_t first_window;
    uint32_t last_window;
    uint32_t bird_windows;   /* окон «птица» внутри события */
    float max_probability;
} EventInfo;

typedef struct {
    int active;
    EventInfo cur;
    uint32_t opened;
    uint64_t last_end;
} EventMerge;

void event_merge_init(EventMerge *m);
/*
 * Одно окно. Возвращает сумму флагов EVENT_STEP_*.
 * SEAL: прежнее событие закрыто, его итог в *sealed. OPEN: новое событие в m->cur.
 */
int event_merge_step(EventMerge *m, uint32_t window_index, uint64_t window_start, int is_bird, float probability,
                     EventInfo *sealed);
/* Закрыть открытое событие принудительно (конец записи на хосте). 1 — было что закрыть. */
int event_merge_flush(EventMerge *m, EventInfo *sealed);

#endif
