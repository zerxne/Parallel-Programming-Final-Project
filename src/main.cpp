#include "smith_waterman.hpp"

#include <omp.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <limits>
#include <numeric>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

struct Options {
    std::string algorithm = "all";
    std::size_t length_x = 1024;
    std::size_t length_y = 1024;
    int threads = 1;
    std::size_t tile_size = 32;
    std::uint64_t seed = 42;
    double similarity = 0.25;
    int warmup = 1;
    int repetitions = 5;
    sw::Scoring scoring;
    bool verify = true;
    bool csv = false;
    std::size_t batch = 1;
};

[[noreturn]] void usage(const char* program, int exit_code) {
    std::ostream& out = exit_code == 0 ? std::cout : std::cerr;
    out << "Usage: " << program << " [options]\n"
        << "  --algorithm NAME       sequential, cell_wavefront, tiled_wavefront,\n"
        << "                         sequential_linear, cell_linear, or all\n"
        << "  --length-x N           first DNA sequence length (default 1024)\n"
        << "  --length-y N           second DNA sequence length (default 1024)\n"
        << "  --threads N            OpenMP thread count (default 1)\n"
        << "  --tile-size N          tile edge length (default 32)\n"
        << "  --seed N               deterministic RNG seed (default 42)\n"
        << "  --similarity P         aligned-position match probability in [0,1]\n"
        << "  --warmup N             untimed runs (default 1)\n"
        << "  --repetitions N        timed runs (default 5)\n"
        << "  --match N              match score (default 2)\n"
        << "  --mismatch N           mismatch score (default -1)\n"
        << "  --gap N                positive linear gap penalty (default 2)\n"
        << "  --no-verify            skip sequential-reference verification\n"
        << "  --batch N              pairs for batch_seq / batch_simd (default 1)\n"
        << "  --csv                   print machine-readable rows\n"
        << "  --help                  show this message\n";
    std::exit(exit_code);
}

template <typename Integer>
Integer parse_integer(const std::string& text, const char* option) {
    std::size_t parsed = 0;
    long long value = 0;
    try {
        value = std::stoll(text, &parsed, 10);
    } catch (const std::exception&) {
        throw std::invalid_argument(std::string(option) + " expects an integer");
    }
    if (parsed != text.size()) {
        throw std::invalid_argument(std::string(option) + " expects an integer");
    }
    if (value < static_cast<long long>(std::numeric_limits<Integer>::min()) ||
        value > static_cast<long long>(std::numeric_limits<Integer>::max())) {
        throw std::out_of_range(std::string(option) + " is out of range");
    }
    return static_cast<Integer>(value);
}

std::size_t parse_size(const std::string& text, const char* option) {
    if (!text.empty() && text.front() == '-') {
        throw std::invalid_argument(std::string(option) + " must be non-negative");
    }
    std::size_t parsed = 0;
    unsigned long long value = 0;
    try {
        value = std::stoull(text, &parsed, 10);
    } catch (const std::exception&) {
        throw std::invalid_argument(std::string(option) + " expects a non-negative integer");
    }
    if (parsed != text.size() || value > std::numeric_limits<std::size_t>::max()) {
        throw std::out_of_range(std::string(option) + " is out of range");
    }
    return static_cast<std::size_t>(value);
}

double parse_probability(const std::string& text, const char* option) {
    std::size_t parsed = 0;
    double value = 0.0;
    try {
        value = std::stod(text, &parsed);
    } catch (const std::exception&) {
        throw std::invalid_argument(std::string(option) + " expects a number");
    }
    if (parsed != text.size() || !std::isfinite(value) || value < 0.0 || value > 1.0) {
        throw std::invalid_argument(std::string(option) + " must be in [0,1]");
    }
    return value;
}

