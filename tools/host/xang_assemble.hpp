// Both the standalone assembler and the app terminal run the same three stages.
#pragma once
#include "xang_image.hpp"

namespace xang {
constexpr int EMIT_WORDS = INS_TABLE + 3 * MAX_INS + 2 * MAX_OPS + 4;
constexpr int SIZE = EMIT_WORDS, LINE = SIZE + 1, SRC = SIZE + 3;
constexpr int LIMIT = 65536, WORDS = SRC + LIMIT + 2 + 3 * 720;

inline Bytes assemble(const fs::path &path, const char *audit,
                      const byte *root, size_t root_size,
                      const byte *reader, size_t reader_size,
                      const byte *emitter, size_t emitter_size) {
    const xos_stage stages[] = {
        {reader, reader_size, 0, WORDS, 10000000},
        {emitter, emitter_size, 0, EMIT_WORDS, 1200000},
    };
    Memory ram(WORDS);
    auto source = read_file(path, LIMIT);
    ram[SIZE] = source.size();
    for (size_t i = 0; i < source.size(); ++i)
        ram[SRC + i] = static_cast<unsigned char>(source[i]);

    int rc = xos_chain_work(root, root_size, ram.data(), ram.size(), 64,
                            stages, std::size(stages));
    require(!rc, path.string() + " line " + std::to_string(ram[LINE]) +
                 " SUBLEQ status " + std::to_string(rc));
    return control(ram.data(), audit);
}
} // namespace xang
