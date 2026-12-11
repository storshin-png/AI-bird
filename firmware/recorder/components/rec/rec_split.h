#ifndef REC_SPLIT_H
#define REC_SPLIT_H

#include "rec_wav.h"
#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Нарезка непрерывного потока кадров на файлы ровно по REC_FILE_FRAMES.
 * Следующий файл начинается со следующего кадра после последнего кадра
 * предыдущего: поток не теряет и не повторяет кадры на границе.
 */

#define REC_FILE_FRAMES ((uint32_t)EVENT_WAV_SAMPLES)
#define REC_FILE_BYTES ((uint64_t)REC_WAV_HEADER_BYTES + (uint64_t)REC_FILE_FRAMES * REC_FRAME_BYTES)
/* Запас сверх одного файла: журнал, округление до кластера FAT. */
#define REC_RESERVE_BYTES ((uint64_t)4 * 1024 * 1024)

typedef struct {
    uint64_t stream_frames; /* кадров разложено по файлам с начала сессии */
    uint32_t files_opened;  /* сколько файлов открыто за сессию */
    uint32_t file_index;    /* номер открытого файла, 0 — файл не открыт */
    uint32_t file_frames;   /* кадров в открытом файле */
} RecSplit;

void rec_split_init(RecSplit *s);
/* Открыть следующий файл; возвращает его номер. */
uint32_t rec_split_open(RecSplit *s);
/* Сколько кадров из avail поместить в открытый файл. */
size_t rec_split_take(const RecSplit *s, size_t avail);
void rec_split_advance(RecSplit *s, size_t frames);
int rec_split_full(const RecSplit *s);
/* Номер первого кадра открытого файла в потоке сессии. */
uint64_t rec_split_first(const RecSplit *s);
void rec_split_close(RecSplit *s);
/* Хватит ли места на следующий файл плюс запас. */
int rec_space_ok(uint64_t free_bytes);

#endif
