#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace sw {

struct Scoring {
    int match = 2;
    int mismatch = -1;
    int gap = 2;
};

enum class Algorithm {
    Sequential,
    CellWavefront,
    TiledWavefront,
    SequentialLinear,
    CellWavefrontLinear,
    TiledTasks,
    TiledPipeline,
    BatchSequential,
    BatchSimd,
};

class Workspace {
public:
    Workspace() = default;
    Workspace(std::size_t sequence_x_length, std::size_t sequence_y_length);

    void resize(std::size_t sequence_x_length, std::size_t sequence_y_length);
    void reset_boundaries();

    std::size_t rows() const noexcept { return rows_; }
    std::size_t cols() const noexcept { return cols_; }
    int* data() noexcept { return matrix_.data(); }
    const int* data() const noexcept { return matrix_.data(); }

private:
    std::size_t rows_ = 0;
    std::size_t cols_ = 0;
    std::vector<int> matrix_;
};

// Score-only storage for the linear-space kernels: two DP rows for the
// sequential sweep, and three anti-diagonals indexed by row i for the
// wavefront.  Cells of one anti-diagonal are contiguous, so a diagonal sweep
// streams through memory instead of jumping one matrix row per cell.
class LinearWorkspace {
public:
    LinearWorkspace() = default;
    LinearWorkspace(std::size_t sequence_x_length, std::size_t sequence_y_length);

    void resize(std::size_t sequence_x_length, std::size_t sequence_y_length);

    std::size_t diagonal_length() const noexcept { return diagonal_length_; }
    std::size_t row_length() const noexcept { return row_length_; }
    int* diagonals() noexcept { return diagonals_.data(); }
    int* rows() noexcept { return rows_.data(); }

private:
    std::size_t diagonal_length_ = 0;
    std::size_t row_length_ = 0;
    std::vector<int> diagonals_;
    std::vector<int> rows_;
};

int sequential(const std::string& sequence_x,
               const std::string& sequence_y,
               const Scoring& scoring,
               Workspace& workspace);

int cell_wavefront(const std::string& sequence_x,
                   const std::string& sequence_y,
                   const Scoring& scoring,
                   int threads,
                   Workspace& workspace);

int tiled_wavefront(const std::string& sequence_x,
                    const std::string& sequence_y,
                    const Scoring& scoring,
                    int threads,
                    std::size_t tile_size,
                    Workspace& workspace);

int sequential_linear(const std::string& sequence_x,
                      const std::string& sequence_y,
                      const Scoring& scoring,
                      LinearWorkspace& workspace);

int cell_wavefront_linear(const std::string& sequence_x,
                          const std::string& sequence_y,
                          const Scoring& scoring,
                          int threads,
                          LinearWorkspace& workspace);

int tiled_tasks(const std::string& sequence_x,
                const std::string& sequence_y,
                const Scoring& scoring,
                int threads,
                std::size_t tile_size,
                Workspace& workspace);

int tiled_pipeline(const std::string& sequence_x,
                   const std::string& sequence_y,
                   const Scoring& scoring,
                   int threads,
                   std::size_t tile_size,
                   Workspace& workspace);

// Sum of the scores of independent pairs; workspaces[t] is used by thread t.
long long batch_score(const std::vector<std::string>& sequences_x,
                      const std::vector<std::string>& sequences_y,
                      const Scoring& scoring,
                      int threads,
                      bool simd,
                      std::vector<LinearWorkspace>& workspaces);

bool is_batch(Algorithm algorithm) noexcept;
bool uses_linear_workspace(Algorithm algorithm) noexcept;
const char* algorithm_name(Algorithm algorithm) noexcept;
Algorithm parse_algorithm(const std::string& name);

}  // namespace sw
