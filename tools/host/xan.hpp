// The host transports decimal words and validates the standalone program.
#pragma once
#include <cstdio>

static void xan(int argc, char **argv) {
    require(argc == 4, "xang xan SOURCE.xan OUTPUT.bin");
    constexpr int words = 64, limit = 17 * words, output = 256;
    auto source = read_file(argv[2], 3 * words + 1);
    if (!source.empty() && source.back() == '\n')
        source.pop_back();
    require(!source.empty() && source.size() % 3 == 0 &&
            source.find_first_not_of("0123456789") == std::string::npos,
            "expected 1 to 64 three-digit xan words");

    Memory ram(output + 3 * limit);
    ram[24] = source.size() / 3;
    for (int i = 0; i < ram[24]; ++i) {
        const char *p = source.data() + 3 * i;
        ram[25 + i] = 100 * (p[0] - '0') + 10 * (p[1] - '0') + (p[2] - '0');
    }
    int status = xos_transfer_work(fw_xan, sizeof(fw_xan), ram.data(), ram.size(), 30000);
    require(status != XOS_TRANSFER_REJECT, "invalid xan program");
    require(!status, "SUBLEQ status " + std::to_string(status));

    int n = ram[89];
    require(n > 0 && n <= limit, "xan instruction count");
    auto raw = encode_program(&ram[output], n);
    single_slot(raw.data(), raw.size());

    // Exclusive creation also rejects dangling symlinks and racing writers.
    auto out = std::fopen(argv[3], "wbx");
    require(out != nullptr, "use a fresh output path");
    auto written = std::fwrite(raw.data(), 1, raw.size(), out);
    require(std::fclose(out) == 0 && written == raw.size(), "write xan output");
}
