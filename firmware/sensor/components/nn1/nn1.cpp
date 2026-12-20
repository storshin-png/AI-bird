#include "nn1.h"

#include "nn1_prep.h"

#include <cstdlib>
#include <cstring>

#include "dl_model_base.hpp"
#include "esp_log.h"
#include "sdkconfig.h"

static const char *TAG = "nn1";

extern const uint8_t nn1_model_start[] asm("_binary_nn1_fieldnorm_espdl_start");
extern const uint8_t nn1_model_end[] asm("_binary_nn1_fieldnorm_espdl_end");

static dl::Model *s_model;
static dl::TensorBase *s_in;
static dl::TensorBase *s_out;

static void log_shape(const char *what, dl::TensorBase *t)
{
    char text[48];
    size_t pos = 0;

    text[0] = '\0';
    for (size_t i = 0; i < t->shape.size() && pos + 8 < sizeof text; i++) {
        pos += (size_t)snprintf(text + pos, sizeof text - pos, i ? ",%d" : "%d", t->shape[i]);
    }
    ESP_LOGI(TAG, "%s: (%s) dtype %d exponent %d", what, text, (int)t->dtype, (int)t->exponent);
}

static size_t shape_elements(dl::TensorBase *t)
{
    size_t n = 1;

    for (size_t i = 0; i < t->shape.size(); i++) {
        n *= (size_t)t->shape[i];
    }
    return n;
}

extern "C" int nn1_init(void)
{
    if (s_model) {
        return 0;
    }
    s_model = new dl::Model((const char *)nn1_model_start, fbs::MODEL_LOCATION_IN_FLASH_RODATA);
    if (!s_model) {
        ESP_LOGE(TAG, "модель не загружена");
        return -1;
    }
    std::map<std::string, dl::TensorBase *> inputs = s_model->get_inputs();
    std::map<std::string, dl::TensorBase *> outputs = s_model->get_outputs();
    if (inputs.size() != 1 || outputs.size() != 1) {
        ESP_LOGE(TAG, "ожидался 1 вход и 1 выход, есть %u и %u", (unsigned)inputs.size(), (unsigned)outputs.size());
        return -1;
    }
    s_in = inputs.begin()->second;
    s_out = outputs.begin()->second;
    log_shape("вход", s_in);
    log_shape("выход", s_out);
    if (s_in->dtype != dl::DATA_TYPE_INT8 || shape_elements(s_in) != NN1_INPUT_LEN ||
        (int)s_in->exponent != NN1_INPUT_EXPONENT) {
        ESP_LOGE(TAG, "вход модели не совпал с MODEL_CARD.md: нужен int8 %u, exponent %d", (unsigned)NN1_INPUT_LEN,
                 NN1_INPUT_EXPONENT);
        return -1;
    }
    if (s_out->dtype != dl::DATA_TYPE_INT8 || shape_elements(s_out) != NN1_OUTPUT_LEN ||
        (int)s_out->exponent != NN1_OUTPUT_EXPONENT) {
        ESP_LOGE(TAG, "выход модели не совпал с MODEL_CARD.md: нужен int8 2, exponent %d", NN1_OUTPUT_EXPONENT);
        return -1;
    }
    ESP_LOGI(TAG, "модель %u байт во flash", (unsigned)nn1_model_bytes());
    return 0;
}

extern "C" int nn1_run(const int8_t *input, int8_t out[2])
{
    if (!s_model || !input || !out) {
        return -1;
    }
    memcpy(s_in->data, input, NN1_INPUT_LEN);
    s_model->run();
    const int8_t *q = (const int8_t *)s_out->data;
    out[NN1_OUT_NO_BIRD] = q[NN1_OUT_NO_BIRD];
    out[NN1_OUT_BIRD] = q[NN1_OUT_BIRD];
    return 0;
}

extern "C" size_t nn1_model_bytes(void)
{
    return (size_t)(nn1_model_end - nn1_model_start);
}

#if CONFIG_SENSOR_GOLDEN_SELFTEST

#define GOLDEN_DECL(id)                                                                                                \
    extern const uint8_t golden_in_##id[] asm("_binary_" #id "_input_int8_npy_start");                                 \
    extern const uint8_t golden_in_end_##id[] asm("_binary_" #id "_input_int8_npy_end");                               \
    extern const uint8_t golden_out_##id[] asm("_binary_" #id "_output_int8_npy_start");                               \
    extern const uint8_t golden_out_end_##id[] asm("_binary_" #id "_output_int8_npy_end");

