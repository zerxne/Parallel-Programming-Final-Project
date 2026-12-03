# 程式碼與研究架構

## 1. 系統資料流

```text
fixed seed + (m,n) + similarity + scoring
                  │
             DNA generator
                  │
      ┌───────────┼────────────┐
      │           │            │
 sequential   cell wavefront   tiled wavefront
      │           │            │
      └───────────┼────────────┘
                  │
        correctness + timer
                  │
        raw repetition CSV
                  │
   median / MAD / speedup / efficiency / GCUPS
                  │
       report figures and tables
```

三個 kernel 位於 `src/smith_waterman.cpp`，共用 `include/smith_waterman.hpp` 的 `Scoring` 與 `Workspace`。這個安排讓三個版本的資料型別、矩陣 layout 與 scoring 完全一致，避免把不同演算法或 memory representation 的差異誤判成 OpenMP 效益。

## 2. 三個核心

### Sequential baseline

以 row-major 順序填滿 `(m+1) × (n+1)` DP matrix，輸出所有 cell 的最大值。它是 correctness oracle 與 speedup 分母。時間複雜度 `O(mn)`，空間複雜度 `O(mn)`。

### Cell-level wavefront

固定 `i+j=k` 的 cells 位於同一 anti-diagonal，互不相依，可由 `omp for schedule(static)` 平行處理。單一長存活 `omp parallel` 區域避免每條 diagonal 重新建立 thread team；每個 `omp for` 尾端的 implicit barrier 確保下一條 diagonal 的 dependency 已完成。最大分數用 OpenMP `reduction(max:...)` 合併，不在每個 cell 上 lock。

此版本有 `m+n-1` 個階段，矩陣開頭與結尾的 anti-diagonal 很短，因此會出現可用平行性不足；這正是 RQ1/RQ3 要量化的現象。

### Tiled wavefront

將矩陣切成 `B×B` tiles；tile `(p,q)` 依賴 `(p-1,q)`、`(p,q-1)`、`(p-1,q-1)`，所以相同 `p+q` 的 tiles 可平行。每個 tile 由單一 thread 以 row-major 順序運算；邊界 tile 用實際剩餘長寬，不填 padding。

Tile 階段數降為 `ceil(m/B)+ceil(n/B)-1`，但 `B` 太大會減少同一階段可用的 tiles，太小則增加排程與 barrier 次數。RQ2 以 `B={16,32,64,128,256,512}` 實測（proposal 原為 16–128，延伸到 512 才看得到 tile 過大的一側），而不是先假定最佳值。

## 3. 可重現性設計

- `sw_bench` 的 seed、長寬、similarity、scoring、threads、tile、warm-up、repetitions 都由 CLI 明確記錄。
- `--similarity P` 表示相同 index 上精確有機率 `P` 選擇相同 base；不相同時從另外三種 base 均勻抽樣。
- 原始 CSV 保留每次 repetition，分析腳本不只保留平均值。
- `capture_environment.sh` 記錄 CPU、RAM、kernel、compiler、build flags 與 affinity。
- `analyze_results.py` 以相同輸入（`m,n,seed,similarity,scoring`）的 sequential median 當 speedup 分母；sequential 不使用 OpenMP，因此跨 study 的樣本合併計算。
- `analyze_results.py` 也依 OpenMP `schedule(static)` 的實際切法計算 stage 數、單一階段最大工作數與 load-balance 上界 `U_p`（見 report 第 3.4 節）。

## 4. 指標

對 `p` threads：

```text
speedup    S_p = T_seq / T_p
efficiency E_p = S_p / p
GCUPS          = (m × n) / (10^9 × T_p)
```

時間只涵蓋完整 DP score 與最大值歸約。輸入生成、workspace allocation 和 correctness reference 均在計時外；這與 proposal 定義一致。

## 5. 為什麼不加入 CUDA / traceback / affine gap

Proposal 把 CUDA、SIMD、affine gap、traceback 列為 future work。Final project 的研究問題是 shared-memory CPU 上 wavefront dependency、同步、tiling 與形狀。額外功能會改變 recurrence、輸出或研究變因，因此本架構刻意維持 proposal 的必做範圍。
