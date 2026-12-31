// Shared I/O and image verification for the two development terminals.
#pragma once
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

extern "C" {
#include "../../adapters/arch/table_internal.h"
}

// Stable xang record layout. Also consumed by the SUBLEQ emitter.
constexpr int OP_COUNT = 24, INS_COUNT = 25, OP_TABLE = 80, INS_TABLE = 65536;
constexpr int MAX_OPS = 720, MAX_INS = 65535;
enum XangOp {
    OP_SET, OP_LOAD, OP_STORE, OP_LE, OP_EQ, OP_GOTO, OP_OK, OP_FAIL, OP_COPY, OP_RESET, OP_CALL
};

using Bytes = std::vector<byte>;
using Memory = std::vector<xos_cell>;
namespace fs = std::filesystem;

static void require(bool ok, const std::string &what) {
    if (!ok)
        throw std::runtime_error(what);
}

#include "xang_check.hpp"

static std::string read_file(const fs::path &name, size_t limit) {
    std::ifstream in(name, std::ios::binary | std::ios::ate);
    auto n = in.tellg();
    require(n >= 0 && size_t(n) <= limit, "input file or size");
    std::string input(n, '\0');
    require(bool(in.seekg(0).read(input.data(), n)), "read");
    return input;
}

static void save(const fs::path &name, const void *data, size_t n) {
    std::ofstream out(name, std::ios::binary);
    out.write(static_cast<const char *>(data), n);
    out.close();
    require(bool(out), "write " + name.string());
}

static Bytes single_slot(const void *raw, unsigned bytes) {
    Bytes table(20 + ((bytes + 3) & ~3u));
    const unsigned header[] = {0x54515358, 1, 1, 20, bytes};
    std::memcpy(table.data(), header, 20);
    std::memcpy(table.data() + 20, raw, bytes);
    require(validate(table.data(), table.size()) == 1, "invalid XSQT");
    return table;
}

// Encode the counted, little-endian SUBLEQ format used by both emitters.
static std::string encode_program(const xos_cell *triples, int n) {
    std::string raw(4 + 6 * n, '\0');
    std::memcpy(raw.data(), &n, 4);
    for (int i = 0; i < 3 * n; ++i) {
        unsigned v = triples[i];
        require(v <= 65535, "instruction field");
        raw[4 + 2 * i] = static_cast<char>(v);
        raw[5 + 2 * i] = static_cast<char>(v >> 8);
    }
    return raw;
}

// Audit exactly the bytes sent to the output file and the next controller.
static Bytes control(const xos_cell *ir, const char *audit) {
    int n = ir[INS_COUNT];
    require(n > 0 && n <= MAX_INS, "instruction count");
    unsigned bytes = 4 + 6 * n;
    auto raw = audit ? read_file(audit, bytes) : encode_program(ir + INS_TABLE, n);
    require(raw.size() == bytes, "control size");
    auto table = single_slot(raw.data(), bytes);
    proof::check(ir, program(table.data(), 0));
    return table;
}
