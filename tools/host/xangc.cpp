// No compiled-in controller, parser or emitter. Load only the three seeds
// supplied by the caller. The next generation uses the same port and ABI.
#include <iostream>
#include "xang_assemble.hpp"

namespace {
Bytes seed(const fs::path &folder, const char *name) {
    auto raw = read_file(folder / name, 4 + 6 * MAX_INS);
    return single_slot(raw.data(), raw.size());
}

Bytes compile(const fs::path &folder, const fs::path &path) {
    auto root = seed(folder, "assemble.bin");
    auto reader = seed(folder, "read.bin");
    auto emitter = seed(folder, "emit.bin");
    return xang::assemble(path, nullptr, root.data(), root.size(), reader.data(), reader.size(),
                          emitter.data(), emitter.size());
}
} // namespace

int main(int argc, char **argv) try {
    require(argc == 4 || argc == 5, "xangc SEED_DIR SOURCE.xang OUTPUT.bin [TABLE.xsqt]");
    require(!fs::exists(argv[3]) && (argc == 4 || !fs::exists(argv[4])),
            "use fresh output paths");
    auto image = compile(argv[1], argv[2]);
    save(argv[3], program(image.data(), 0), word(image.data() + 16));
    if (argc == 5)
        save(argv[4], image.data(), image.size());
    return 0;
} catch (const std::exception &e) {
    std::cerr << e.what() << "\n";
    return 1;
}
