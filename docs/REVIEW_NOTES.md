# 審查與修正紀錄（2026-11-30）

對照標準：課程 final project 規定（https://nycu-sslab.github.io/PP-f26/project/）與 `proposal/Proposal_2.pdf`。
本文件記錄相對初版專案（2026-11-17 / 11-30 版本）的修正。初版的量測數據保留在 `results/archive/`。

## 1. 確認沒有問題的部分

- 三個 kernel 的 recurrence、diagonal / tile 邊界、相依順序（每條 diagonal 一次 implicit barrier）、`reduction(max)` 都正確；原有測試與新增測試全部通過。
- 計時邊界符合 proposal：資料生成、配置、驗證都在計時外。
- 沒有使用內建平行化的序列比對函式庫（符合課程規定）。
- Report 採 ACM sigconf（9 pt），課程要求的章節齊全。

## 2. 錯誤（會影響結論）

| # | 問題 | 修正 |
|---|---|---|
| E1 | **20-thread 崩潰被誤診。** v2 報告、簡報、`WORK_COMPLETED.md` 都說原因是「進入 SMT 後兩個 workers 共用 core place」或「全 SMT 下的 barrier/resource contention」。但 16 與 19 threads 一樣使用 SMT 與共用 core place，卻完全正常。真正原因：AnyDesk service 常駐佔用約 100% 的一顆 CPU，20 個 workers 綁滿 20 顆 logical CPU 時必有一個被分時，每條 diagonal 的 barrier 都等它。實測 cell 4096²：19 threads 0.018 s、20 threads 30.6 s。 | 新增 19 threads 與 `smt` 診斷 study（ACTIVE/PASSIVE），報告新增 §5.4、簡報新增 challenge 頁，說明正確原因。 |
| E2 | **因誤診而偏離 proposal 的 OpenMP 設定，且沒有修好。** v2 改用 `threads/spread/ACTIVE`，8192² 在 20 threads 仍慢 10–20 倍（cell 4.09 s vs 16 threads 0.216 s）。 | 主實驗回到 proposal 的 `cores/close` + 預設 wait policy；ACTIVE/PASSIVE 只放在診斷 study。結果：PASSIVE 消除崩潰（cell 4096² 19/20 threads = 205/214 ms），但每個 barrier 都要喚醒，cell 在所有 thread 數都慢約 10 倍；ACTIVE 在 `cores/close` 下反而更糟（131 s）。 |
| E3 | **報告聲稱「正式量測在低負載狀態一次完成」**，但量測期間 AnyDesk 一直佔用一顆 CPU。 | 改為如實描述背景負載，並由 `capture_environment.sh` / Makefile 記錄量測前後負載。 |
| E4 | **Tile 結論沒有數據支持。** 原數據 speedup 隨 B 單調上升，最快的 B=128 剛好在測試範圍邊界，但報告與簡報宣稱「必須由量測找平衡點」「Fewer barriers do not guarantee lower runtime」。 | Tile 範圍延伸到 256、512（4096/512=8 個 tiles < 10 threads），實際量到取捨的兩側。 |
| E6 | **Sequential baseline 被編譯問題拖慢，所有 speedup 被高估約 1.6 倍。** (a) 寫入 `int` matrix 時編譯器無法排除它會改到 `Scoring` 的 `int` 欄位，每個 cell 重新載入分數；(b) match/mismatch 選擇被編成分支，隨機 DNA 上約 25% 預測失敗（perf 量到每次執行約 1700 萬次 branch miss）。8192² sequential 從 172 ms 變 106 ms。 | 所有 kernel 改用 scoring 區域複本與無分支的 cell update；tiled 最佳 speedup 從 4.70× 修正為 2.94×。（2026-12-01 發現） |
| E5 | **Cell-level 最重要的現象沒有解釋。** Cell-level 在 1 thread 就比 sequential 慢 5–7 倍，報告只籠統歸因於 overhead。實際原因是 row-major matrix 沿 anti-diagonal 走訪，每個 cell 落在不同 cache line。 | 報告 §3.2、§5.1 用 1-thread GCUPS 隨尺寸下降的數據說明（並註明未用 hardware counter 驗證）。 |

