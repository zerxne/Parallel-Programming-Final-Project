# Q&A 準備（12/3 報告）

這些是**其他同學或老師在 Q&A 時可能問我們的問題**。課程規定每位同學都要在 Slido 提問，而且問題要針對平行化本身（任務切分、資料相依、load balancing、同步、瓶頸），所以下面這些被問到的機率很高。每題先給一句話的答案，再給可以補充的細節與數字。

> 數字來自 2026-12-01 的正式量測（`results/processed/summary.csv`、`results/raw/perf.csv`），與報告和簡報一致。

---

## 同步與正確性

### Q1. Row pipeline 為什麼不會 deadlock？
**一句話：** 每個 thread 只會等「列號比自己小」的 tile row，而且第 0 列不需要等，所以等待關係不可能形成環。

- Tile rows 依 round-robin 分配，每個 thread 由小到大處理自己的 rows。
- 處理 tile (r, c) 前只等第 r−1 列完成第 c 個 tile；左邊 (r, c−1) 是自己剛做完的。
- 用歸納法：第 0 列從不等待，必定完成；若第 r−1 列能持續前進，第 r 列也能。
- 我們也用壓力測試驗證：tile 大小 1、2、5，3/8/20 threads，重複 20 次，全部通過。

### Q2. Release / acquire 保證了什麼？如果用 relaxed 會怎樣？
**一句話：** 保證「上方 tile 寫進矩陣的值」在下一列讀取之前一定看得到。

- 寫入端：tile 的所有矩陣寫入完成後，才以 `memory_order_release` 寫入進度計數器。
- 讀取端：以 `memory_order_acquire` 讀到 > c 的值，就和那次 release「同步」，之前的寫入全部可見。
- 用 relaxed 時，編譯器或 CPU 可以重排，讀到進度值時矩陣資料不一定已經可見。x86 的硬體記憶體模型比較強，但編譯器重排仍然可能發生，C++ 標準上就是 data race。
- 每個計數器各佔一條 cache line（`alignas(64)`），避免相鄰列互相 false sharing。

### Q3. 你們怎麼確定 task depend 真的有生效？GCC 不是有警告？
**一句話：** 我們做了反向對照：把 `depend` 子句拿掉，測試立刻算錯；正式版本全部通過。

- GCC 9 對「只出現在 depend 子句裡的變數」會誤報 unused variable，這是編譯器的警告問題，不是相依沒生效。
- 同樣把 pipeline 的等待迴圈拿掉，連手算的測例都會錯，證明測試抓得到同步錯誤。

### Q4. 為什麼 cell-level 用 `schedule(static)` 而不是 `dynamic`？
**一句話：** 同一條對角線上每個 cell 的工作量完全相同，static 就已經平均，dynamic 只會增加排程成本。

- 我們算的 load-balance 上界 U_p 在 8192²、10 threads 時是 100%。
- Batch（獨立序列對）才用 `schedule(dynamic,1)`，因為那裡一次分配的是整對序列。

---

## 瓶頸與效能

### Q5. 為什麼 cell-level 版本比 sequential 還慢？工作不是很平均嗎？
**一句話：** 瓶頸是記憶體，不是工作分配：每個 cell 都會 cache miss。

- perf（8192²，1 thread，每個 cell 平均）：cell-level 1.03 次 L1 miss、1.02 次 L2 miss、76.5 cycles；sequential 幾乎 0 miss、7.0 cycles。
- 指令數只多約 25%（25.3 vs 20.0），所以差距幾乎全是等記憶體。
- 原因：row-major 矩陣中，對角線上相鄰的 (i, j) 和 (i+1, j−1) 隔一整個 row（約 32 KB），每個 cell 都在不同 cache line。

### Q6. 為什麼 1 個 thread 的 pipeline 就比 barrier 版快一倍？那不是同步的問題吧？
**一句話：** 對，1 thread 時的增益來自走訪順序（locality），不是同步。

- Pipeline 一列一列由左往右做，左邊 tile 的右邊界還在 cache 裡。
- Barrier 版依 tile 對角線斜著走，每個 tile 都在不同的 tile row，需要的邊界資料早已被擠出 cache。
- perf：L2 miss/cell 從 0.032 降到 <0.001，cycles/cell 從 19.7 降到 10.0。
- 同步的貢獻在多 thread 時才看得到：10 threads 相對自身 1 thread，pipeline 快 9.2 倍，barrier 版 7.5 倍。

### Q7. U_p 怎麼算？代表什麼？
**一句話：** 依 OpenMP static 的實際切法，算每個階段最忙那個 thread 的工作量，得到「同步和記憶體都免費時」最高的 efficiency。

- 寬度 w 的階段：前 (w mod p) 個 threads 拿 ⌈w/p⌉，其餘拿 ⌊w/p⌋；tile 依實際 cell 數計（邊界 tile 較小）。
- U_p = mn / (p · Σ_k 第 k 階段最忙 thread 的 cell 數)，且 speedup ≤ p · U_p。
- 用途：量測值和 p · U_p 的差距 = 同步與記憶體造成的損失。例：tile 512 時一個階段最多 8 個 tiles，10 threads 的 U = 43%，提前預測了 tile 太大時會變慢。