Options parse_options(int argc, char** argv) {
    Options options;
    auto need_value = [&](int& index) -> std::string {
        if (index + 1 >= argc) {
            throw std::invalid_argument(std::string(argv[index]) + " requires a value");
        }
        return argv[++index];
    };

    for (int i = 1; i < argc; ++i) {
        const std::string argument = argv[i];
        if (argument == "--help" || argument == "-h") {
            usage(argv[0], 0);
        } else if (argument == "--algorithm") {
            options.algorithm = need_value(i);
        } else if (argument == "--length-x") {
            options.length_x = parse_size(need_value(i), "--length-x");
        } else if (argument == "--length-y") {
            options.length_y = parse_size(need_value(i), "--length-y");
        } else if (argument == "--threads") {
            options.threads = parse_integer<int>(need_value(i), "--threads");
        } else if (argument == "--tile-size") {
            options.tile_size = parse_size(need_value(i), "--tile-size");
        } else if (argument == "--seed") {
            options.seed = parse_size(need_value(i), "--seed");
        } else if (argument == "--similarity") {
            options.similarity = parse_probability(need_value(i), "--similarity");
        } else if (argument == "--warmup") {
            options.warmup = parse_integer<int>(need_value(i), "--warmup");
        } else if (argument == "--repetitions") {
            options.repetitions = parse_integer<int>(need_value(i), "--repetitions");
        } else if (argument == "--match") {
            options.scoring.match = parse_integer<int>(need_value(i), "--match");
        } else if (argument == "--mismatch") {
            options.scoring.mismatch = parse_integer<int>(need_value(i), "--mismatch");
        } else if (argument == "--gap") {
            options.scoring.gap = parse_integer<int>(need_value(i), "--gap");
        } else if (argument == "--no-verify") {
            options.verify = false;
        } else if (argument == "--batch") {
            options.batch = parse_size(need_value(i), "--batch");
        } else if (argument == "--csv") {
            options.csv = true;
        } else {
            throw std::invalid_argument("unknown option: " + argument);
        }
    }

    if (options.batch == 0) {
        throw std::invalid_argument("--batch must be positive");
    }
    if (options.threads <= 0 || options.tile_size == 0 || options.warmup < 0 ||
        options.repetitions <= 0 || options.scoring.gap < 0) {
        throw std::invalid_argument(
            "threads, tile size, repetitions, and gap must be valid positive values");
    }
    if (options.algorithm != "all") {
        (void)sw::parse_algorithm(options.algorithm);
    }
    return options;
}

std::pair<std::string, std::string> generate_sequences(const Options& options,
                                                       std::uint64_t seed) {
    static constexpr char alphabet[] = {'A', 'C', 'G', 'T'};
    std::mt19937_64 generator(seed);
    std::uniform_int_distribution<int> base_distribution(0, 3);
    std::bernoulli_distribution matching_position(options.similarity);
    std::uniform_int_distribution<int> different_offset(1, 3);

    std::string x(options.length_x, 'A');
    std::string y(options.length_y, 'A');
    for (char& base : x) {
        base = alphabet[base_distribution(generator)];
    }
    for (std::size_t j = 0; j < y.size(); ++j) {
        if (j < x.size() && matching_position(generator)) {
            y[j] = x[j];
        } else if (j < x.size()) {
            const int x_index = static_cast<int>(std::find(std::begin(alphabet),
                                                           std::end(alphabet),
                                                           x[j]) -
                                                 std::begin(alphabet));
            y[j] = alphabet[(x_index + different_offset(generator)) % 4];
        } else {
            y[j] = alphabet[base_distribution(generator)];
        }
    }
    return {std::move(x), std::move(y)};
}

bool is_tiled(sw::Algorithm algorithm) {
    return algorithm == sw::Algorithm::TiledWavefront || algorithm == sw::Algorithm::TiledTasks ||
           algorithm == sw::Algorithm::TiledPipeline;
}

bool is_sequential(sw::Algorithm algorithm) {
    return algorithm == sw::Algorithm::Sequential ||
           algorithm == sw::Algorithm::SequentialLinear;
}