## 3. 缺漏（proposal 承諾或課程要求）

| # | 缺漏 | 依據 | 修正 |
|---|---|---|---|
| M1 | 沒有報告 cell/tile 的 wavefront 階段數與可用工作數 | Proposal §6.2 | `summary.csv` 與報告表格加入 stages、max width/tiles |
| M2 | 沒有 load-balancing 指標 | 課程簡報要求 evaluation 含 load balancing | 新增依 OpenMP static schedule 計算的上界 `U_p`（報告 §3.4），圖中畫出 `p·U_p` |
| M3 | RQ1 問「隨序列長度」變化，但報告只呈現最大尺寸 | Proposal RQ1 | 新增 size table 與 Fig. 2(b) |
| M4 | 測試沒有 gap 案例、完全相同的長序列、高相似度序列 | Proposal §6.1、§6.2 | 新增 4 個 gap/mismatch 手算案例、長度至 1000 的相同序列（答案 2n）、1–20% 突變序列、20 threads 的案例 |
| M5 | 報告只有 median，沒有離散程度 | Proposal §6.2「報告 median 與離散程度」 | 表格加入 MAD |
| M6 | Abstract 沒有任何量化結果 | 課程：讀者只看 abstract 就該知道大致成果 | 改寫 abstract（87 words，≤100） |
| M7 | Introduction 沒有 state of the art | 課程 report 規定 | 補上 SIMD / GPU / survey 的現況與單一序列對的定位 |
| M8 | 簡報的 Challenges 沒有提到實際遇到的最大問題 | 課程簡報規定第 7 項 | 新增「20-Thread Collapse」頁 |

## 4. 次要問題

- README 指示 `OMP_PLACES=... make benchmark-full`，但 v2 腳本會強制覆寫環境變數，指令實際無效。已改寫說明。
- 報告寫死「128 個 configurations、640 筆、129 行」。改為由分析腳本產生 macro。
- `capture_environment.sh` 的 CXXFLAGS 與 OMP 設定只是印出寫死的字串，不是實際值。改為從 Makefile 讀取，並記錄背景負載。
- v2 的 speedup 分母以 OMP 設定為 key，但 sequential 不使用 OpenMP；若診斷 study 使用不同 wait policy，會找不到分母。改為以輸入為 key。
- Related work 改為逐篇比較異同（課程要求 compare and contrast）。

## 5. 需要組員自行確認

- **Member contributions** 沿用 proposal 的暫定分工，提交前請依實際工作修改（report §9、簡報最後一頁）。
- 正式數據是在 AnyDesk 停止時量的（2026-12-01）。**AnyDesk 目前仍是停止狀態**，需要遠端連線時請自行 `sudo systemctl start anydesk`。
- 簡報需三人排練到 10 分鐘內，且不能照稿念。

## 6. 最終結果（2026-12-01，AnyDesk 停止、機器閒置；172 個設定 × 5 次，全部 score 通過驗證）

| 項目 | 結果 |
|---|---|
| 8192² 最佳 | tiled、19 threads，4.70×（1.84 GCUPS）；10 threads 4.44× |
| 8192² cell-level | 最高 0.68×，從未贏過 sequential；1 thread 只有 0.14× |
| Tile size（4096²、10 threads） | B=16 4.32×、B=128 **8.04×**、B=512 5.44×（U₁₀=43%）——取捨的兩側都量到了 |
| Shape（10 threads） | cell：狹長最慢（1.85× vs 2.52×）；tiled：狹長反而最快（6.75× vs 5.47×），與 U₁₀ 預測相反，報告中以 locality 假說說明 |
| 20 threads（閒置） | 完全正常：cell 4096² 19/20 threads = 16.7/17.0 ms；tiled 8192² = 36.5/37.9 ms |
| 20 threads（AnyDesk 執行中，2026-11-30） | cell 4096² 18.2 ms → 30.7 s；tiled 8192² 39.8 ms → 1.96 s |

