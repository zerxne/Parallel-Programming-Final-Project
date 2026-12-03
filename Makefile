CXX ?= g++
CPPFLAGS ?= -Iinclude
CXXFLAGS ?= -O3 -march=native -std=c++17 -Wall -Wextra -Wpedantic
OPENMP_FLAGS ?= -fopenmp
LDFLAGS ?=

BUILD_DIR := build
BIN_DIR := bin
COMMON_OBJECT := $(BUILD_DIR)/smith_waterman.o

.PHONY: all test benchmark-quick benchmark-full perf analyze report slides package clean

all: $(BIN_DIR)/sw_bench $(BIN_DIR)/sw_bench_novec $(BIN_DIR)/test_correctness

$(BUILD_DIR) $(BIN_DIR):
	mkdir -p $@

$(COMMON_OBJECT): src/smith_waterman.cpp include/smith_waterman.hpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(OPENMP_FLAGS) -c $< -o $@

$(BUILD_DIR)/main.o: src/main.cpp include/smith_waterman.hpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(OPENMP_FLAGS) -c $< -o $@

$(BUILD_DIR)/test_correctness.o: tests/test_correctness.cpp include/smith_waterman.hpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(OPENMP_FLAGS) -c $< -o $@

$(BIN_DIR)/sw_bench: $(COMMON_OBJECT) $(BUILD_DIR)/main.o | $(BIN_DIR)
	$(CXX) $^ $(OPENMP_FLAGS) $(LDFLAGS) -o $@

# Same kernels with auto-vectorization disabled: separates the effect of SIMD
# from the effect of contiguous anti-diagonal storage in cell_linear.
$(BUILD_DIR)/smith_waterman_novec.o: src/smith_waterman.cpp include/smith_waterman.hpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -fno-tree-vectorize $(OPENMP_FLAGS) -c $< -o $@

$(BIN_DIR)/sw_bench_novec: $(BUILD_DIR)/smith_waterman_novec.o $(BUILD_DIR)/main.o | $(BIN_DIR)
	$(CXX) $^ $(OPENMP_FLAGS) $(LDFLAGS) -o $@

$(BIN_DIR)/test_correctness: $(COMMON_OBJECT) $(BUILD_DIR)/test_correctness.o | $(BIN_DIR)
	$(CXX) $^ $(OPENMP_FLAGS) $(LDFLAGS) -o $@

test: $(BIN_DIR)/test_correctness
	./$(BIN_DIR)/test_correctness

benchmark-quick: all test
	python3 scripts/run_benchmarks.py --profile quick --output results/raw/quick.csv
	python3 scripts/analyze_results.py results/raw/quick.csv

benchmark-full: all test
	bash scripts/capture_environment.sh
	python3 scripts/run_benchmarks.py --profile full --output results/raw/full.csv
	python3 scripts/perf_counters.py --output results/raw/perf.csv
	{ echo; echo "=== background load after benchmark ==="; uptime; ps -eo pid,pcpu,psr,comm --sort=-pcpu | head -8; } >> results/environment.txt
	python3 scripts/analyze_results.py results/raw/full.csv

perf: all test
	python3 scripts/perf_counters.py --output results/raw/perf.csv

analyze:
	python3 scripts/analyze_results.py results/raw/full.csv

report:
	latexmk -xelatex -synctex=1 -interaction=nonstopmode -file-line-error -outdir=report/build report/main.tex

slides:
	latexmk -xelatex -synctex=1 -interaction=nonstopmode -file-line-error -outdir=presentation/build presentation/main.tex

package: all test analyze report slides
	python3 scripts/package_submission.py

clean:
	rm -rf $(BUILD_DIR) $(BIN_DIR) report/build presentation/build dist
