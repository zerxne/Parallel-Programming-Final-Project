# Smith–Waterman Wavefront Parallelization

Final project for Parallel Programming, NYCU, Fall 2026.
Team: 劉豐萱, 吳尚璇, 江怜儀.

We compute the Smith–Waterman local-alignment score of a single DNA pair in
C++17 with OpenMP and look at what actually limits the anti-diagonal wavefront
on a multi-core CPU. No sequence-alignment library is used; every kernel is
written from scratch.

The short version: the textbook cell-level wavefront loses to the sequential
code because it walks a row-major matrix along diagonals and misses the cache
on almost every cell (we checked this with `perf`). Storing three contiguous
diagonals fixes the memory order and lets GCC vectorize the loop. For the tiled
version, the per-diagonal barrier is the main cost, and a simple row pipeline
with point-to-point synchronization removes most of it.

## Results

Intel Core i9-10900X (10 cores, 20 threads), 8192×8192 unless noted.
Speedup is measured against the sequential full-matrix kernel.

| Kernel | Best speedup | Notes |
|---|---|---|
| Cell-level wavefront | 0.75× | Load is balanced, but nearly every cell is a cache miss |
| Tiled wavefront, one barrier per tile diagonal | 2.91× | |
| Tiled, OpenMP `task depend` | 1.63× | 65,536 tasks at B=32; task overhead outweighs the saved barriers |
| Tiled, row pipeline | 6.75× | Scales almost as well as fully independent work |
| Linear-space cell wavefront (3 diagonals + SIMD) | 9.18×, and 27.67× at 65536² | Already 6.43× on one thread |

The full analysis is in the report (`report/main.tex`, written in Chinese).

## Build and test

```bash
make -j      # bin/sw_bench, bin/sw_bench_novec, bin/test_correctness
make test    # should end with "All Smith-Waterman correctness tests passed."
```

Run a single comparison:

```bash
./bin/sw_bench --algorithm all --length-x 2048 --length-y 2048 \
  --threads 10 --tile-size 32 --warmup 1 --repetitions 5
```

Available `--algorithm` values: `sequential`, `sequential_linear`,
`cell_wavefront`, `cell_linear`, `tiled_wavefront`, `tiled_tasks`,
`tiled_pipeline`, `batch_seq`, `batch_simd` (the batch kernels take
`--batch N`). Other options include `--seed`, `--similarity`, `--match`,
`--mismatch`, `--gap` and `--csv`; see `./bin/sw_bench --help`.

`bin/sw_bench_novec` is the same program built with `-fno-tree-vectorize`. We
use it to separate the effect of SIMD from the effect of the memory layout.

## Reproducing the experiments

```bash
make benchmark-full   # 470 settings x 5 runs, plus perf counters (about 5 min)
make analyze          # re-run the analysis on results/raw/full.csv only
make report           # report  -> report/build/main.pdf
make slides           # beamer  -> presentation/build/main.pdf
```

A few things to know before running the benchmarks:

- Use an idle machine. If any other process needs a CPU while all 20 logical
  CPUs are taken, the barrier-heavy kernels slow down by orders of magnitude
  (see Section 5.8 of the report).
- `perf` needs `/proc/sys/kernel/perf_event_paranoid` set to 0 or lower.
- The OpenMP settings (`OMP_PLACES=cores`, `OMP_PROC_BIND=close`) are fixed in
  `scripts/run_benchmarks.py`, so setting them in the shell has no effect.

`make package` collects the report, the slides and a source zip into `dist/`.
That folder is a local build output and is not tracked in git.

## Repository layout

```text
include/, src/       kernels and the sw_bench command-line tool
tests/               correctness tests (hand-checked cases, random cross-checks,
                     synchronization stress tests)
scripts/             benchmark runner, perf counters, environment capture,
                     analysis, packaging
results/raw/         raw timings for every run (full.csv, perf.csv)
results/processed/   summary.csv: median, MAD, speedup, efficiency, GCUPS,
                     load-balance bound
results/figures/     figures used in the report and slides
results/archive/     earlier runs, including the ones taken with a background
                     process running (used in Section 5.8 of the report)
report/              ACM sigconf report (XeLaTeX) and generated tables
presentation/        beamer slides and the PowerPoint generator
docs/                design notes, experiment guide, Q&A prep, contributions,
                     review log (in Chinese)
2.pptx               presentation slides
Proposal_2.pdf       project proposal
```

## Requirements

- g++ with C++17 and OpenMP, GNU Make, Linux `perf`
- Python 3 with Matplotlib
- For the report and slides: XeLaTeX, latexmk, acmart, xeCJK, Noto CJK fonts,
  beamer

On Ubuntu 20.04:

```bash
sudo apt install build-essential linux-tools-common python3-matplotlib latexmk texlive-xetex \
  texlive-publishers texlive-lang-chinese texlive-latex-extra fonts-noto-cjk
```

The PowerPoint version of the slides is built separately; see
[presentation/pptx/README.md](presentation/pptx/README.md).
