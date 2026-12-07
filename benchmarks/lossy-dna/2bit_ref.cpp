// 2bit_ref.cpp — Minimal lossless 2-bit-per-base reference baseline (~2.000 bpb).
// Compile: g++ -O3 -std=c++20 2bit_ref.cpp -o 2bit_ref
// Usage:
//   2bit_ref compress <input_dir> <archive.bin>
//   2bit_ref decompress <archive.bin> <output_dir>

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;

static inline uint8_t encode_base(char c) {
    switch (c) {
        case 'A': return 0;
        case 'C': return 1;
        case 'G': return 2;
        case 'T': return 3;
        default: throw std::runtime_error(std::string("Invalid DNA base: ") + c);
    }
}

static inline char decode_base(uint8_t b) {
    static constexpr char LUT[4] = {'A', 'C', 'G', 'T'};
    return LUT[b & 3u];
}

template <typename T>
static void write_le(std::ostream& os, T val) {
    for (size_t i = 0; i < sizeof(T); ++i) {
        char byte = static_cast<char>((static_cast<uint64_t>(val) >> (8 * i)) & 0xFFu);
        os.put(byte);
    }
}

template <typename T>
static T read_le(std::istream& is) {
    uint64_t val = 0;
    for (size_t i = 0; i < sizeof(T); ++i) {
        int c = is.get();
        if (c == EOF) throw std::runtime_error("Unexpected EOF in archive");
        val |= (static_cast<uint64_t>(static_cast<uint8_t>(c)) << (8 * i));
    }
    return static_cast<T>(val);
}

static void do_compress(const fs::path& input_dir, const fs::path& archive_path) {
    std::vector<fs::path> files;
    for (const auto& entry : fs::directory_iterator(input_dir)) {
        if (entry.is_regular_file() && entry.path().extension() == ".dna") {
            files.push_back(entry.path());
        }
    }
    std::sort(files.begin(), files.end());

    std::ofstream out(archive_path, std::ios::binary);
    if (!out) throw std::runtime_error("Cannot open archive for writing: " + archive_path.string());

    // Magic: "2BIT"
    out.write("2BIT", 4);
    write_le<uint32_t>(out, static_cast<uint32_t>(files.size()));

    for (const auto& p : files) {
        std::string fname = p.filename().string();
        std::ifstream in(p, std::ios::binary);
        if (!in) throw std::runtime_error("Cannot open input file: " + p.string());
        std::string seq((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());

        write_le<uint16_t>(out, static_cast<uint16_t>(fname.size()));
        out.write(fname.data(), static_cast<std::streamsize>(fname.size()));
        write_le<uint64_t>(out, static_cast<uint64_t>(seq.size()));

        size_t packed_len = (seq.size() + 3) / 4;
        std::vector<uint8_t> packed(packed_len, 0);
        for (size_t i = 0; i < seq.size(); ++i) {
            packed[i >> 2] |= static_cast<uint8_t>(encode_base(seq[i]) << (2 * (i & 3)));
        }
        if (!packed.empty()) {
            out.write(reinterpret_cast<const char*>(packed.data()),
                      static_cast<std::streamsize>(packed.size()));
        }
    }
    if (!out) throw std::runtime_error("Write error while creating archive");
}

static void do_decompress(const fs::path& archive_path, const fs::path& output_dir) {
    std::ifstream in(archive_path, std::ios::binary);
    if (!in) throw std::runtime_error("Cannot open archive for reading: " + archive_path.string());

    char magic[4];
    in.read(magic, 4);
    if (!in || std::string(magic, 4) != "2BIT") {
        throw std::runtime_error("Invalid archive magic");
    }

    fs::create_directories(output_dir);
    uint32_t num_files = read_le<uint32_t>(in);

    for (uint32_t f = 0; f < num_files; ++f) {
        uint16_t name_len = read_le<uint16_t>(in);
        std::string fname(name_len, '\0');
        in.read(fname.data(), name_len);
        if (!in) throw std::runtime_error("Unexpected EOF reading filename");

        uint64_t seq_len = read_le<uint64_t>(in);
        size_t packed_len = static_cast<size_t>((seq_len + 3) / 4);
        std::vector<uint8_t> packed(packed_len);
        if (packed_len > 0) {
            in.read(reinterpret_cast<char*>(packed.data()),
                    static_cast<std::streamsize>(packed_len));
            if (!in) throw std::runtime_error("Unexpected EOF reading sequence data");
        }

        std::string seq(static_cast<size_t>(seq_len), 'A');
        for (size_t i = 0; i < static_cast<size_t>(seq_len); ++i) {
            uint8_t code = (packed[i >> 2] >> (2 * (i & 3))) & 3u;
            seq[i] = decode_base(code);
        }

        fs::path out_path = output_dir / fs::path(fname).filename();
        std::ofstream out(out_path, std::ios::binary);
        if (!out) throw std::runtime_error("Cannot open output file: " + out_path.string());
        out.write(seq.data(), static_cast<std::streamsize>(seq.size()));
        if (!out) throw std::runtime_error("Write error on output file: " + out_path.string());
    }
}

int main(int argc, char** argv) {
    try {
        if (argc != 4) {
            std::cerr << "Usage:\n"
                      << "  " << argv[0] << " compress <input_dir> <archive.bin>\n"
                      << "  " << argv[0] << " decompress <archive.bin> <output_dir>\n";
            return 2;
        }
        std::string cmd = argv[1];
        if (cmd == "compress") {
            do_compress(argv[2], argv[3]);
        } else if (cmd == "decompress") {
            do_decompress(argv[2], argv[3]);
        } else {
            std::cerr << "Unknown command: " << cmd << "\n";
            return 2;
        }
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
}
