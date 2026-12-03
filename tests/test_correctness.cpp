#include "smith_waterman.hpp"

#include <omp.h>

#include <cstdint>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace {

void require_equal(int actual, int expected, const std::string& context) {
    if (actual != expected) {
        throw std::runtime_error(context + ": got " + std::to_string(actual) +
                                 ", expected " + std::to_string(expected));
    }
}

int run(sw::Algorithm algorithm,
        const std::string& x,
        const std::string& y,
        const sw::Scoring& scoring,
        int threads,
        std::size_t tile_size) {
    if (sw::uses_linear_workspace(algorithm)) {
        sw::LinearWorkspace linear_workspace(x.size(), y.size());
        // Run twice on the same workspace: buffers reused across runs must
        // not leak stale values into the boundary cells.
        for (int pass = 0; pass < 2; ++pass) {
            const int score =
                algorithm == sw::Algorithm::SequentialLinear
                    ? sw::sequential_linear(x, y, scoring, linear_workspace)
                    : sw::cell_wavefront_linear(x, y, scoring, threads, linear_workspace);
            if (pass == 1) {
                return score;
            }
        }
    }
    sw::Workspace workspace(x.size(), y.size());
    workspace.reset_boundaries();
    switch (algorithm) {
        case sw::Algorithm::Sequential:
            return sw::sequential(x, y, scoring, workspace);
        case sw::Algorithm::CellWavefront:
            return sw::cell_wavefront(x, y, scoring, threads, workspace);
        case sw::Algorithm::TiledWavefront:
            return sw::tiled_wavefront(x, y, scoring, threads, tile_size, workspace);
        case sw::Algorithm::TiledTasks:
            return sw::tiled_tasks(x, y, scoring, threads, tile_size, workspace);
        case sw::Algorithm::TiledPipeline:
            return sw::tiled_pipeline(x, y, scoring, threads, tile_size, workspace);
        case sw::Algorithm::SequentialLinear:
        case sw::Algorithm::CellWavefrontLinear:
        case sw::Algorithm::BatchSequential:
        case sw::Algorithm::BatchSimd:
            break;
    }
    throw std::logic_error("unreachable");
}

std::string random_dna(std::mt19937_64& generator, std::size_t length) {
    static constexpr char bases[] = {'A', 'C', 'G', 'T'};
    std::uniform_int_distribution<int> distribution(0, 3);
    std::string sequence(length, 'A');
    for (char& base : sequence) {
        base = bases[distribution(generator)];
    }
    return sequence;
}

// Every tiled variant must agree with the expected score.
void require_tiled(const std::string& x,
                   const std::string& y,
                   const sw::Scoring& scoring,
                   int threads,
                   std::size_t tile_size,
                   int expected,
                   const std::string& context) {
    for (sw::Algorithm algorithm : {sw::Algorithm::TiledWavefront,
                                    sw::Algorithm::TiledTasks,
                                    sw::Algorithm::TiledPipeline}) {
        require_equal(run(algorithm, x, y, scoring, threads, tile_size),
                      expected,
                      context + " (" + sw::algorithm_name(algorithm) + ")");
    }
}

void known_cases() {
    const sw::Scoring scoring{};
    const std::vector<std::tuple<std::string, std::string, int>> cases = {
        {"", "", 0},
        {"", "ACGT", 0},
        {"A", "A", 2},
        {"A", "T", 0},
        {"ACGT", "ACGT", 8},
        {"ACGT", "TACG", 6},
        {"AAAA", "TTAA", 4},
        // One gap is worth paying for: ACG-T|ACGT vs ACG|ACGT = 7 matches - 1 gap.
        {"ACGTACGT", "ACGACGT", 12},
        {"ACGACGT", "ACGTACGT", 12},
        // Continuing through one mismatch beats restarting: 7 x 2 - 1.
        {"ACGTTCGT", "ACGTACGT", 13},
        // A gap run that costs more than it gains must not be taken: AA + CC
        // separated by four extra bases only yields max(4, 4 + 4 - 4 x 2) = 4.
        {"AACC", "AAGGGGCC", 4},
    };

    for (const auto& [x, y, expected] : cases) {
        require_equal(run(sw::Algorithm::Sequential, x, y, scoring, 1, 4),
                      expected,
                      "known sequential case");
        require_equal(run(sw::Algorithm::CellWavefront, x, y, scoring, 4, 4),
                      expected,
                      "known cell-wavefront case");
        require_tiled(x, y, scoring, 4, 3, expected, "known tiled case");
        require_equal(run(sw::Algorithm::SequentialLinear, x, y, scoring, 1, 1),
                      expected,
                      "known sequential-linear case");
        require_equal(run(sw::Algorithm::CellWavefrontLinear, x, y, scoring, 4, 1),
                      expected,
                      "known cell-linear case");
    }
}

