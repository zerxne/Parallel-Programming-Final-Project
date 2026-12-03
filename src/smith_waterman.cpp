#include "smith_waterman.hpp"

#include <omp.h>

#include <algorithm>
#include <atomic>
#include <limits>
#include <memory>
#include <stdexcept>

#if defined(__x86_64__) || defined(__i386__)
#include <immintrin.h>
#endif

namespace sw {
namespace {

void validate_inputs(const std::string& sequence_x,
                     const std::string& sequence_y,
                     const Scoring& scoring,
                     const Workspace& workspace) {
    if (scoring.gap < 0) {
        throw std::invalid_argument("gap penalty must be non-negative");
    }
    if (workspace.rows() != sequence_x.size() + 1 ||
        workspace.cols() != sequence_y.size() + 1) {
        throw std::invalid_argument("workspace dimensions do not match the sequences");
    }
}

inline int substitution(char x, char y, const Scoring& scoring) noexcept {
    // Arithmetic select: a match happens ~25% of the time on random DNA, so a
    // compiled branch here mispredicts on a large share of cells.
    return scoring.mismatch + (scoring.match - scoring.mismatch) * static_cast<int>(x == y);
}

inline int update_cell(int diagonal,
                       int above,
                       int left,
                       char x,
                       char y,
                       const Scoring& scoring) noexcept {
    // Pairwise max keeps the update branch-free (cmov / vector max) in every
    // kernel; an initializer-list max was compiled to data-dependent branches
    // in some loops, which mispredict on random DNA.
    const int match_path = diagonal + substitution(x, y, scoring);
    const int gap_path = std::max(above, left) - scoring.gap;
    return std::max(std::max(match_path, gap_path), 0);
}

// One B x B tile, row-major, by a single thread.  Shared by every tiled
// kernel so that they differ only in how tiles are synchronized.
inline int compute_tile(int* matrix,
                        std::size_t stride,
                        const char* x,
                        const char* y,
                        const Scoring& scoring,
                        std::size_t tile_row,
                        std::size_t tile_col,
                        std::size_t tile_size,
                        std::size_t m,
                        std::size_t n) {
    const std::size_t first_i = tile_row * tile_size + 1;
    const std::size_t last_i = std::min(m, first_i + tile_size - 1);
    const std::size_t first_j = tile_col * tile_size + 1;
    const std::size_t last_j = std::min(n, first_j + tile_size - 1);
    int best = 0;
    for (std::size_t i = first_i; i <= last_i; ++i) {
        const std::size_t row = i * stride;
        for (std::size_t j = first_j; j <= last_j; ++j) {
            const std::size_t index = row + j;
            const int value = update_cell(matrix[index - stride - 1],
                                          matrix[index - stride],
                                          matrix[index - 1],
                                          x[i - 1],
                                          y[j - 1],
                                          scoring);
            matrix[index] = value;
            best = std::max(best, value);
        }
    }
    return best;
}

inline void cpu_relax() noexcept {
#if defined(__x86_64__) || defined(__i386__)
    _mm_pause();
#endif
}

struct alignas(64) PaddedInt {
    int value = 0;
};

struct alignas(64) PaddedProgress {
    std::atomic<long long> done{0};
};

void validate_tiled(const Scoring& scoring, int threads, std::size_t tile_size) {
    if (threads <= 0) {
        throw std::invalid_argument("threads must be positive");
    }
    if (tile_size == 0) {
        throw std::invalid_argument("tile size must be positive");
    }
    (void)scoring;
}

}  // namespace

Workspace::Workspace(std::size_t sequence_x_length,
                     std::size_t sequence_y_length) {
    resize(sequence_x_length, sequence_y_length);
}

void Workspace::resize(std::size_t sequence_x_length,
                       std::size_t sequence_y_length) {
    if (sequence_x_length == std::numeric_limits<std::size_t>::max() ||
        sequence_y_length == std::numeric_limits<std::size_t>::max()) {
        throw std::length_error("sequence is too large");
    }
    rows_ = sequence_x_length + 1;
    cols_ = sequence_y_length + 1;
    if (rows_ != 0 && cols_ > std::numeric_limits<std::size_t>::max() / rows_) {
        throw std::length_error("DP matrix dimensions overflow size_t");
    }
    matrix_.assign(rows_ * cols_, 0);
}

void Workspace::reset_boundaries() {
    if (rows_ == 0 || cols_ == 0) {
        return;
    }
    std::fill(matrix_.begin(), matrix_.begin() + static_cast<std::ptrdiff_t>(cols_), 0);
    for (std::size_t row = 1; row < rows_; ++row) {
        matrix_[row * cols_] = 0;
    }
}

int sequential(const std::string& sequence_x,
               const std::string& sequence_y,
               const Scoring& scoring,
               Workspace& workspace) {
    validate_inputs(sequence_x, sequence_y, scoring, workspace);
    // Local copy: stores to the int matrix cannot alias it, so the
    // compiler may keep the scores in registers in every kernel.
    const Scoring local_scoring = scoring;
    const std::size_t m = sequence_x.size();
    const std::size_t n = sequence_y.size();
    const std::size_t stride = workspace.cols();
    int* matrix = workspace.data();
    int best = 0;

    for (std::size_t i = 1; i <= m; ++i) {
        const std::size_t row = i * stride;
        const std::size_t previous_row = (i - 1) * stride;
        for (std::size_t j = 1; j <= n; ++j) {
            const int value = update_cell(matrix[previous_row + j - 1],
                                          matrix[previous_row + j],
                                          matrix[row + j - 1],
                                          sequence_x[i - 1],
                                          sequence_y[j - 1],
                                          local_scoring);
            matrix[row + j] = value;
            best = std::max(best, value);
        }
    }
    return best;
}

int cell_wavefront(const std::string& sequence_x,
                   const std::string& sequence_y,
                   const Scoring& scoring,
                   int threads,
                   Workspace& workspace) {
    validate_inputs(sequence_x, sequence_y, scoring, workspace);
    // Local copy: stores to the int matrix cannot alias it, so the
    // compiler may keep the scores in registers in every kernel.
    const Scoring local_scoring = scoring;
    if (threads <= 0) {
        throw std::invalid_argument("threads must be positive");
    }

    const long long m = static_cast<long long>(sequence_x.size());
    const long long n = static_cast<long long>(sequence_y.size());
    const std::size_t stride = workspace.cols();
    int* matrix = workspace.data();
    int best = 0;

#pragma omp parallel num_threads(threads) reduction(max : best)
    {
        // Every thread visits the same diagonal sequence. The implicit barrier
        // at the end of omp for enforces dependencies between diagonals.
        for (long long diagonal = 2; diagonal <= m + n; ++diagonal) {
            const long long first_i = std::max(1LL, diagonal - n);
            const long long last_i = std::min(m, diagonal - 1);
#pragma omp for schedule(static)
            for (long long i = first_i; i <= last_i; ++i) {
                const long long j = diagonal - i;
                const std::size_t index = static_cast<std::size_t>(i) * stride +
                                          static_cast<std::size_t>(j);
                const int value = update_cell(matrix[index - stride - 1],
                                              matrix[index - stride],
                                              matrix[index - 1],
                                              sequence_x[static_cast<std::size_t>(i - 1)],
                                              sequence_y[static_cast<std::size_t>(j - 1)],
                                              local_scoring);
                matrix[index] = value;
                best = std::max(best, value);
            }
        }
    }
    return best;
}

int tiled_wavefront(const std::string& sequence_x,
                    const std::string& sequence_y,
                    const Scoring& scoring,
                    int threads,
                    std::size_t tile_size,
                    Workspace& workspace) {
    validate_inputs(sequence_x, sequence_y, scoring, workspace);
    // Local copy: stores to the int matrix cannot alias it, so the
    // compiler may keep the scores in registers in every kernel.
    const Scoring local_scoring = scoring;
    if (threads <= 0) {
        throw std::invalid_argument("threads must be positive");
    }
    if (tile_size == 0) {
        throw std::invalid_argument("tile size must be positive");
    }

    const std::size_t m = sequence_x.size();
    const std::size_t n = sequence_y.size();
    const std::size_t stride = workspace.cols();
    const long long tile_rows = static_cast<long long>((m + tile_size - 1) / tile_size);
    const long long tile_cols = static_cast<long long>((n + tile_size - 1) / tile_size);
    int* matrix = workspace.data();
    int best = 0;

#pragma omp parallel num_threads(threads) reduction(max : best)
    {
        // A tile depends only on tiles on earlier tile diagonals. Each tile is
        // evaluated row-major by one thread, retaining dependencies in a tile.
        for (long long diagonal = 0; diagonal < tile_rows + tile_cols - 1; ++diagonal) {
            const long long first_tile_row = std::max(0LL, diagonal - tile_cols + 1);
            const long long last_tile_row = std::min(tile_rows - 1, diagonal);
#pragma omp for schedule(static)
            for (long long tile_row = first_tile_row;
                 tile_row <= last_tile_row;
                 ++tile_row) {
                const long long tile_col = diagonal - tile_row;
                best = std::max(best,
                                compute_tile(matrix,
                                             stride,
                                             sequence_x.data(),
                                             sequence_y.data(),
                                             local_scoring,
                                             static_cast<std::size_t>(tile_row),
                                             static_cast<std::size_t>(tile_col),
                                             tile_size,
                                             m,
                                             n));
            }
        }
    }
    return best;
}

// Point-to-point version 1: OpenMP tasks.  One thread creates every tile as a
// task in row-major order; depend clauses name the tile above and the tile to
// the left (the upper-left tile is implied transitively), so a tile starts as
// soon as its two neighbours finish instead of waiting for a whole diagonal.
int tiled_tasks(const std::string& sequence_x,
                const std::string& sequence_y,
                const Scoring& scoring,
                int threads,
                std::size_t tile_size,
                Workspace& workspace) {
    validate_inputs(sequence_x, sequence_y, scoring, workspace);
    validate_tiled(scoring, threads, tile_size);
    const Scoring local_scoring = scoring;
    const std::size_t m = sequence_x.size();
    const std::size_t n = sequence_y.size();
    const std::size_t stride = workspace.cols();
    const std::size_t tile_rows = (m + tile_size - 1) / tile_size;
    const std::size_t tile_cols = (n + tile_size - 1) / tile_size;
    int* matrix = workspace.data();
    const char* x = sequence_x.data();
    const char* y = sequence_y.data();
    // Dependency tokens with a one-tile border, so row 0 / column 0 tiles can
    // name a "neighbour" that no task ever writes.
    std::vector<char> tokens((tile_rows + 1) * (tile_cols + 1));
    char* token = tokens.data();
    const std::size_t token_stride = tile_cols + 1;
    std::vector<PaddedInt> bests(static_cast<std::size_t>(threads));
    (void)token;  // used only in depend clauses, which GCC 9 does not count as uses

#pragma omp parallel num_threads(threads)
#pragma omp single
    {
        for (std::size_t tile_row = 0; tile_row < tile_rows; ++tile_row) {
            for (std::size_t tile_col = 0; tile_col < tile_cols; ++tile_col) {
                // Tokens: above = (r, c+1), left = (r+1, c), self = (r+1, c+1)
                // in the bordered grid.
#pragma omp task firstprivate(tile_row, tile_col)                                 \
    depend(in : token[tile_row * token_stride + tile_col + 1],                     \
                token[(tile_row + 1) * token_stride + tile_col])                   \
    depend(out : token[(tile_row + 1) * token_stride + tile_col + 1])
                {
                    const int value = compute_tile(
                        matrix, stride, x, y, local_scoring, tile_row, tile_col, tile_size, m, n);
                    int& slot = bests[static_cast<std::size_t>(omp_get_thread_num())].value;
                    slot = std::max(slot, value);
                }
            }
        }
    }
    int best = 0;
    for (const PaddedInt& slot : bests) {
        best = std::max(best, slot.value);
    }
    return best;
}

// Point-to-point version 2: a software pipeline.  Tile rows are dealt to
// threads round-robin; each tile row publishes how many of its tiles are done
// (release store).  Before tile (r, c) a thread waits (acquire load) only until
// row r-1 has finished tile c.  Tile (r, c-1) was computed by the same thread
// just before, and (r-1, c-1) is implied by the monotone counter.  No global
// barrier exists, so neighbouring tile rows overlap.  Rows are processed in
// increasing order by every thread, and row 0 never waits, so the wait chain
// always ends: no deadlock.
int tiled_pipeline(const std::string& sequence_x,
                   const std::string& sequence_y,
                   const Scoring& scoring,
                   int threads,
                   std::size_t tile_size,
                   Workspace& workspace) {
    validate_inputs(sequence_x, sequence_y, scoring, workspace);
    validate_tiled(scoring, threads, tile_size);
    const Scoring local_scoring = scoring;
    const std::size_t m = sequence_x.size();
    const std::size_t n = sequence_y.size();
    const std::size_t stride = workspace.cols();
    const long long tile_rows = static_cast<long long>((m + tile_size - 1) / tile_size);
    const long long tile_cols = static_cast<long long>((n + tile_size - 1) / tile_size);
    int* matrix = workspace.data();
    const char* x = sequence_x.data();
    const char* y = sequence_y.data();
    // One cache line per counter: no false sharing between neighbouring rows.
    std::vector<PaddedProgress> progress(static_cast<std::size_t>(std::max(0LL, tile_rows)));
    for (PaddedProgress& row : progress) {
        row.done.store(0, std::memory_order_relaxed);
    }
    int best = 0;

#pragma omp parallel num_threads(threads) reduction(max : best)
    {
        const long long thread = omp_get_thread_num();
        const long long team = omp_get_num_threads();
        for (long long tile_row = thread; tile_row < tile_rows; tile_row += team) {
            for (long long tile_col = 0; tile_col < tile_cols; ++tile_col) {
                if (tile_row > 0) {
                    const std::atomic<long long>& above =
                        progress[static_cast<std::size_t>(tile_row - 1)].done;
                    while (above.load(std::memory_order_acquire) <= tile_col) {
                        cpu_relax();
                    }
                }
                best = std::max(best,
                                compute_tile(matrix,
                                             stride,
                                             x,
                                             y,
                                             local_scoring,
                                             static_cast<std::size_t>(tile_row),
                                             static_cast<std::size_t>(tile_col),
                                             tile_size,
                                             m,
                                             n));
                progress[static_cast<std::size_t>(tile_row)].done.store(
                    tile_col + 1, std::memory_order_release);
            }
        }
    }
    return best;
}

LinearWorkspace::LinearWorkspace(std::size_t sequence_x_length,
                                 std::size_t sequence_y_length) {
    resize(sequence_x_length, sequence_y_length);
}

void LinearWorkspace::resize(std::size_t sequence_x_length,
                             std::size_t sequence_y_length) {
    if (sequence_x_length == std::numeric_limits<std::size_t>::max() ||
        sequence_y_length == std::numeric_limits<std::size_t>::max()) {
        throw std::length_error("sequence is too large");
    }
    diagonal_length_ = sequence_x_length + 1;
    row_length_ = sequence_y_length + 1;
    diagonals_.assign(3 * diagonal_length_, 0);
    rows_.assign(2 * row_length_, 0);
}

namespace {

void validate_linear(const std::string& sequence_x,
                     const std::string& sequence_y,
                     const Scoring& scoring,
                     const LinearWorkspace& workspace) {
    if (scoring.gap < 0) {
        throw std::invalid_argument("gap penalty must be non-negative");
    }
    if (workspace.diagonal_length() != sequence_x.size() + 1 ||
        workspace.row_length() != sequence_y.size() + 1) {
        throw std::invalid_argument("workspace dimensions do not match the sequences");
    }
}

}  // namespace

int sequential_linear(const std::string& sequence_x,
                      const std::string& sequence_y,
                      const Scoring& scoring,
                      LinearWorkspace& workspace) {
    validate_linear(sequence_x, sequence_y, scoring, workspace);
    const Scoring local_scoring = scoring;
    const std::size_t m = sequence_x.size();
    const std::size_t n = sequence_y.size();
    int* previous = workspace.rows();
    int* current = previous + workspace.row_length();
    std::fill(previous, previous + 2 * workspace.row_length(), 0);
    int best = 0;

    for (std::size_t i = 1; i <= m; ++i) {
        // Distinct restrict-qualified rows let the compiler keep H(i,j-1) in
        // a register, matching the full-matrix sweep's store-to-load reuse.
        const int* __restrict above = previous;
        int* __restrict row = current;
        const char xi = sequence_x[i - 1];
        int left = 0;
        row[0] = 0;
        for (std::size_t j = 1; j <= n; ++j) {
            left = update_cell(above[j - 1], above[j], left, xi, sequence_y[j - 1], local_scoring);
            row[j] = left;
            best = std::max(best, left);
        }
        std::swap(previous, current);
    }
    return best;
}

int cell_wavefront_linear(const std::string& sequence_x,
                          const std::string& sequence_y,
                          const Scoring& scoring,
                          int threads,
                          LinearWorkspace& workspace) {
    validate_linear(sequence_x, sequence_y, scoring, workspace);
    if (threads <= 0) {
        throw std::invalid_argument("threads must be positive");
    }
    const Scoring local_scoring = scoring;
    const long long m = static_cast<long long>(sequence_x.size());
    const long long n = static_cast<long long>(sequence_y.size());
    const std::size_t length = workspace.diagonal_length();
    int* buffers = workspace.diagonals();
    // Index 0 is the H(0, j) boundary and is never written.  A buffer is
    // reused every third diagonal; the only boundary cell a diagonal reads
    // beyond what its predecessor wrote, H(k-1, 0), sits at an index larger
    // than any earlier diagonal in that buffer reached, so it is still 0.
    std::fill(buffers, buffers + 3 * length, 0);
    const char* x = sequence_x.data();
    const char* y = sequence_y.data();
    int best = 0;

#pragma omp parallel num_threads(threads) reduction(max : best)
    {
        for (long long diagonal = 2; diagonal <= m + n; ++diagonal) {
            int* __restrict current = buffers + static_cast<std::size_t>(diagonal % 3) * length;
            const int* __restrict previous =
                buffers + static_cast<std::size_t>((diagonal - 1) % 3) * length;
            const int* __restrict previous2 =
                buffers + static_cast<std::size_t>((diagonal - 2) % 3) * length;
            const long long first_i = std::max(1LL, diagonal - n);
            const long long last_i = std::min(m, diagonal - 1);
#pragma omp for schedule(static)
            for (long long i = first_i; i <= last_i; ++i) {
                // H(i-1,j-1) is on diagonal k-2 at row i-1; H(i-1,j) and
                // H(i,j-1) are on diagonal k-1 at rows i-1 and i.
                const int value = update_cell(previous2[i - 1],
                                              previous[i - 1],
                                              previous[i],
                                              x[i - 1],
                                              y[diagonal - i - 1],
                                              local_scoring);
                current[i] = value;
                best = std::max(best, value);
            }
        }
    }
    return best;
}

namespace {

// Single-thread form of cell_wavefront_linear without any OpenMP construct,
// so batch workers do not open a nested parallel region per pair.  The
// diagonal loop body is identical and is vectorized the same way.
int cell_linear_serial(const std::string& sequence_x,
                       const std::string& sequence_y,
                       const Scoring& scoring,
                       LinearWorkspace& workspace) {
    validate_linear(sequence_x, sequence_y, scoring, workspace);
    const Scoring local_scoring = scoring;
    const long long m = static_cast<long long>(sequence_x.size());
    const long long n = static_cast<long long>(sequence_y.size());
    const std::size_t length = workspace.diagonal_length();
    int* buffers = workspace.diagonals();
    std::fill(buffers, buffers + 3 * length, 0);
    const char* x = sequence_x.data();
    const char* y = sequence_y.data();
    int best = 0;
    for (long long diagonal = 2; diagonal <= m + n; ++diagonal) {
        int* __restrict current = buffers + static_cast<std::size_t>(diagonal % 3) * length;
        const int* __restrict previous =
            buffers + static_cast<std::size_t>((diagonal - 1) % 3) * length;
        const int* __restrict previous2 =
            buffers + static_cast<std::size_t>((diagonal - 2) % 3) * length;
        const long long first_i = std::max(1LL, diagonal - n);
        const long long last_i = std::min(m, diagonal - 1);
        for (long long i = first_i; i <= last_i; ++i) {
            const int value = update_cell(previous2[i - 1],
                                          previous[i - 1],
                                          previous[i],
                                          x[i - 1],
                                          y[diagonal - i - 1],
                                          local_scoring);
            current[i] = value;
            best = std::max(best, value);
        }
    }
    return best;
}

}  // namespace

// Inter-sequence parallelism: many independent pairs, one pair per thread at a
// time.  There are no dependencies between pairs, so this is the thread-scaling
// ceiling for this CPU.  Each pair is scored either by the scalar two-row
// sweep or by the single-thread SIMD diagonal kernel.
long long batch_score(const std::vector<std::string>& sequences_x,
                      const std::vector<std::string>& sequences_y,
                      const Scoring& scoring,
                      int threads,
                      bool simd,
                      std::vector<LinearWorkspace>& workspaces) {
    if (threads <= 0) {
        throw std::invalid_argument("threads must be positive");
    }
    if (sequences_x.size() != sequences_y.size() ||
        workspaces.size() < static_cast<std::size_t>(threads)) {
        throw std::invalid_argument("batch inputs or workspaces are inconsistent");
    }
    const long long pairs = static_cast<long long>(sequences_x.size());
    long long total = 0;
#pragma omp parallel for num_threads(threads) schedule(dynamic, 1) reduction(+ : total)
    for (long long pair = 0; pair < pairs; ++pair) {
        LinearWorkspace& workspace = workspaces[static_cast<std::size_t>(omp_get_thread_num())];
        const std::string& x = sequences_x[static_cast<std::size_t>(pair)];
        const std::string& y = sequences_y[static_cast<std::size_t>(pair)];
        total += simd ? cell_linear_serial(x, y, scoring, workspace)
                      : sequential_linear(x, y, scoring, workspace);
    }
    return total;
}

bool is_batch(Algorithm algorithm) noexcept {
    return algorithm == Algorithm::BatchSequential || algorithm == Algorithm::BatchSimd;
}

bool uses_linear_workspace(Algorithm algorithm) noexcept {
    return algorithm == Algorithm::SequentialLinear ||
           algorithm == Algorithm::CellWavefrontLinear || is_batch(algorithm);
}

const char* algorithm_name(Algorithm algorithm) noexcept {
    switch (algorithm) {
        case Algorithm::Sequential:
            return "sequential";
        case Algorithm::CellWavefront:
            return "cell_wavefront";
        case Algorithm::TiledWavefront:
            return "tiled_wavefront";
        case Algorithm::SequentialLinear:
            return "sequential_linear";
        case Algorithm::CellWavefrontLinear:
            return "cell_linear";
        case Algorithm::TiledTasks:
            return "tiled_tasks";
        case Algorithm::TiledPipeline:
            return "tiled_pipeline";
        case Algorithm::BatchSequential:
            return "batch_seq";
        case Algorithm::BatchSimd:
            return "batch_simd";
    }
    return "unknown";
}

Algorithm parse_algorithm(const std::string& name) {
    if (name == "sequential" || name == "seq") {
        return Algorithm::Sequential;
    }
    if (name == "cell_wavefront" || name == "wavefront" || name == "cell") {
        return Algorithm::CellWavefront;
    }
    if (name == "tiled_wavefront" || name == "tiled" || name == "tile") {
        return Algorithm::TiledWavefront;
    }
    if (name == "sequential_linear" || name == "seq_linear") {
        return Algorithm::SequentialLinear;
    }
    if (name == "cell_linear" || name == "cell_wavefront_linear") {
        return Algorithm::CellWavefrontLinear;
    }
    if (name == "tiled_tasks" || name == "tasks") {
        return Algorithm::TiledTasks;
    }
    if (name == "tiled_pipeline" || name == "pipeline") {
        return Algorithm::TiledPipeline;
    }
    if (name == "batch_seq") {
        return Algorithm::BatchSequential;
    }
    if (name == "batch_simd") {
        return Algorithm::BatchSimd;
    }
    throw std::invalid_argument("unknown algorithm: " + name);
}

}  // namespace sw
