# Final submission checklist

官方要求上傳 final report、presentation slides 與 source codes。提交前逐項確認：

## Correctness / reproducibility

- [ ] `make clean && make -j && make test` 通過。
- [ ] `results/environment.txt` 是正式量測機器，不是別台電腦。
- [ ] `results/raw/full.csv` 有 full profile，且每組至少五次 repetition。
- [ ] Full benchmark 期間沒有混用不同 compiler flags、CPU affinity 或背景負載狀態；檢查 `results/environment.txt` 量測前後的 load 與 top processes。
- [ ] `full.csv` 主實驗每列皆為 `OMP_PLACES=cores`、`OMP_PROC_BIND=close`、wait policy `default`（只有 `smt` study 為 ACTIVE/PASSIVE）；`results/archive/` 的舊資料不可混入。
- [ ] 所有 parallel score 已由 tests / spot check 與 sequential reference 一致。

## Final report（官方：ACM SIGCONF、9 pt、4–8 pages）

- [ ] `make report` 無 fatal error；`pdfinfo report/build/main.pdf` 為 4–8 頁。
- [ ] Abstract 不超過 100 words。
- [ ] 有 Introduction、Proposed solution、How parallelization is done。
- [ ] 有 Experimental methodology、quantitative results、Related work。
- [ ] 有三位組員實際 contributions（提交前由本人確認，不可只沿用暫定分工）。
- [ ] 有 Conclusion、Future work 與 References。
- [ ] 內文把 quick/pilot 與 full/final data 分開；不宣稱未實測的 speedup。

## Presentation（官方：10 分鐘 + 3 分鐘 Q&A）

- [ ] `make slides` 成功，圖表字體投影後可讀。
- [ ] 內容涵蓋 proposal 後變更、parallel design、challenge、platform、speedup/scalability/efficiency/load balance、related work、member contributions。
- [ ] 三人完整排練在 9:30–10:00 內完成，留出切換與意外時間。
- [ ] 準備回答：為何 cell-wavefront 1 thread 就比 sequential 慢、`U_p` 怎麼算、tile size trade-off、為何 20 threads 崩潰而 19 threads 正常、為何不用現成函式庫、為何沒有 CUDA/traceback/affine gap。
- [ ] 不可照稿念（課程規定念稿者全組口頭成績減半）。

## Packaging

- [ ] `make package` 完成。
- [ ] 開啟 `dist/Final_Report.pdf` 與 `dist/Presentation.pdf` 人工檢查。
- [ ] 解壓 `dist/Smith_Waterman_Source.zip` 到乾淨目錄，重新執行 `make && make test`。
- [ ] ZIP 不含大型 build artifacts，但包含 `results/processed`、環境紀錄、原始碼、scripts 與文件。
- [ ] 三份檔案在 2026-12-28 deadline 前上傳 e-Campus；簡報依實際 presentation 日期於前一日 23:59 前上傳。