void randomized_cross_check() {
    std::mt19937_64 generator(20261117);
    const std::vector<sw::Scoring> scoring_schemes = {
        {2, -1, 2},
        {3, -2, 1},
        {5, -4, 3},
    };
    const std::vector<std::pair<std::size_t, std::size_t>> shapes = {
        {1, 1}, {2, 9}, {9, 2}, {17, 31}, {32, 32}, {37, 19}, {65, 73}};
    const std::vector<std::size_t> tile_sizes = {1, 2, 3, 8, 16, 64, 128};

    for (const auto& scoring : scoring_schemes) {
        for (const auto& [m, n] : shapes) {
            const std::string x = random_dna(generator, m);
            const std::string y = random_dna(generator, n);
            const int expected = run(sw::Algorithm::Sequential, x, y, scoring, 1, 1);
            require_equal(run(sw::Algorithm::SequentialLinear, x, y, scoring, 1, 1),
                          expected,
                          "random sequential-linear cross-check");
            for (int threads : {1, 2, 4, 7}) {
                require_equal(run(sw::Algorithm::CellWavefrontLinear, x, y, scoring, threads, 1),
                              expected,
                              "random cell-linear cross-check");
                require_equal(run(sw::Algorithm::CellWavefront,
                                  x,
                                  y,
                                  scoring,
                                  threads,
                                  1),
                              expected,
                              "random cell-wavefront cross-check");
                for (std::size_t tile_size : tile_sizes) {
                    require_tiled(x, y, scoring, threads, tile_size, expected,
                                  "random tiled cross-check");
                }
            }
        }
    }
}

std::string mutate(std::mt19937_64& generator, const std::string& source, double rate) {
    static constexpr char bases[] = {'A', 'C', 'G', 'T'};
    std::bernoulli_distribution change(rate);
    std::uniform_int_distribution<int> offset(1, 3);
    std::string result = source;
    for (char& base : result) {
        if (change(generator)) {
            const int index = static_cast<int>(std::string("ACGT").find(base));
            base = bases[(index + offset(generator)) % 4];
        }
    }
    return result;
}

// Proposal 6.1/6.2: identical and highly similar inputs, larger than one tile,
// with thread counts that exceed the available work on short diagonals.
void identical_and_similar_inputs() {
    std::mt19937_64 generator(20261130);
    const sw::Scoring scoring{};
    for (std::size_t length : {1u, 31u, 257u, 1000u}) {
        const std::string x = random_dna(generator, length);
        const int identical = 2 * static_cast<int>(length);
        for (int threads : {1, 3, 7, 20}) {
            require_equal(run(sw::Algorithm::CellWavefront, x, x, scoring, threads, 1),
                          identical,
                          "identical-sequence cell-wavefront case");
            require_equal(run(sw::Algorithm::CellWavefrontLinear, x, x, scoring, threads, 1),
                          identical,
                          "identical-sequence cell-linear case");
            for (std::size_t tile_size : {1u, 16u, 33u, 128u}) {
                require_tiled(x, x, scoring, threads, tile_size, identical,
                              "identical-sequence tiled case");
            }
        }
        require_equal(run(sw::Algorithm::Sequential, x, x, scoring, 1, 1),
                      identical,
                      "identical-sequence sequential case");
        require_equal(run(sw::Algorithm::SequentialLinear, x, x, scoring, 1, 1),
                      identical,
                      "identical-sequence sequential-linear case");
    }

    for (double rate : {0.01, 0.05, 0.20}) {
        const std::string x = random_dna(generator, 777);
        const std::string y = mutate(generator, x, rate) + random_dna(generator, 61);
        const int expected = run(sw::Algorithm::Sequential, x, y, scoring, 1, 1);
        for (int threads : {2, 7, 20}) {
            require_equal(run(sw::Algorithm::CellWavefront, x, y, scoring, threads, 1),
                          expected,
                          "high-similarity cell-wavefront cross-check");
            require_equal(run(sw::Algorithm::CellWavefrontLinear, x, y, scoring, threads, 1),
                          expected,
                          "high-similarity cell-linear cross-check");
            for (std::size_t tile_size : {16u, 64u, 100u}) {
                require_tiled(x, y, scoring, threads, tile_size, expected,
                              "high-similarity tiled cross-check");
            }
        }
    }
}

