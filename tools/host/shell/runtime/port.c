/* Node-API binding for the same bounded, synchronous XSQT port as the board.
 * No instructions or OS callbacks are implemented here. */
#include <stdint.h>
#include <node_api.h>
#include "ports.h"

static int view(napi_env env, napi_value v, napi_typedarray_type want,
                void **data, size_t *length) {
    napi_typedarray_type actual;
    return napi_get_typedarray_info(env, v, &actual, length, data, NULL, NULL) == napi_ok
        && actual == want && *data && *length;
}

static napi_value execute(napi_env env, napi_callback_info info) {
    napi_value args[6], result;
    size_t argc = 6, bytes, words, descriptors = 0;
    uint32_t fuel, count = 0, copies = 0;
    void *image, *ram, *params = NULL;
    struct xos_stage stages[32];
    if (napi_get_cb_info(env, info, &argc, args, NULL, NULL) != napi_ok ||
        (argc < 3 || argc > 6) ||
        ((argc == 4 || argc == 6) &&
         napi_get_value_uint32(env, args[argc - 1], &copies) != napi_ok) ||
        napi_get_value_uint32(env, args[2], &fuel) != napi_ok)
        goto invalid;
    /* Fetch JS values before borrowing any memory that a getter could detach. */
    if (argc >= 5) {
        napi_value arrays[32];
        if (napi_get_array_length(env, args[3], &count) != napi_ok || !count || count > 32)
            goto invalid;
        for (uint32_t i = 0; i < count; ++i)
            if (napi_get_element(env, args[3], i, &arrays[i]) != napi_ok)
                goto invalid;
        if (!view(env, args[4], napi_uint32_array, &params, &descriptors) || descriptors != 3 * count)
            goto invalid;
        const uint32_t *p = params;
        for (uint32_t i = 0; i < count; ++i, p += 3) {
            void *program;
            size_t size;
            if (!view(env, arrays[i], napi_uint8_array, &program, &size))
                goto invalid;
            stages[i] = (struct xos_stage){program, size, p[0], p[1], p[2]};
        }
    }
    if (!view(env, args[0], napi_uint8_array, &image, &bytes) ||
        !view(env, args[1], napi_int32_array, &ram, &words))
        goto invalid;
    int status = (argc == 4 || argc == 6)
        ? xos_app_work(image, bytes, ram, words, fuel, count ? stages : NULL, count, copies)
        : count
        ? xos_chain_work(image, bytes, ram, words, fuel, stages, count)
        : xos_transfer_work(image, bytes, ram, words, fuel);
    if (napi_create_int32(env, status, &result) == napi_ok)
        return result;
invalid:
    napi_throw_type_error(env, NULL, "invalid SUBLEQ memory port");
    return NULL;
}

NAPI_MODULE_INIT() {
    (void)exports;
    napi_value fn;
    if (napi_create_function(env, "execute", NAPI_AUTO_LENGTH, execute, NULL, &fn) != napi_ok)
        return NULL;
    return fn;
}