// Inputs of one benchmark: a single pair, or `batch` independent pairs whose
// seeds are seed, seed+1, ...; pair 0 is always the single-pair input.
struct Inputs {
    std::vector<std::string> x;
    std::vector<std::string> y;
};

Inputs make_inputs(const Options& options, std::size_t pairs) {
    Inputs inputs;
    for (std::size_t pair = 0; pair < pairs; ++pair) {
        auto [x, y] = generate_sequences(options, options.seed + pair);
        inputs.x.push_back(std::move(x));
        inputs.y.push_back(std::move(y));
    }
    return inputs;
}

// Owns every buffer a kernel needs; built before timing starts.
struct Storage {
    sw::Workspace matrix;
    sw::LinearWorkspace linear;
    std::vector<sw::LinearWorkspace> per_thread;
};

Storage make_storage(sw::Algorithm algorithm, const Options& options) {
    Storage storage;
    if (sw::is_batch(algorithm)) {
        storage.per_thread.assign(static_cast<std::size_t>(options.threads),
                                  sw::LinearWorkspace(options.length_x, options.length_y));
    } else if (sw::uses_linear_workspace(algorithm)) {
        storage.linear = sw::LinearWorkspace(options.length_x, options.length_y);
    } else {
        storage.matrix = sw::Workspace(options.length_x, options.length_y);
    }
    return storage;
}

long long execute(sw::Algorithm algorithm,
                  const Inputs& inputs,
                  const Options& options,
                  Storage& storage) {
    const std::string& x = inputs.x.front();
    const std::string& y = inputs.y.front();
    if (!sw::uses_linear_workspace(algorithm)) {
        storage.matrix.reset_boundaries();
    }
    switch (algorithm) {
        case sw::Algorithm::Sequential:
            return sw::sequential(x, y, options.scoring, storage.matrix);
        case sw::Algorithm::CellWavefront:
            return sw::cell_wavefront(x, y, options.scoring, options.threads, storage.matrix);
        case sw::Algorithm::TiledWavefront:
            return sw::tiled_wavefront(
                x, y, options.scoring, options.threads, options.tile_size, storage.matrix);
        case sw::Algorithm::TiledTasks:
            return sw::tiled_tasks(
                x, y, options.scoring, options.threads, options.tile_size, storage.matrix);
        case sw::Algorithm::TiledPipeline:
            return sw::tiled_pipeline(
                x, y, options.scoring, options.threads, options.tile_size, storage.matrix);
        case sw::Algorithm::SequentialLinear:
            return sw::sequential_linear(x, y, options.scoring, storage.linear);
        case sw::Algorithm::CellWavefrontLinear:
            return sw::cell_wavefront_linear(
                x, y, options.scoring, options.threads, storage.linear);
        case sw::Algorithm::BatchSequential:
        case sw::Algorithm::BatchSimd:
            return sw::batch_score(inputs.x,
                                   inputs.y,
                                   options.scoring,
                                   options.threads,
                                   algorithm == sw::Algorithm::BatchSimd,
                                   storage.per_thread);
    }
    throw std::logic_error("unreachable algorithm");
}

// Reference: the full-matrix sequential sweep, summed over every pair.
long long reference_score(const Inputs& inputs, const Options& options) {
    long long total = 0;
    for (std::size_t pair = 0; pair < inputs.x.size(); ++pair) {
        sw::Workspace workspace(inputs.x[pair].size(), inputs.y[pair].size());
        workspace.reset_boundaries();
        total += sw::sequential(inputs.x[pair], inputs.y[pair], options.scoring, workspace);
    }
    return total;
}

double median(std::vector<double> values) {
    std::sort(values.begin(), values.end());
    const std::size_t middle = values.size() / 2;
    return values.size() % 2 == 0 ? (values[middle - 1] + values[middle]) / 2.0
                                 : values[middle];
}