### Q8. 為什麼加了 SIMD 之後，thread 的擴展性反而變差？
**一句話：** SIMD 讓每條對角線的計算變快 6–8 倍，但每條對角線一次 barrier 的成本不變，所以同步佔的比例變高。

- 8192²：向量化後一條對角線約 1 µs，和一次 barrier 差不多 → 最佳只用 4 threads、比 1 thread 快 1.4 倍。
- 65536²：對角線長 8 倍 → 8 threads 快 3.9 倍，達到 sequential 的 27.67 倍。
- 關掉向量化的版本：65536² 用 10 threads 快 8.2 倍（工作重，barrier 比例低），但絕對速度慢很多。

### Q9. Task depend 為什麼比 barrier 還慢？
**一句話：** B=32 時 8192² 有 65,536 個 tasks，每個 task 的建立和相依追蹤成本，和它本身 1024 個 cells 的工作量差不多。

- 只有一個 thread 在建立 tasks，runtime 還要逐一追蹤相依。
- B ≥ 64（4096 個以下的 tasks）後就和 barrier 版相當或更好（4096²、10 threads：B=128 時 4.81× vs 4.68×）。
- 結論：task 寫法最簡潔，但每個 task 要夠大；手寫 pipeline 每次同步只是一次 atomic 讀寫，對小 tile 最有效。

### Q10. 為什麼 20 threads 會崩潰？是 hyper-threading 的問題嗎？
**一句話：** 不是。是背景程式（AnyDesk）佔了一顆 CPU，20 個 workers 綁滿 20 顆 CPU 時有一個要和它分時，每個 barrier 都在等它。

- 證據：16 和 19 threads 同樣用 SMT，卻完全正常；停掉 AnyDesk 用相同設定重跑，20 threads 恢復正常（cell 4096²：30,746 ms → 16.8 ms）。
- 等待策略：PASSIVE 讓等待者讓出 CPU，崩潰消失但每個 barrier 都要喚醒（閒置機器上 cell-level 4096² 從 16.7 ms 變 263 ms，約慢 16 倍）；ACTIVE 一直 spin，崩潰更嚴重。
- 教訓：barrier 很多的程式，機器要閒置，或留一顆 CPU。

### Q11. 離理想的加速還差多少？瓶頸剩下什麼？
**一句話：** Pipeline 的擴展性已經接近「沒有相依」的上限，剩下的差距在單 thread 效率。

- 640 對獨立序列（沒有相依）：10 threads 快 9.7 倍。
- Pipeline：10 threads 相對自身快 9.2 倍，已經很接近；但它的 1-thread 版本只有 sequential 的 0.70 倍。
- 下一步：把 SIMD 放進 pipeline 的 tile 內部，同時拿到兩者的好處（future work）。

---

## 方法與範圍

### Q12. Baseline 為什麼會被「拖慢」？這樣比較公平嗎？
**一句話：** 原本的 sequential 有兩個和平行化無關的編譯問題，修正後所有 kernel 用同一份 cell 更新函式，比較才公平。

- (a) 寫入 `int` 矩陣時，編譯器無法排除它會改到 scoring 的 `int` 欄位，每個 cell 都重新載入分數 → 改用區域複本。
- (b) match/mismatch 被編成分支，隨機 DNA 上約 25% 預測失敗 → 改成算術式。
- 修正後 sequential 快約 1.6 倍，所以前一版報告的 speedup 高估了約 1.6 倍（tiled 4.70× → 2.91×）。強 baseline 讓 speedup 更可信。

### Q13. 為什麼不跟 CUDASW++ 或 parasail 比？為什麼不用 GPU？
**一句話：** 那些工具處理的是「大量序列對 + 蛋白質 + affine gap」，工作型態不同，GCUPS 不能直接比；GPU 版本列為 future work。

- 我們的範圍是單一長 DNA 序列對、linear gap、只算分數，重點是相依與同步的受控分析。
- 參考數字：我們的獨立序列 SIMD 版本達 37.9 GCUPS，單一序列 65536² 達 17.8 GCUPS。

### Q14. 為什麼 shape 的結果和 U_p 預測相反（狹長矩陣反而比較快）？
**一句話：** U_p 只描述工作分配，不描述 locality；我們推測 static 排程讓每個 thread 一直拿到同一批 tile rows，左邊的 tile 還在自己的 cache。

- 這個推測和數據一致，但還沒用 per-thread hardware counters 驗證，要誠實說是推測。
- 備用投影片第 16 頁有圖。

### Q15. 時間量測包含哪些東西？
**一句話：** 只包含 DP 計算和最大值歸約（含建立 parallel region），不含輸入生成、記憶體配置和驗證。

- 每個設定獨立 process、暖機 1 次、量 5 次取中位數，並報告 MAD。
- perf 量測用「跑 1 次 vs 跑 6 次」的差值除以 5，扣掉輸入生成和第一次觸碰記憶體的成本。
