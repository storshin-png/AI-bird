#ifndef LOG_MEL_H
#define LOG_MEL_H

#include <stddef.h>
#include <stdint.h>

/*
 * Log-mel окна как ml/generate_spectrograms.py (librosa 0.11):
 * STFT n_fft 1024, hop 512, периодический Hann, center=True с нулями,
 * 128 мел-полос Slaney, power_to_db(ref=max, top_db=80).
 * Вход — моно float в шкале librosa.load (int16 / 32768).
 * Выход — out[m * N_FRAMES + t], дБ в [-80; 0].
 */

typedef struct LogMel LogMel;

int log_mel_init(LogMel **out);
void log_mel_free(LogMel *state);
int log_mel_compute(LogMel *state, const float *mono, size_t n_samples, float *out);

#endif