void run_algorithm(sw::Algorithm algorithm,
                   const Inputs& inputs,
                   const Options& options,
                   long long reference,
                   bool print_header) {
    // Allocate only the storage this kernel uses, before any timing.
    Storage storage = make_storage(algorithm, options);
    for (int warmup = 0; warmup < options.warmup; ++warmup) {
        const long long score = execute(algorithm, inputs, options, storage);
        if (options.verify && score != reference) {
            throw std::runtime_error(std::string(sw::algorithm_name(algorithm)) +
                                     " failed verification during warmup");
        }
    }

    std::vector<double> timings;
    std::vector<long long> scores;
    for (int repetition = 0; repetition < options.repetitions; ++repetition) {
        const auto start = std::chrono::steady_clock::now();
        const long long score = execute(algorithm, inputs, options, storage);
        const auto stop = std::chrono::steady_clock::now();
        const double seconds = std::chrono::duration<double>(stop - start).count();
        if (options.verify && score != reference) {
            throw std::runtime_error(std::string(sw::algorithm_name(algorithm)) +
                                     " produced score " + std::to_string(score) +
                                     ", expected " + std::to_string(reference));
        }
        timings.push_back(seconds);
        scores.push_back(score);
    }

    const std::size_t pairs = inputs.x.size();
    const double cells = static_cast<double>(pairs) * static_cast<double>(options.length_x) *
                         static_cast<double>(options.length_y);
    if (options.csv) {
        if (print_header) {
            std::cout << "algorithm,length_x,length_y,threads,tile_size,seed,similarity,"
                         "repetition,seconds,score,gcups,match,mismatch,gap,batch\n";
        }
        for (int repetition = 0; repetition < options.repetitions; ++repetition) {
            const double seconds = timings[static_cast<std::size_t>(repetition)];
            const double gcups = seconds > 0.0 ? cells / (1.0e9 * seconds) : 0.0;
            std::cout << sw::algorithm_name(algorithm) << ',' << options.length_x << ','
                      << options.length_y << ',' << (is_sequential(algorithm) ? 1 : options.threads)
                      << ',' << (is_tiled(algorithm) ? options.tile_size : 0) << ','
                      << options.seed << ',' << options.similarity << ',' << repetition << ','
                      << std::setprecision(12) << seconds << ','
                      << scores[static_cast<std::size_t>(repetition)] << ',' << gcups << ','
                      << options.scoring.match << ',' << options.scoring.mismatch << ','
                      << options.scoring.gap << ',' << pairs << '\n';
        }
    } else {
        const double middle = median(timings);
        const double gcups = middle > 0.0 ? cells / (1.0e9 * middle) : 0.0;
        std::cout << std::left << std::setw(18) << sw::algorithm_name(algorithm)
                  << " score=" << scores.front() << " median=" << std::fixed
                  << std::setprecision(6) << middle << " s, GCUPS=" << std::setprecision(4)
                  << gcups << (options.verify ? " [verified]" : " [not verified]") << '\n';
    }
}

}  // namespace

int main(int argc, char** argv) {
    try {
        const Options options = parse_options(argc, argv);
        omp_set_dynamic(0);

        std::vector<sw::Algorithm> algorithms;
        if (options.algorithm == "all") {
            algorithms = {sw::Algorithm::Sequential,
                          sw::Algorithm::CellWavefront,
                          sw::Algorithm::TiledWavefront,
                          sw::Algorithm::TiledTasks,
                          sw::Algorithm::TiledPipeline,
                          sw::Algorithm::SequentialLinear,
                          sw::Algorithm::CellWavefrontLinear};
        } else {
            algorithms = {sw::parse_algorithm(options.algorithm)};
        }
        const bool batch = sw::is_batch(algorithms.front());
        if (!batch && options.batch != 1) {
            throw std::invalid_argument("--batch applies only to batch_seq / batch_simd");
        }
        const Inputs inputs = make_inputs(options, batch ? options.batch : 1);
        const long long reference = options.verify ? reference_score(inputs, options) : 0;

        bool print_header = true;
        for (sw::Algorithm algorithm : algorithms) {
            run_algorithm(algorithm, inputs, options, reference, print_header);
            print_header = false;
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 1;
    }
}
