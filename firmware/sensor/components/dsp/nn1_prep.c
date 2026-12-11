#include "nn1_prep.h"

#include <math.h>

void nn1_normalize_quantize(const float *logmel, size_t n, float *norm, int8_t *out)
{
    double sum = 0.0;
    double sq = 0.0;
    float mean;
    float std;
    int scale_by_std;
    size_t i;

    if (!logmel || !out || n == 0) {
        return;
    }
    for (i = 0; i < n; i++) {
        sum += (double)logmel[i];
    }
    mean = (float)(sum / (double)n);
    for (i = 0; i < n; i++) {
        double d = (double)(logmel[i] - mean);
        sq += d * d;
    }
    std = (float)sqrt(sq / (double)n);
    scale_by_std = std > 1e-8f;

    for (i = 0; i < n; i++) {
        float x = logmel[i] - mean;
        float v;
        if (scale_by_std) {
            x = x / std;
        }
        if (norm) {
            norm[i] = x;
        }
        v = x / 0.03125f + 0.5f;
        v = (float)floor((double)v);
        if (v < -128.0f) {
            v = -128.0f;
        } else if (v > 127.0f) {
            v = 127.0f;
        }
        out[i] = (int8_t)v;
    }
}

float nn1_bird_probability(int8_t q_no_bird, int8_t q_bird)
{
    double logit = (double)((int)q_bird - (int)q_no_bird) * 0.0625;

    return (float)(1.0 / (1.0 + exp(-logit)));
}

int nn1_is_bird(int8_t q_no_bird, int8_t q_bird, float threshold)
{
    double logit = (double)((int)q_bird - (int)q_no_bird) * 0.0625;

    if (!(threshold > 0.0f && threshold < 1.0f)) {
        threshold = NN1_DEFAULT_THRESHOLD;
    }
    return logit > log((double)threshold / (1.0 - (double)threshold)) ? 1 : 0;
}
