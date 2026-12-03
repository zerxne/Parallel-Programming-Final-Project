# 實驗操作與結果解讀

## 正式執行前

1. 在預定報告的平台上執行，不要把不同 CPU 的結果混在同一份 raw CSV。
2. 關閉不必要的背景工作，用 `top` 確認沒有長期佔用 CPU 的程式。**這台工作站上的 AnyDesk service 會持續佔用約一顆 logical CPU，量測前必須 `sudo systemctl stop anydesk`**（量完再 `start`），否則 20-thread 結果會崩潰。
3. 不要在量測時開編輯器建立新專案資料夾（VS Code cpptools 索引會把 load average 拉到 6–10）。
4. `make clean && make -j && make test`。

## 完整實驗

```bash
make benchmark-full
```

OpenMP 設定由 `scripts/run_benchmarks.py` 寫死為 proposal 的 `OMP_PLACES=cores`、`OMP_PROC_BIND=close` 與 libgomp 預設 wait policy，並寫入每一列 CSV；shell 中的 `OMP_*` 環境變數不會改變主實驗。

Full profile 包含：

- `scaling`（RQ1）：square sizes `256…8192`，threads `1,2,4,8,10,16,19,20`。19 是為了分離「使用 SMT」與「佔滿所有 logical CPU」。
- `tile`（RQ2）：`4096×4096`、tile `16,32,64,128,256,512`，搭配相同 thread set。
- `shape`（RQ3）：`4096×4096`、`2048×8192`、`1024×16384`，固定 10 threads、tiled 為 `B=32`。
- `scaling` 也包含 `sequential_linear`、`cell_linear`（線性空間版本）與 `tiled_tasks`、`tiled_pipeline`（point-to-point 同步，B=32）。`tile` study 對三種 tiled 版本都量。
- `batch`：`batch_seq`、`batch_simd`，640 對 1024² 獨立序列（`--batch 640`），threads 全組。
- `large`：`sequential_linear` 與 `cell_linear` 在 16384²、32768²、65536²（完整矩陣需 1–16 GiB，不跑）。
- `novec`：以 `-fno-tree-vectorize` 編譯的 `bin/sw_bench_novec` 跑 `cell_linear`/`sequential_linear`（8192²、65536²，1/10 threads），分離 SIMD 與 locality。
- `perf`（`scripts/perf_counters.py`，`results/raw/perf.csv`）：8192² 每個 cell 的 cycles、instructions、`mem_load_retired.l1/l2/l3_miss`。每個設定跑 1 次與 6 次 kernel 取差值，扣除輸入生成與首次觸碰記憶體的成本。需要 `perf` 且 `/proc/sys/kernel/perf_event_paranoid` ≤ 0（本機為 0）。
- `smt`（診斷）：cell `4096²` 與 tiled `8192²`（`B=32`），threads `16,19,20`，`OMP_WAIT_POLICY=ACTIVE` 與 `PASSIVE`；預設 policy 的對照點取自 `scaling`。
- 每個設定 warm-up 1 次、量測 5 次、固定 seed 42 與 similarity 0.25。

`benchmark-full` 會在量測前後把 `uptime` 與最耗 CPU 的 processes 寫進 `results/environment.txt`。

## 為什麼 20 threads 會崩潰

Wavefront 每條 diagonal（cell-level 有 `m+n-1` 條）都有一個 barrier。20 個 workers 綁滿 20 個 logical CPUs 時，只要任何其他 process 需要 CPU，就有一個 worker 被分時；其餘 19 個在 barrier 等它。預設 wait policy 會先 spin 再 futex sleep，喚醒延遲為毫秒等級，乘上上萬個 barriers 就變成數秒到數十秒。

證據（2026-11-30 本機）：

| 設定 | 16 threads | 19 threads | 20 threads |
|---|---|---|---|
| cell 4096², cores/close, default wait | 0.017 s | 0.018 s | 30.6 s |
| tiled 8192² B=32, cores/close, default wait | — | 0.038 s | 1.96 s |
| tiled 8192² B=32, threads/spread, ACTIVE | 0.039 s | 0.039 s | 0.81 s |

16 與 19 threads 同樣使用 SMT、同樣有兩個 workers 共用一個 core place，卻完全正常，所以原始版本「SMT 讓兩個 workers 共用 core place 導致崩潰」的解釋不成立；改用 `threads/spread/ACTIVE` 只是減輕而沒有消除崩潰。

2026-12-01 停止 AnyDesk 後以相同設定重跑：cell 4096² 在 19/20 threads 為 16.7/17.0 ms，tiled 8192² 為 36.5/37.9 ms，崩潰完全消失，證實原因是背景程式佔用 CPU。

## 單一案例診斷

```bash
./bin/sw_bench --algorithm all \
  --length-x 4096 --length-y 4096 \
  --threads 10 --tile-size 32 \
  --seed 42 --similarity 0.25 \
  --warmup 1 --repetitions 5
```

若 parallel score 不同，程式會以 non-zero exit code 停止。效能測試腳本使用 `--no-verify` 以免每個 case 多跑一次 sequential reference；取而代之的是 `analyze_results.py` 在產生任何圖表前逐筆檢查每個 score 都等於同輸入的 sequential score，任何不符都會讓分析中止。

## 分析

```bash
python3 scripts/analyze_results.py results/raw/full.csv
```

輸出：

- `results/processed/summary.csv`：median、MAD、min/max、speedup、efficiency、GCUPS、stage 數、單一階段最大工作數、load-balance 上界 `U_p`。
- `results/figures/speedup_scaling.pdf`（thread 與 size 兩個維度）、`tile_sensitivity.pdf`、`shape_sensitivity.pdf`。
- `report/generated/*.tex`：report 與 slides 直接引用的數字和表格（含 `size_table`、`smt_table`）。

解讀時要同時看正確性、絕對時間、speedup、`U_p`、問題大小、矩陣形狀與 tile。`p·U_p` 是排程允許的 speedup 上限；量測值與它的差距來自同步與記憶體，而不是工作分配。某個版本比 sequential 慢仍是有效結果，不可刪掉不利資料。