停掉 AnyDesk 後 20 threads 恢復正常，直接證實崩潰來自背景程式佔用 CPU，與 SMT 無關。有 AnyDesk 的那次量測保留在 `results/archive/`，只用在報告 §5.4 的對照表。

報告中原本預先寫好、但被數據推翻的敘述（ACTIVE 會改善、狹長矩陣應選較小 tile、4 threads 時 B=512 最佳、16 threads 最佳）都已依實測改寫。

## 7. 新增實驗（2026-12-01，為 12/3 報告加強）

1. **perf hardware counters**（`scripts/perf_counters.py`，`make perf`）：8192² 每個 cell 的 cycles、instructions、L1/L2/L3 load miss。原版 cell-level 每個 cell 約 1.04 次 L1 miss、1.03 次 L2 miss、0.65 次 L3 miss，79 cycles/cell；sequential 幾乎沒有 miss，6.9 cycles/cell。記憶體瓶頸從推測變成證據。
2. **線性空間 cell wavefront**（`cell_linear`）：只保留三條連續 anti-diagonal（8192² 約 96 KiB）。同時加入兩列的 `sequential_linear` 作為對照。結果：
   - 8192²：1 thread 6.37×、最佳 4 threads 8.93×（threads 只多 1.4 倍：向量化後一條 diagonal 約 1 µs ≈ 一次 barrier）。
   - 65536²：10 threads 19.7 GCUPS、相對 sequential 30.2×（threads 多 4.2 倍）。
   - 關閉向量化對照（`bin/sw_bench_novec`）：只修存取順序，1 thread 約等於 sequential；1-thread 的增益幾乎全來自 SIMD。但沒有 SIMD 時 thread 擴展較好（65536² 10 threads 8.0 倍）。
3. 實驗矩陣從 172 增加到 262 個設定。

**新工作的組員分工請自行填入**（報告 §8、簡報最後一頁目前仍是原本的分工）。

## 8. Point-to-point 同步與獨立序列上限（2026-12-01 晚）

1. **`tiled_tasks`**：OpenMP `task depend`，一個 thread 依 row-major 建立每個 tile 的 task，只相依上方與左方 tile。
2. **`tiled_pipeline`**：tile rows round-robin 分給 threads，每列一個獨佔 cache line 的 atomic 進度計數器（release store / acquire load），只等正上方的 tile。三個 tiled 版本共用同一個 tile 計算函式。
3. **`batch_seq` / `batch_simd`**：640 對 1024² 獨立序列（cell 數為 8192² 的 10 倍），`schedule(dynamic,1)`，作為沒有相依時的 thread 擴展上限。
4. **反向對照**：在副本中拿掉 `depend` 子句或 pipeline 的等待迴圈，correctness tests 立即失敗；正式版本全部通過。（GCC 9 對只出現在 depend 子句的變數會誤報 unused，可忽略。）
5. 新增 `synchronization_stress` 測試（B=1/2/5、3/8/20 threads、重複 20 次）與 `batch_cases` 測試。

結果（470 個設定 × 5 次，全部 score 通過驗證）：

| 項目 | 結果 |
|---|---|
| 8192²、B=32 | barrier 最佳 2.91× → **pipeline 6.75×**（20 threads）；tasks 只有 1.6×（65536 個 task 太多） |
| Pipeline 增益來源 | 1 thread 就快 2 倍（L2 miss/cell 0.032 → <0.001，perf 證實）；10 threads 對自身 1 thread 9.2 倍（barrier 7.5 倍） |
| 4096²、10 threads | B=128 時 tasks 4.81×、barrier 4.68×、pipeline 5.49×；pipeline 對 tile size 最不敏感 |
| 獨立序列上限 | 純量 10 threads 9.7 倍、20 threads 11.8 倍；SIMD 37.9 GCUPS |

報告 6 頁、簡報 17 頁。**17 頁在 10 分鐘內偏多**，建議把 RQ3 shape 或 Related Work 濃縮，或把部分頁面移到備用投影片。
