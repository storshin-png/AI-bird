#ifndef NN1_H
#define NN1_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * NN1 INT8 через ESP-DL. Модель ml/models/nn1_fieldnorm/nn1_fieldnorm.espdl вшита во flash
 * приложения (rodata). Вход после field-norm и выход — nn1_prep.h.
 */

/* Загрузить модель и сверить вход/выход с MODEL_CARD.md. 0 — успех. */
int nn1_init(void);
/* input — NN1_INPUT_LEN байт int8, out — [no_bird, bird]. 0 — успех. */
int nn1_run(const int8_t *input, int8_t out[2]);
size_t nn1_model_bytes(void);
/*
 * Прогон 20 golden vectors (CONFIG_SENSOR_GOLDEN_SELFTEST): вход NN_input_int8,
 * сравнение с NN_output_int8. Строки CSV в csv, если не NULL.
 * Возврат: число окон с расхождением больше 1 разряда или с другим решением;
 * -1 — самопроверка не собрана или сбой.
 */
int nn1_golden_selftest(FILE *csv);

#ifdef __cplusplus
}
#endif

#endif
