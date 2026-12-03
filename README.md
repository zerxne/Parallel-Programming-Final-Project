# Smith–Waterman Wavefront Parallelization

NYCU Parallel Programming (Fall 2026) final project · 劉豐萱、吳尚璇、江怜儀

以 C++17 + OpenMP 自行實作 Smith–Waterman 最佳局部比對分數的平行化，分析什麼東西真正限制了 wavefront 的加速，並逐步修正。沒有使用任何內建平行化的序列比對函式庫。

We parallelize the Smith–Waterman local-alignment score on a 10-core CPU, find out what limits anti-diagonal wavefront parallelism (memory order and per-diagonal barriers, confirmed with hardware counters), and fix both.

## 主要結果（Intel i9-10900X，8192×8192 除非另外註明）

| Kernel | 最佳 speedup | 重點 |
|---|---|---|
| Cell-level wavefront | 0.75× | 工作分配完美（U = 100%），但每個 cell 都 cache miss |
| Tiled wavefront（每條 tile 對角線一次 barrier） | 2.91× | |
| Tiled，OpenMP `task depend` | 1.63× | B=32 時 65,536 個 task，管理成本高於 barrier |
| **Tiled，row pipeline（point-to-point 同步）** | **6.75×** | 擴展性接近無相依時的上限 |
| **線性空間 cell wavefront（3 條連續對角線 + SIMD）** | 9.18×；65,536² 時 **27.67×** | 1 thread 就有 6.43× |

詳細分析見 [`dist/Final_Report.pdf`](dist/Final_Report.pdf)，簡報見 [`dist/Presentation.pptx`](dist/Presentation.pptx)。

## 快速開始

```bash
make -j          # build bin/sw_bench, bin/sw_bench_novec, bin/test_correctness
make test        # correctness tests: known answers, cross-checks, sync stress
./bin/sw_bench --algorithm all --length-x 2048 --length-y 2048 \
  --threads 10 --tile-size 32 --warmup 1 --repetitions 5
```

`make test` 最後應顯示 `All Smith-Waterman correctness tests passed.`

可用的 kernel（`--algorithm`）：`sequential`、`sequential_linear`、`cell_wavefront`、`cell_linear`、`tiled_wavefront`、`tiled_tasks`、`tiled_pipeline`、`batch_seq`、`batch_simd`（後兩者搭配 `--batch N`）。

## 重現完整實驗與報告

```bash
make benchmark-full   # 470 settings x 5 runs + perf counters (~5 min on an idle machine)
make report           # ACM sigconf report  -> report/build/main.pdf
make slides           # beamer slides       -> presentation/build/main.pdf
make package          # dist/: report, slides, source zip
```

- 量測前請確認機器閒置：細粒度 barrier 程式在所有 logical CPU 都被佔用時會崩潰（見報告 §5.8）。
- `perf` 量測需要 `/proc/sys/kernel/perf_event_paranoid` ≤ 0。
- PowerPoint 版簡報的產生方式見 [`presentation/pptx/README.md`](presentation/pptx/README.md)。

## 目錄

```text
include/, src/         三種 sequential/wavefront 家族的 kernels 與 benchmark CLI
tests/                 正確性測試（手算答案、隨機 cross-check、同步壓力測試）
scripts/               實驗執行、perf 量測、環境記錄、分析、打包
results/raw/           每次量測的原始 CSV（full.csv、perf.csv）
results/processed/     median、MAD、speedup、efficiency、GCUPS、load-balance bound
results/figures/       報告與簡報共用的圖
results/archive/       早期量測（含背景程式干擾時的數據，供報告 §5.8 對照）
report/                ACM sigconf 報告（XeLaTeX）與自動產生的表格
presentation/          beamer 簡報與 PowerPoint 產生器
docs/                  架構、實驗說明、Q&A 準備、分工、修正紀錄
proposal/              原始 proposal PDF
dist/                  繳交用的報告與簡報
```

## 工具需求

- GNU g++（C++17、OpenMP）、GNU Make、Linux `perf`
- Python 3 + Matplotlib（分析與圖表）
- XeLaTeX、latexmk、acmart、xeCJK、Noto CJK fonts、beamer（報告與簡報）

Ubuntu 20.04：

```bash
sudo apt install build-essential linux-tools-common python3-matplotlib latexmk texlive-xetex \
  texlive-publishers texlive-lang-chinese texlive-latex-extra fonts-noto-cjk
```

## 文件

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：程式與研究架構
- [docs/EXPERIMENT_GUIDE.md](docs/EXPERIMENT_GUIDE.md)：實驗操作與結果解讀
- [docs/QA_PREP.md](docs/QA_PREP.md)：口頭報告 Q&A 準備
- [docs/CONTRIBUTIONS.txt](docs/CONTRIBUTIONS.txt)：組員分工
- [docs/REVIEW_NOTES.md](docs/REVIEW_NOTES.md)：相對初版的修正紀錄
