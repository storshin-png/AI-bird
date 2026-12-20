#include "nn1_prep.h"

#include <math.h>

/*
 * Сумма float32 в том же порядке, что numpy.sum / ndarray.mean:
 * до 8 элементов — подряд; до 128 — восемь частичных сумм;
 * длиннее — две половины, граница кратна 8. Так среднее полосы
 * совпадает с mu[m] из golden vectors ML-009 побитово.
 */
static float pairwise_sum(const float *a, size_t n)
{
    size_t i;
    float res;

    if (n < 8) {
        res = 0.0f;
        for (i = 0; i < n; i++) {
            res += a[i];
        }
        return res;
    }
    if (n <= 128) {
        float r[8];

        for (i = 0; i < 8; i++) {
            r[i] = a[i];
        }
        i = 8;
        while (i < n - (n % 8)) {
            size_t j;
            for (j = 0; j < 8; j++) {
                r[j] += a[i + j];
            }
            i += 8;
        }
        res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while (i < n) {
            res += a[i];
            i++;
        }
        return res;
    }
    {
        size_t half = n / 2;
        half -= half % 8;
        return pairwise_sum(a, half) + pairwise_sum(a + half, n - half);
    }
}

void nn1_normalize_quantize(const float *logmel, size_t n, float *norm, int8_t *out)
{
    size_t m;
    size_t t;

    if (!logmel || !out || n != NN1_INPUT_LEN) {
        return;
    }
    for (m = 0; m < (size_t)N_MELS; m++) {
        const float *band = logmel + m * (size_t)N_FRAMES;
        float mean = pairwise_sum(band, (size_t)N_FRAMES) / (float)N_FRAMES;

        for (t = 0; t < (size_t)N_FRAMES; t++) {
            size_t i = m * (size_t)N_FRAMES + t;
            float x = (band[t] - mean) / NN1_FIELDNORM_DIV;
            float v;

            if (x < NN1_FIELDNORM_MIN) {
                x = NN1_FIELDNORM_MIN;
            } else if (x > NN1_FIELDNORM_MAX) {
                x = NN1_FIELDNORM_MAX;
            }
            if (norm) {
                norm[i] = x;
            }
            v = x / NN1_INPUT_SCALE + 0.5f;
            v = (float)floor((double)v);
            if (v < -128.0f) {
                v = -128.0f;
            } else if (v > 127.0f) {
                v = 127.0f;
            }
            out[i] = (int8_t)v;
        }
    }
}

float nn1_bird_probability(int8_t q_no_bird, int8_t q_bird)
{
    double logit = (double)((int)q_bird - (int)q_no_bird) * (double)NN1_OUTPUT_SCALE;

    return (float)(1.0 / (1.0 + exp(-logit)));
}

int nn1_is_bird(int8_t q_no_bird, int8_t q_bird, float threshold)
{
    double logit = (double)((int)q_bird - (int)q_no_bird) * (double)NN1_OUTPUT_SCALE;

    if (!(threshold > 0.0f && threshold < 1.0f)) {
        threshold = NN1_DEFAULT_THRESHOLD;
    }
    return logit > log((double)threshold / (1.0 - (double)threshold)) ? 1 : 0;
}