GOLDEN_DECL(00)
GOLDEN_DECL(01)
GOLDEN_DECL(02)
GOLDEN_DECL(03)
GOLDEN_DECL(04)
GOLDEN_DECL(05)
GOLDEN_DECL(06)
GOLDEN_DECL(07)
GOLDEN_DECL(08)
GOLDEN_DECL(09)
GOLDEN_DECL(10)
GOLDEN_DECL(11)
GOLDEN_DECL(12)
GOLDEN_DECL(13)
GOLDEN_DECL(14)
GOLDEN_DECL(15)
GOLDEN_DECL(16)
GOLDEN_DECL(17)
GOLDEN_DECL(18)
GOLDEN_DECL(19)

struct GoldenFile {
    const char *id;
    const uint8_t *in;
    const uint8_t *in_end;
    const uint8_t *out;
    const uint8_t *out_end;
};

#define GOLDEN_ROW(id) {#id, golden_in_##id, golden_in_end_##id, golden_out_##id, golden_out_end_##id}

static const GoldenFile kGolden[] = {
    GOLDEN_ROW(00), GOLDEN_ROW(01), GOLDEN_ROW(02), GOLDEN_ROW(03), GOLDEN_ROW(04), GOLDEN_ROW(05), GOLDEN_ROW(06),
    GOLDEN_ROW(07), GOLDEN_ROW(08), GOLDEN_ROW(09), GOLDEN_ROW(10), GOLDEN_ROW(11), GOLDEN_ROW(12), GOLDEN_ROW(13),
    GOLDEN_ROW(14), GOLDEN_ROW(15), GOLDEN_ROW(16), GOLDEN_ROW(17), GOLDEN_ROW(18), GOLDEN_ROW(19),
};

static bool header_has(const uint8_t *begin, size_t header, const char *needle)
{
    size_t n = strlen(needle);

    for (size_t i = 0; i + n <= header; i++) {
        if (memcmp(begin + i, needle, n) == 0) {
            return true;
        }
    }
    return false;
}

/* Данные .npy после заголовка; NULL, если формат не int8 нужной длины. */
static const int8_t *npy_payload(const uint8_t *begin, const uint8_t *end, size_t expect)
{
    size_t header;
    size_t total = (size_t)(end - begin);

    if (total < 12 || memcmp(begin, "\x93NUMPY", 6) != 0) {
        return NULL;
    }
    if (begin[6] == 1) {
        header = 10u + (size_t)(begin[8] | (begin[9] << 8));
    } else {
        header = 12u + (size_t)(begin[8] | (begin[9] << 8) | (begin[10] << 16) | ((size_t)begin[11] << 24));
    }
    if (header > total || total - header != expect || !header_has(begin, header, "'|i1'")) {
        return NULL;
    }
    return (const int8_t *)(begin + header);
}

extern "C" int nn1_golden_selftest(FILE *csv)
{
    int failures = 0;

    if (!s_model) {
        return -1;
    }
    if (csv) {
        fprintf(csv, "id,expected_no_bird,expected_bird,got_no_bird,got_bird,max_abs_diff,decision_ok\n");
    }
    for (const GoldenFile &g : kGolden) {
        const int8_t *in = npy_payload(g.in, g.in_end, NN1_INPUT_LEN);
        const int8_t *exp = npy_payload(g.out, g.out_end, NN1_OUTPUT_LEN);
        int8_t got[2];
        if (!in || !exp || nn1_run(in, got) != 0) {
            ESP_LOGE(TAG, "golden %s: не прочитан", g.id);
            return -1;
        }
        int d0 = abs((int)got[0] - (int)exp[0]);
        int d1 = abs((int)got[1] - (int)exp[1]);
        int diff = d0 > d1 ? d0 : d1;
        int decision_ok = (got[1] > got[0]) == (exp[1] > exp[0]);
        if (diff > 1 || !decision_ok) {
            failures++;
        }
        ESP_LOGI(TAG, "golden %s: ждали [%d, %d], получили [%d, %d]%s", g.id, exp[0], exp[1], got[0], got[1],
                 (diff > 1 || !decision_ok) ? " РАСХОЖДЕНИЕ" : "");
        if (csv) {
            fprintf(csv, "%s,%d,%d,%d,%d,%d,%d\n", g.id, exp[0], exp[1], got[0], got[1], diff, decision_ok);
        }
    }
    return failures;
}

#else

extern "C" int nn1_golden_selftest(FILE *csv)
{
    (void)csv;
    return -1;
}

#endif