// Race detector for the point-to-point kernels: tiny tiles maximise the number
// of synchronization points, and a highly similar pair makes every cell's
// value depend on long chains of predecessors, so a tile that starts before
// its neighbours finish almost always changes the final score.  Repeated runs
// with more threads than cores exercise many interleavings.
void synchronization_stress() {
    std::mt19937_64 generator(7);
    const sw::Scoring scoring{};
    const std::string x = random_dna(generator, 300);
    const std::string y = mutate(generator, x, 0.02);
    const int expected = run(sw::Algorithm::Sequential, x, y, scoring, 1, 1);
    for (int repeat = 0; repeat < 20; ++repeat) {
        for (int threads : {3, 8, 20}) {
            for (std::size_t tile_size : {1u, 2u, 5u}) {
                require_tiled(x, y, scoring, threads, tile_size, expected,
                              "synchronization stress");
            }
        }
    }
}

void batch_cases() {
    std::mt19937_64 generator(99);
    const sw::Scoring scoring{};
    std::vector<std::string> xs;
    std::vector<std::string> ys;
    long long expected = 0;
    for (int pair = 0; pair < 13; ++pair) {
        xs.push_back(random_dna(generator, 120));
        ys.push_back(mutate(generator, xs.back(), 0.1));
        expected += run(sw::Algorithm::Sequential, xs.back(), ys.back(), scoring, 1, 1);
    }
    for (int threads : {1, 4, 20}) {
        for (bool simd : {false, true}) {
            std::vector<sw::LinearWorkspace> workspaces(static_cast<std::size_t>(threads),
                                                        sw::LinearWorkspace(120, 120));
            const long long total = sw::batch_score(xs, ys, scoring, threads, simd, workspaces);
            if (total != expected) {
                throw std::runtime_error("batch score mismatch: got " + std::to_string(total) +
                                         ", expected " + std::to_string(expected));
            }
        }
    }
}

void invalid_arguments() {
    sw::Workspace workspace(4, 4);
    bool saw_error = false;
    try {
        (void)sw::cell_wavefront("ACGT", "ACGT", {}, 0, workspace);
    } catch (const std::invalid_argument&) {
        saw_error = true;
    }
    if (!saw_error) {
        throw std::runtime_error("zero threads should be rejected");
    }

    saw_error = false;
    try {
        (void)sw::tiled_wavefront("ACGT", "ACGT", {}, 1, 0, workspace);
    } catch (const std::invalid_argument&) {
        saw_error = true;
    }
    if (!saw_error) {
        throw std::runtime_error("zero tile size should be rejected");
    }
}

}  // namespace

int main() {
    try {
        omp_set_dynamic(0);
        known_cases();
        randomized_cross_check();
        identical_and_similar_inputs();
        synchronization_stress();
        batch_cases();
        invalid_arguments();
        std::cout << "All Smith-Waterman correctness tests passed.\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "Test failure: " << error.what() << '\n';
        return 1;
    }
}
