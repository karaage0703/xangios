// Development terminal. Transport UTF-8, immutable images, event words and PNG.
#include <algorithm>
#include <charconv>
#include <codecvt>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <locale>
#include <stdexcept>
#include <vector>
#include <zlib.h>

#include "xang_assemble.hpp"
#include "firmware.hpp"
#include "layout.hpp"
#include "xan.hpp"

static int integer(const char *s) {
    int v;
    const char *end = s + std::strlen(s);
    auto result = std::from_chars(s, end, v);
    require(result.ec == std::errc() && result.ptr == end, "invalid input word");
    return v;
}

static int input(const std::string &s, xos_cell *dest, size_t max) {
    std::wstring_convert<std::codecvt_utf8<char32_t>, char32_t> utf;
    auto chars = utf.from_bytes(s);
    require(utf.converted() == s.size() && chars.size() <= max, "input length or UTF-8");
    for (char32_t c : chars) {
        require(c < 0xd800 || c > 0xdfff, "invalid Unicode scalar");
        *dest++ = c;
    }
    return chars.size();
}

template<size_t N>
static void run(const byte (&image)[N], xos_cell *mem, size_t size,
                const xos_stage *stages, size_t count) {
    int status = xos_chain_work(image, N, mem, size, 4096, stages, count);
    require(!status, "SUBLEQ status " + std::to_string(status));
}

static void convert(int argc, char **argv) {
    require(argc >= 3 && argc <= 3 + MAX_TEXT, "convert INPUT [CHOICES...]");
    Memory ram(at_words + sizeof(rom_words) / 4);
    std::memcpy(&ram[at_latin], rom_latin, sizeof(rom_latin));
    std::memcpy(&ram[at_words], rom_words, sizeof(rom_words));
    ram[24] = input(argv[2], &ram[RAW], MAX_TEXT);
    ram[27] = argc - 3;
    for (int i = 3; i < argc; ++i)
        ram[at_words + CHOICE + i - 3] = integer(argv[i]);
    run(fw_convert, ram.data(), ram.size(), conversion, std::size(conversion));
    int n = ram[at_words + 30];
    require(n >= 0 && n <= MAX_TEXT, "conversion length");
    auto start = &ram[at_words + OUTPUT];
    std::wstring_convert<std::codecvt_utf8<char32_t>, char32_t> utf;
    std::cout << utf.to_bytes(std::u32string(start, start + n)) << "\n";
}

static void big(Bytes &b, unsigned v) {
    for (int i = 24; i >= 0; i -= 8)
        b.push_back(v >> i);
}

static void chunk(Bytes &png, const char *tag, const Bytes &data) {
    big(png, data.size());
    size_t start = png.size();
    png.insert(png.end(), tag, tag + 4);
    png.insert(png.end(), data.begin(), data.end());
    big(png, crc32(0, png.data() + start, 4 + data.size()));
}

static Bytes picture(const xos_cell *colors, const xos_cell *front) {
    Bytes png{137, 80, 78, 71, 13, 10, 26, 10}, header, palette, rows;
    big(header, WIDTH);
    big(header, HEIGHT);
    header.insert(header.end(), {8, 3, 0, 0, 0});
    chunk(png, "IHDR", header);
    int count = colors[-1];
    require(count >= 1 && count <= 256, "palette size");
    for (int i = 0; i < count; ++i)
        for (int shift : {16, 8, 0})
            palette.push_back(colors[i] >> shift);
    chunk(png, "PLTE", palette);
    for (int y = 0; y < HEIGHT; ++y) {
        rows.push_back(0);
        for (int x = 0; x < WIDTH; ++x)
            rows.push_back(*front++);
    }
    uLongf size = compressBound(rows.size());
    Bytes compressed(size);
    require(compress2(compressed.data(), &size, rows.data(), rows.size(), 1) == Z_OK, "PNG");
    compressed.resize(size);
    chunk(png, "IDAT", compressed);
    chunk(png, "IEND", {});
    return png;
}

static void app(int argc, char **argv, bool audit) {
    require(argc >= 4 && (argc - 4) % 4 == 0 && (!audit || argc == 4),
            "app SOURCE.xang OUT [EVENT X Y KEY]... or check SOURCE.xang CONTROL");
    require(fs::path(argv[2]).extension() == ".xang", "expected an .xang app");
    auto image = xang::assemble(argv[2], audit ? argv[3] : nullptr,
                                fw_assemble, sizeof(fw_assemble), fw_read, sizeof(fw_read),
                                fw_emit, sizeof(fw_emit));
    if (audit)
        return;

    Memory ram(FRAME_SIZE);
    std::memcpy(&ram[at_font], rom_font, sizeof(rom_font));
    auto screen = ram.data();
    std::vector<xos_stage> stages(std::begin(events), std::end(events));
    stages[0].image = image.data();
    stages[0].size = image.size();
    run(fw_event, screen, FRAME_SIZE, stages.data(), stages.size());
    for (int i = 4; i < argc; i += 4) {
        for (int j = 0; j < 4; ++j)
            screen[INPUT + j] = integer(argv[i + j]);
        run(fw_event, screen, FRAME_SIZE, stages.data(), stages.size());
    }
    auto png = picture(&ram[PALETTE], screen + FRONT);
    fs::path out(argv[3]);
    require(fs::create_directory(out), "use a new output directory");
    save(out / "control.bin", program(image.data(), 0), word(image.data() + 16));
    save(out / "frame.png", png.data(), png.size());
    save(out / "state.bin", screen + STATE, (FRONT - STATE) * sizeof(xos_cell));
}

int main(int argc, char **argv) try {
    std::string command = argc > 1 ? argv[1] : "";
    if (command == "convert")
        convert(argc, argv);
    else if (command == "xan")
        xan(argc, argv);
    else if (command == "app" || command == "check")
        app(argc, argv, command == "check");
    else
        throw std::runtime_error("expected app, check, xan or convert");
    return 0;
} catch (const std::exception &e) {
    std::cerr << e.what() << "\n";
    return 1;
}
