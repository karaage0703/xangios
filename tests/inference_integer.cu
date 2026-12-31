#include <cassert>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cuda_runtime.h>
#include "gpu.h"
#include "rows.h"
#define XOS_COMPACT 1
static __device__ bool interrupted(int) { return false; }
#include "group.cuh"
#include "palette.cuh"
#include "integer.cuh"

constexpr int rows = 64, cols = 1024;
static void ok(cudaError_t rc) {
    if (rc != cudaSuccess) {
        fprintf(stderr, "%s\n", cudaGetErrorString(rc));
        abort();
    }
}
template <class T> T *alloc(size_t n) {
    T *a;
    ok(cudaMallocManaged(&a, n * sizeof(T)));
    return a;
}
__host__ __device__ static int step(int i, int b, int mode) {
    if (mode == 4)
        return i < 640 ? 32768 : -32768;
    if (mode == 1 && i == 519 && b == 15)
        return 9000000; // Requires four digits but the chunk bound still fits.
    if (mode == 2 && i < 128 && b == 7)
        return 131072; // Fits in three digits but fails the prefix bound.
    if (i % 128 == 41)
        return 234567;
    if (i % 128 == 79)
        return -234567;
    return int((i * 61113U + b * 121901U) % 32768) - 16380;
}
__global__ void acts(int mode) {
    int b = blockIdx.y, i = blockIdx.x * 128 + threadIdx.x;
    int v = step(i, b, mode);
    stream::steps[i][b] = v;
    if (!b)
        stream::single[i] = v;
    atomicAdd(&stream::bound[blockIdx.x][b], abs(v));
}
int main() {
    cudaDeviceProp dev;
    ok(cudaGetDeviceProperties(&dev, 0));
    if (dev.major < 8)
        return 77;
    auto *data = alloc<unsigned>(rows * cols * 10 / 32);
    auto *rom = alloc<unsigned>(1024), *offset = alloc<unsigned>(rows + 1),
         *cell = alloc<unsigned>(rows * 4);
    auto *out = alloc<int>(32 * rows), *error = alloc<int>(1), *retry = alloc<int>(1);
    auto *src = alloc<uint16_t>(rows * cols);
    book::Dict dict{};
    book::Local local{};
    for (int i = 0; i <= 1024; ++i) {
        dict.code[i] = i;
        dict.reverse[i] = i == 1024 ? 0x1afe : unsigned(((126 + (i >> 8)) << 8) + (i & 255));
        if (i < 1024) {
            local.code[i] = i;
            rom[i] = i ? dict.reverse[i] : 0x8080;
        }
    }
    for (int i = 0; i < rows * cols; ++i) {
        int c = i % cols;
        src[i] = c == 0 || c == 127 || c == 128 || c == cols - 1
                     ? 1024
                     : (unsigned(i) * 2654435761u) % 1023 + 1;
    }
    std::vector<unsigned> extra[rows];
    local.pack({src, nullptr, nullptr, nullptr, nullptr, nullptr, rows, cols}, data, dict, extra);
    offset[0] = 0;
    for (int i = 0; i < rows; ++i) {
        assert(extra[i].size() == 4);
        memcpy(cell + 4 * i, extra[i].data(), 4 * sizeof(unsigned));
        offset[i + 1] = 4 * (i + 1);
    }
    book::View w = {data, rom, offset, cell};
    stream::Group g = {};
    for (int i = 0; i < 16; i++)
        g.lane[i] = {nullptr, nullptr, nullptr, nullptr, out + i * rows, out + (i + 16) * rows,
                     rows,    cols};
    for (int mode = 0; mode <= 3; mode++) {
        *error = *retry = 0;
        if (mode == 3)
            cell[4 * rows - 1] = 0x80000000u | (cols - 1);
        stream::reset<<<1, stream::limit / 128>>>();
        acts<<<dim3(cols / 128, 16), 128>>>(mode);
        book::split<<<cols / 64, 32>>>(retry);
        book::integer<<<rows / 32, 128>>>(g, w, error, retry);
        ok(cudaDeviceSynchronize());
        assert(*error == (mode == 3 ? 3 : 0));
        assert(*retry == (mode == 1 || mode == 2));
        if (mode)
            continue;
        for (int k = 0; k < 32; ++k)
            for (int row = 0; row < rows; ++row) {
                long long sum = 0;
                for (int c = 0; c < cols; ++c) {
                    unsigned v = dict.reverse[src[row * cols + c]];
                    sum += step(c, k % 16, 0) * (int((k < 16 ? v >> 8 : v) & 255) - 128);
                    assert(INT_MIN <= sum && sum <= INT_MAX);
                }
                assert(sum == out[k * rows + row]);
            }
    }

    // Arbitrary signed bases and strides, including an entirely flat group.
    for (int i = 0; i < rows * cols; i++) {
        int j = i / 256, k = i % 256;
        int stride = j % 17 ? (13 * j) % 151 + 1 : 0;
        src[i] = uint16_t(-1040 + (k * 31 + j * 23) % 16 * stride);
    }
    assert(book::Grid::pack({src, nullptr, nullptr, nullptr, nullptr, nullptr, rows, cols}, data));
    auto *input = alloc<int>(16 * cols);
    for (int b = 0; b < 16; b++) {
        g.lane[b].table = input + b * cols;
        for (int i = 0; i < cols; i++)
            input[b * cols + i] = step(i, b, 0);
    }
    auto grid = book::View{data, nullptr, nullptr, nullptr};
    for (int mode = 0; mode < 8; ++mode) {
        *error = *retry = 0;
        memset(out, 0, 32 * rows * sizeof(int));
        stream::reset<<<1, stream::limit / 128>>>();
        acts<<<dim3(cols / 128, 16), 128>>>(0);
        if (mode == 0 || mode >= 3) {
            if (mode >= 6)
                book::direct_digits<<<cols / 128, 128>>>(g, retry);
            else
                book::split<<<cols / 64, 32>>>(retry);
            if (mode == 6)
                book::integer<4, 6><<<rows / 8, 192>>>(g, grid, error, retry);
            else if (mode == 3)
                book::integer<4, 8><<<rows / 8, 256>>>(g, grid, error, retry);
            else if (mode == 5 || mode == 7)
                book::integer<4, 2><<<rows / 8, 64>>>(g, grid, error, retry);
            else if (mode == 4)
                book::integer<4, 13><<<rows / 8, 416>>>(g, grid, error, retry);
            else
                book::integer<4><<<rows / 32, 128>>>(g, grid, error, retry);
        } else if (mode == 1)
            book::shared<4, 1, 16><<<rows / 32, 512>>>(g, grid, error, retry);
        else
            book::shared<4, 8, 4, 1, 1, 2><<<rows / 16, 128>>>(g, grid, error, retry);
        ok(cudaDeviceSynchronize());
        assert(!*error && !*retry);
        for (int k = 0; k < 32; ++k) {
            if (mode == 1 && k % 16)
                continue;
            for (int row = 0; row < rows; ++row) {
                long long sum = 0;
                for (int i = 0; i < cols; i++) {
                    int q = int16_t(src[row * cols + i]) + 128;
                    int digit = k < 16 ? q >> 8 : (q & 255) - 128;
                    sum += step(i, k % 16, 0) * digit;
                    assert(INT_MIN <= sum && sum <= INT_MAX);
                }
                assert(sum == out[k * rows + row]);
            }
        }
    }
    // Outside the signed three-digit range even one bad element
    // in the last position must invalidate the full projection.
    for (int v : {-8421504, 8355711, -8421505, 8355712, INT_MIN, INT_MAX}) {
        *retry = 0;
        input[16 * cols - 1] = v;
        book::direct_digits<<<cols / 128, 128>>>(g, retry);
        ok(cudaDeviceSynchronize());
        assert(*retry == (v < -8421504 || v > 8355711));
    }
    *retry = 0;
    // Each section fits. The fifth one overflows before three negative
    // sections bring the total back in range. Require the checked replay.
    for (int i = 0; i < rows * cols; ++i)
        src[i] = 127 * 256;
    assert(book::Grid::pack({src, nullptr, nullptr, nullptr, nullptr, nullptr, rows, cols}, data));
    stream::reset<<<1, stream::limit / 128>>>();
    acts<<<dim3(cols / 128, 16), 128>>>(4);
    book::split<<<cols / 64, 32>>>(retry);
    book::integer<4, 8><<<rows / 8, 256>>>(g, grid, error, retry);
    ok(cudaDeviceSynchronize());
    assert(!*error && *retry == 1);

    // Absent intermediate grid points, two extremes, too many values and
    // an otherwise representable code which would trap in the original ROM.
    for (int i = 0; i < 256; ++i)
        src[i] = i % 3 == 0 ? 300 : i % 3 == 1 ? 200 : 50;
    assert(book::Grid::encode(src, data));
    for (int i = 0; i < 256; ++i)
        src[i] = i % 2 ? INT16_MIN : 32639;
    assert(book::Grid::encode(src, data));
    src[255] = 32640;
    assert(!book::Grid::encode(src, data));
    for (int i = 0; i < 256; ++i)
        src[i] = i % 17;
    assert(!book::Grid::encode(src, data));
}
