#ifndef NN1_PREP_H
#define NN1_PREP_H

#include "window_contract.h"

#include <stddef.h>
#include <stdint.h>

/*
 * Вход и выход NN1 по ml/models/nn1_int8/MODEL_CARD.md.
 * Вход (1, 1, 128, 216) int8, scale 2^-5, zero-point 0, x[m * 216 + t].
 * Выход (1, 2) int8, scale 2^-4: [0] no_bird, [1] bird.
 */

#define NN1_INPUT_LEN ((size_t)N_MELS * (size_t)N_FRAMES)
#define NN1_INPUT_EXPONENT (-5)
#define NN1_OUTPUT_EXPONENT (-4)
#define NN1_OUTPUT_LEN 2
#define NN1_OUT_NO_BIRD 0
#define NN1_OUT_BIRD 1
#define NN1_DEFAULT_THRESHOLD 0.5f

/*
 * z-score по всему окну (ddof 0; std <= 1e-8 — только центрирование),
 * затем q = clamp(floor(x / 0.03125 + 0.5), -128, 127).
 * Арифметика float32 как в numpy у ml/quantize_nn1_int8.py; norm может быть NULL.
 */
void nn1_normalize_quantize(const float *logmel, size_t n, float *norm, int8_t *out);

/* p = 1 / (1 + exp(-(q[1] - q[0]) * 0.0625)) */
float nn1_bird_probability(int8_t q_no_bird, int8_t q_bird);

/* Птица, если (q[1] - q[0]) * 0.0625 > ln(t / (1 - t)); при t = 0.5 это q[1] > q[0]. */
int nn1_is_bird(int8_t q_no_bird, int8_t q_bird, float threshold);

#endif
