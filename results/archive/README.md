# Archived earlier runs (not final data)

| Files | Date | OpenMP settings | Why archived |
|---|---|---|---|
| `*_cores_close_default_2026-11-17.*` | 2026-11-17 | `OMP_PLACES=cores`, `OMP_PROC_BIND=close`, default wait | Thread set lacked 19 and tile set stopped at 128. |
| `*_threads_spread_active_2026-11-30.*` | 2026-11-30 00:18 | `OMP_PLACES=threads`, `OMP_PROC_BIND=spread`, `OMP_WAIT_POLICY=ACTIVE` | Deviated from the proposal because of a misdiagnosis (see below). |
| `*_cores_close_with_anydesk_2026-11-30.*` | 2026-11-30 00:40 | Same as final (`cores/close`, default + ACTIVE/PASSIVE study) | AnyDesk was running. Used **only** as the "Busy CPU" half of the report's SMT table (read by `analyze_results.py`). |

Both runs show a collapse at 20 threads. The 2026-11-30 version attributed it to
SMT workers sharing a core place, but 16 and 19 threads under `cores/close`
also use SMT and shared places and run normally. The collapse appears only when
20 workers occupy all 20 logical CPUs while another process (an always-on
AnyDesk service at ~100% of one CPU) also needs a CPU, so one worker
time-shares and every diagonal barrier waits for it. `threads/spread/ACTIVE`
reduced but did not remove it.

The final run (`results/raw/full.csv`, 2026-12-01) returns to the proposal's
`cores/close/default` settings, adds 19 threads and tiles 256/512, measures
ACTIVE/PASSIVE separately in the `smt` study, and was taken with AnyDesk
stopped: 20 threads then behave normally, which confirms the diagnosis.

Do not append or merge these CSVs with `results/raw/full.csv`.
