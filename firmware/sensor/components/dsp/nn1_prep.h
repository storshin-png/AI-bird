#ifndef NN1_PREP_H
#define NN1_PREP_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Вход и выход NN1 по ml/models/nn1_fieldnorm/MODEL_CARD.md (ML-009).
 * Вход (1, 1, 128, 216) int8, scale 2^-5 = 0.03125, zero-point 0, x[m * 216 + t].
 * Выход (1, 2) int8, scale 2^-5 = 0.03125, zero-point 0: [0] no_bird, [1] bird.
 */

#define NN1_INPUT_LEN ((size_t)N_MELS * (size_t)N_FRAMES)
#define NN1_INPUT_EXPONENT (-5)
#define NN1_INPUT_SCALE 0.03125f
#define NN1_OUTPUT_EXPONENT (-5)
#define NN1_OUTPUT_SCALE 0.03125f
#define NN1_OUTPUT_LEN 2
#define NN1_OUT_NO_BIRD 0
#define NN1_OUT_BIRD 1

/* Field-norm: делитель 10 и границы clip. */
#define NN1_FIELDNORM_DIV 10.0f
#define NN1_FIELDNORM_MIN (-3.0f)
#define NN1_FIELDNORM_MAX 4.0f

/*
 * Пороги из карточки ML-009. Прошивка считает решение по INT8-выходу,
 * поэтому режимы field и clip берут пороги столбца INT8.
 * FP32 из карточки: по умолчанию 0.5, поле 0.39, клип 0.85; их можно задать числом threshold=.
 */
#define NN1_DEFAULT_THRESHOLD 0.5f
#define NN1_FIELD_THRESHOLD 0.41f
#define NN1_CLIP_THRESHOLD 0.88f
#define NN1_FIELD_THRESHOLD_FP32 0.39f
#define NN1_CLIP_THRESHOLD_FP32 0.85f

/*
 * Field-norm по мел-полосе, затем квантование.
 * logmel — (128, 216) в порядке x[m * 216 + t], n должно быть NN1_INPUT_LEN.
 *
 *   mu[m]  = (1 / 216) * sum_t s[m, t]
 *   x[m,t] = clip((s[m, t] - mu[m]) / 10, -3, 4)
 *   q      = clamp(floor(x / 0.03125 + 0.5), -128, 127)
 *
 * Среднее и стандартное отклонение всего окна (z-score) не используются.
 * Среднее полосы считается в float32 попарным суммированием, как numpy mean
 * для float32 у field_norm в ml/train_nn1_fieldnorm.py. norm может быть NULL.
 * При неверных аргументах или n != NN1_INPUT_LEN выход не пишется.
 */
void nn1_normalize_quantize(const float *logmel, size_t n, float *norm, int8_t *out);

/* p = 1 / (1 + exp(-(q[1] - q[0]) * 0.03125)) */
float nn1_bird_probability(int8_t q_no_bird, int8_t q_bird);

/*
 * Птица, если (q[1] - q[0]) * 0.03125 > ln(t / (1 - t)).
 * При t = 0.5 это q[1] > q[0], как решение INT8 по умолчанию в карточке.
 * Для порогов 0.41 и 0.88 граница по разности логитов не целая,
 * поэтому строгое сравнение совпадает с условиями карточки >= -11.6 и >= 63.8.
 */
int nn1_is_bird(int8_t q_no_bird, int8_t q_bird, float threshold);

#endif
