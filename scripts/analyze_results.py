#!/usr/bin/env python3
"""Aggregate repetitions, compute parallel metrics, and create report figures."""

import argparse
import csv
import math
import os
import pathlib
import statistics


ROOT = pathlib.Path(__file__).resolve().parents[1]
PROCESSED_DIR = ROOT / "results" / "processed"
FIGURE_DIR = ROOT / "results" / "figures"
GENERATED_DIR = ROOT / "report" / "generated"
SUMMARY_FIELDS = [
    "profile",
    "study",
    "omp_places",
    "omp_proc_bind",
    "omp_wait_policy",
    "binary",
    "algorithm",
    "length_x",
    "length_y",
    "threads",
    "tile_size",
    "seed",
    "similarity",
    "batch",
    "samples",
    "median_seconds",
    "mad_seconds",
    "min_seconds",
    "max_seconds",
    "score",
    "gcups",
    "speedup",
    "efficiency",
    "stages",
    "max_parallel_units",
    "balance_bound",
]
PHYSICAL_CORES = 10
TABLE_THREADS = (1, 4, 10, 19, 20)
PERF_CSV = ROOT / "results" / "raw" / "perf.csv"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=pathlib.Path)
    return parser.parse_args()


def tex_escape(text):
    replacements = {"_": r"\_", "%": r"\%", "&": r"\&", "#": r"\#"}
    return "".join(replacements.get(character, character) for character in str(text))


def load_rows(path):
    with path.open(newline="", encoding="utf-8") as input_file:
        rows = list(csv.DictReader(input_file))
    if not rows:
        raise SystemExit(f"no benchmark rows found in {path}")
    return rows


def input_key(row):
    return (
        row["length_x"],
        row["length_y"],
        row["seed"],
        row["similarity"],
        row["match"],
        row["mismatch"],
        row["gap"],
        row.get("batch") or "1",
    )


REFERENCE_ALGORITHMS = ("sequential", "sequential_linear", "batch_seq")


def validate_scores(rows):
    """Reject performance data unless every score matches the same-input baseline."""
    # Both sequential sweeps are references; where both ran they must agree.
    references = {}
    for row in rows:
        if row["algorithm"] in REFERENCE_ALGORITHMS:
            previous = references.setdefault(input_key(row), row["score"])
            if previous != row["score"]:
                raise SystemExit(f"inconsistent sequential scores for {input_key(row)}")
    for row in rows:
        key = input_key(row)
        if key not in references:
            raise SystemExit(f"missing sequential reference for {key}")
        if row["score"] != references[key]:
            raise SystemExit(
                f"score mismatch for {row['algorithm']} {row['length_x']}x{row['length_y']}: "
                f"{row['score']} != {references[key]}"
            )


# --------------------------------------------------------------------------
# Wavefront model: stage count, widest stage, and a static-schedule balance
# bound.  For p threads and OpenMP schedule(static), a stage with w units gives
# the first (w mod p) threads ceil(w/p) units and the rest floor(w/p).  The
# stage takes as long as its busiest thread, so
#     balance_bound = (m*n) / (p * sum_k busiest_thread_cells_k)
# is the best efficiency the schedule allows if synchronization and memory
# were free.  p * balance_bound is therefore an upper bound on speedup over a
# kernel with identical per-cell cost.
# --------------------------------------------------------------------------
def tile_extent(index, count, total, tile):
    return tile if index < count - 1 else total - tile * (count - 1)


def wavefront_model(algorithm, m, n, threads, tile_size, batch=1):
    algorithm = {"cell_linear": "cell_wavefront", "sequential_linear": "sequential"}.get(
        algorithm, algorithm
    )
    if algorithm.startswith("batch"):
        # Equal-cost independent pairs handed out dynamically.
        p = max(1, threads)
        return {"stages": 1, "max_parallel_units": batch,
                "balance_bound": batch / (p * math.ceil(batch / p))}
    if algorithm in ("tiled_tasks", "tiled_pipeline"):
        # No per-diagonal barrier: the static-schedule stage model does not apply.
        rows = math.ceil(m / tile_size)
        cols = math.ceil(n / tile_size)
        return {"stages": rows + cols - 1, "max_parallel_units": min(rows, cols),
                "balance_bound": math.nan}
    if algorithm == "sequential" or m == 0 or n == 0:
        return {"stages": m * n and 1, "max_parallel_units": 1, "balance_bound": 1.0}
    p = max(1, threads)
    busy_sum = 0
    if algorithm == "cell_wavefront":
        stages = m + n - 1
        widest = min(m, n)
        for diagonal in range(2, m + n + 1):
            width = min(m, diagonal - 1) - max(1, diagonal - n) + 1
            busy_sum += math.ceil(width / p)
    else:
        rows = math.ceil(m / tile_size)
        cols = math.ceil(n / tile_size)
        stages = rows + cols - 1
        widest = min(rows, cols)
        for diagonal in range(stages):
            first = max(0, diagonal - cols + 1)
            last = min(rows - 1, diagonal)
            costs = [
                tile_extent(r, rows, m, tile_size)
                * tile_extent(diagonal - r, cols, n, tile_size)
                for r in range(first, last + 1)
            ]
            count = len(costs)
            base, extra = divmod(count, p)
            start = 0
            busiest = 0
            for thread in range(p):
                take = base + (1 if thread < extra else 0)
                busiest = max(busiest, sum(costs[start:start + take]))
                start += take
            busy_sum += busiest
    return {
        "stages": stages,
        "max_parallel_units": widest,
        "balance_bound": (m * n) / (p * busy_sum),
    }


def aggregate(rows):
    keys = (
        "profile",
        "study",
        "omp_places",
        "omp_proc_bind",
        "omp_wait_policy",
        "binary",
        "algorithm",
        "length_x",
        "length_y",
        "threads",
        "tile_size",
        "seed",
        "similarity",
        "batch",
    )
    groups = {}
    for row in rows:
        row.setdefault("binary", "vec")
        row["batch"] = row.get("batch") or "1"
        groups.setdefault(tuple(row[field] for field in keys), []).append(row)

    # Sequential kernels use no OpenMP, so their samples for one input are
    # pooled across studies and runtime settings into one speedup denominator.
    # T_seq is the full-matrix sequential sweep; sizes too large for the full
    # matrix (study "large") use the linear-space sequential sweep, which runs
    # at the same speed where both exist.  Only the normal (vectorized) build
    # defines the baseline.
    baseline_samples = {"sequential": {}, "sequential_linear": {}, "batch_seq": {}}
    for row in rows:
        if row["algorithm"] == "batch_seq" and row["threads"] != "1":
            continue  # the batch baseline is the serial loop over all pairs
        if row["algorithm"] in baseline_samples and row["binary"] == "vec":
            baseline_samples[row["algorithm"]].setdefault(input_key(row), []).append(
                float(row["seconds"])
            )
    baselines = {
        key: statistics.median(values)
        for key, values in baseline_samples["sequential_linear"].items()
    }
    baselines.update(
        {key: statistics.median(values) for key, values in baseline_samples["batch_seq"].items()}
    )
    baselines.update(
        {key: statistics.median(values) for key, values in baseline_samples["sequential"].items()}
    )

    summary = []
    for key, members in groups.items():
        record = dict(zip(keys, key))
        samples = [float(member["seconds"]) for member in members]
        median_seconds = statistics.median(samples)
        baseline = baselines.get(input_key(members[0]), math.nan)
        speedup = baseline / median_seconds if median_seconds > 0 else math.nan
        threads = int(record["threads"])
        m, n = int(record["length_x"]), int(record["length_y"])
        record.update(
            {
                "samples": len(samples),
                "median_seconds": median_seconds,
                "mad_seconds": statistics.median(abs(value - median_seconds) for value in samples),
                "min_seconds": min(samples),
                "max_seconds": max(samples),
                "score": members[0]["score"],
                "gcups": m * n * int(record["batch"]) / (1.0e9 * median_seconds),
                "speedup": speedup,
                "efficiency": speedup / threads if threads > 0 else math.nan,
            }
        )
        record.update(
            wavefront_model(
                record["algorithm"], m, n, threads, int(record["tile_size"]) or 1,
                int(record["batch"]),
            )
        )
        summary.append(record)
    summary.sort(
        key=lambda row: (
            row["study"],
            row["omp_wait_policy"],
            int(row["length_x"]),
            int(row["length_y"]),
            row["algorithm"],
            int(row["threads"]),
            int(row["tile_size"]),
        )
    )
    return summary


def write_summary(summary):
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    path = PROCESSED_DIR / "summary.csv"
    with path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for row in summary:
            writer.writerow({field: row[field] for field in SUMMARY_FIELDS})
    return path


def algorithm_label(name):
    return {
        "sequential": "Sequential",
        "sequential_linear": "Sequential (linear space)",
        "cell_wavefront": "Cell wavefront",
        "tiled_wavefront": "Tiled wavefront",
        "cell_linear": "Cell wavefront (linear space)",
        "tiled_tasks": "Tiled, task depend",
        "tiled_pipeline": "Tiled, pipeline",
        "batch_seq": "Batch, scalar",
        "batch_simd": "Batch, SIMD",
    }[name]


def short_label(name):
    return {
        "sequential": "Seq.",
        "sequential_linear": "Seq.-lin",
        "cell_wavefront": "Cell",
        "tiled_wavefront": "Tiled",
        "cell_linear": "Cell-lin",
        "tiled_tasks": "Tasks",
        "tiled_pipeline": "Pipeline",
        "batch_seq": "Batch",
        "batch_simd": "Batch-SIMD",
    }[name]


def algorithm_order(name):
    return {
        "sequential": 0,
        "sequential_linear": 1,
        "cell_wavefront": 2,
        "tiled_wavefront": 3,
        "tiled_tasks": 4,
        "tiled_pipeline": 5,
        "cell_linear": 6,
        "batch_seq": 7,
        "batch_simd": 8,
    }[name]


def fmt_speedup(value):
    if math.isnan(value):
        return "--"
    return f"{value:.3f}" if value < 0.1 else f"{value:.2f}"


def fmt_percent(value):
    return "--" if math.isnan(value) else f"{100.0 * value:.0f}\\%"


def fmt_ms(seconds):
    milliseconds = seconds * 1000.0
    if milliseconds >= 1000:
        return f"{milliseconds:,.0f}"
    if milliseconds >= 100:
        return f"{milliseconds:.0f}"
    if milliseconds >= 10:
        return f"{milliseconds:.1f}"
    return f"{milliseconds:.2f}"


def main_rows(summary, study):
    return [
        row
        for row in summary
        if row["study"] == study
        and row["omp_wait_policy"] == "default"
        and row.get("binary", "vec") == "vec"
    ]


def find(rows, **conditions):
    for row in rows:
        if all(str(row[field]) == str(value) for field, value in conditions.items()):
            return row
    return None


def write_table(name, header, column_spec, body):
    lines = [rf"\begin{{tabular}}{{{column_spec}}}", r"\toprule", header + r" \\", r"\midrule"]
    lines.extend(line + r" \\" for line in body)
    lines.extend([r"\bottomrule", r"\end{tabular}"])
    (GENERATED_DIR / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_scaling_table(summary):
    scaling = main_rows(summary, "scaling")
    largest = max(int(row["length_x"]) for row in scaling)
    selected = [
        row
        for row in scaling
        if int(row["length_x"]) == largest
        and row["algorithm"] not in ("tiled_tasks", "tiled_pipeline")
    ]
    selected.sort(key=lambda row: (algorithm_order(row["algorithm"]), int(row["threads"])))
    body = []
    for row in selected:
        if int(row["threads"]) not in TABLE_THREADS:
            continue
        body.append(
            f"{short_label(row['algorithm'])} & {row['threads']} & "
            f"{fmt_ms(row['median_seconds'])} & {fmt_ms(row['mad_seconds'])} & "
            f"{fmt_speedup(row['speedup'])} & {100.0 * row['efficiency']:.0f}\\% & "
            f"{fmt_percent(row['balance_bound'])}"
        )
    write_table(
        "scaling_table.tex",
        r"Kernel & $p$ & Median (ms) & MAD (ms) & $S_p$ & $E_p$ & $U_p$",
        "lrrrrrr",
        body,
    )
    return largest, selected


def write_size_table(summary):
    scaling = main_rows(summary, "scaling")
    sizes = sorted({int(row["length_x"]) for row in scaling})
    body = []
    for size in sizes:
        sequential = find(scaling, algorithm="sequential", length_x=size)
        cells = [
            find(scaling, algorithm=algorithm, length_x=size, threads=threads)
            for algorithm, threads in [
                ("cell_wavefront", PHYSICAL_CORES),
                ("tiled_wavefront", 1),
                ("tiled_wavefront", PHYSICAL_CORES),
                ("cell_linear", 1),
                ("cell_linear", PHYSICAL_CORES),
            ]
        ]
        values = [fmt_speedup(row["speedup"]) if row else "--" for row in cells]
        body.append(
            f"{size} & {sequential['gcups']:.2f} & " + " & ".join(values)
        )
    write_table(
        "size_table.tex",
        r"$m{=}n$ & Seq. GCUPS & Cell 10 & Tiled 1 & Tiled 10 & Lin 1 & Lin 10",
        "rrrrrrr",
        body,
    )


def write_tile_table(summary):
    tile_rows = [row for row in main_rows(summary, "tile") if row["algorithm"] == "tiled_wavefront"]
    threads = PHYSICAL_CORES if any(int(r["threads"]) == PHYSICAL_CORES for r in tile_rows) else max(
        int(r["threads"]) for r in tile_rows
    )
    selected = sorted(
        (row for row in tile_rows if int(row["threads"]) == threads),
        key=lambda row: int(row["tile_size"]),
    )
    one_thread = {int(r["tile_size"]): r for r in tile_rows if int(r["threads"]) == 1}
    body = []
    for row in selected:
        single = one_thread.get(int(row["tile_size"]))
        body.append(
            f"{row['tile_size']} & {row['stages']} & {row['max_parallel_units']} & "
            f"{100.0 * row['balance_bound']:.0f}\\% & "
            f"{fmt_speedup(single['speedup']) if single else '--'} & "
            f"{fmt_ms(row['median_seconds'])} & {fmt_ms(row['mad_seconds'])} & "
            f"{fmt_speedup(row['speedup'])}"
        )
    write_table(
        "tile_table.tex",
        r"$B$ & Stages & Max tiles & $U_{10}$ & $S_1$ & Median (ms) & MAD & $S_{10}$",
        "rrrrrrrr",
        body,
    )
    return threads, selected


def write_shape_table(summary):
    shape_rows = [row for row in main_rows(summary, "shape") if row["algorithm"] != "sequential"]
    shape_rows.sort(key=lambda row: (-int(row["length_x"]), algorithm_order(row["algorithm"])))
    body = []
    for row in shape_rows:
        body.append(
            f"{row['length_x']}$\\times${row['length_y']} & {short_label(row['algorithm'])} & "
            f"{row['stages']} & {row['max_parallel_units']} & "
            f"{100.0 * row['balance_bound']:.0f}\\% & "
            f"{fmt_ms(row['median_seconds'])} & {fmt_speedup(row['speedup'])}"
        )
    write_table(
        "shape_table.tex",
        r"Shape & Kernel & Stages & Max width & $U_{10}$ & Median (ms) & $S_{10}$",
        "llrrrrr",
        body,
    )
    return shape_rows


def smt_lookup(summary, algorithm, size, threads, policy):
    if policy == "default":
        rows = main_rows(summary, "scaling")
        tile = 32 if algorithm == "tiled_wavefront" else 0
    else:
        rows = [r for r in summary if r["study"] == "smt" and r["omp_wait_policy"] == policy]
        tile = 32 if algorithm == "tiled_wavefront" else 0
    return find(rows, algorithm=algorithm, length_x=size, threads=threads, tile_size=tile)


# Run made with the same settings while an always-on remote-desktop service
# kept one logical CPU busy.  It is shown next to the clean run as evidence
# for the 20-thread interference; it never enters the main aggregates.
INTERFERENCE_SUMMARY = ROOT / "results" / "archive" / "summary_cores_close_with_anydesk_2026-11-30.csv"


def load_archived_summary(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as input_file:
        rows = list(csv.DictReader(input_file))
    for row in rows:
        row["median_seconds"] = float(row["median_seconds"])
    return rows


def write_smt_table(summary):
    cases = [("cell_wavefront", 4096), ("tiled_wavefront", 8192)]
    sources = [("Idle", summary), ("Busy CPU", load_archived_summary(INTERFERENCE_SUMMARY))]
    body = []
    macros = []
    for source_name, rows in sources:
        if not rows:
            continue
        for policy in ("default", "ACTIVE", "PASSIVE"):
            cells = []
            for algorithm, size in cases:
                for threads in (16, 19, 20):
                    row = smt_lookup(rows, algorithm, size, threads, policy)
                    cells.append(fmt_ms(row["median_seconds"]) if row else "--")
                    if row and policy == "default" and threads in (19, 20):
                        name = (
                            f"{'Busy' if source_name != 'Idle' else 'Idle'}"
                            f"{short_label(algorithm)}{'Nineteen' if threads == 19 else 'Twenty'}Ms"
                        )
                        macros.append(macro(name, fmt_ms(row["median_seconds"])))
            body.append(f"{source_name} & {policy} & " + " & ".join(cells))
        body.append(r"\addlinespace")
    if body and body[-1] == r"\addlinespace":
        body.pop()
    write_table(
        "smt_table.tex",
        r"Machine & Wait & \multicolumn{3}{c}{Cell $4096^2$ (ms)} & "
        r"\multicolumn{3}{c}{Tiled $8192^2$ (ms)} \\ "
        r"& & 16 & 19 & 20 & 16 & 19 & 20",
        "llrrrrrr",
        [line for line in body],
    )
    # \addlinespace must not be followed by "\\"; fix the generated lines.
    path = GENERATED_DIR / "smt_table.tex"
    path.write_text(path.read_text().replace(r"\addlinespace \\", r"\addlinespace"), encoding="utf-8")
    return macros



def write_large_table(summary):
    rows = main_rows(summary, "large") + [
        r for r in main_rows(summary, "scaling") if r["algorithm"] in ("cell_linear", "sequential_linear")
    ]
    sizes = sorted({int(r["length_x"]) for r in rows if int(r["length_x"]) >= 2048})
    body = []
    for size in sizes:
        sequential = find(rows, algorithm="sequential_linear", length_x=size)
        linear = [r for r in rows if r["algorithm"] == "cell_linear" and int(r["length_x"]) == size]
        if not sequential or not linear:
            continue
        one = find(linear, threads=1)
        best = min(linear, key=lambda r: r["median_seconds"])
        body.append(
            f"{size} & {sequential['gcups']:.2f} & {one['gcups']:.2f} & {best['threads']} & "
            f"{best['gcups']:.2f} & {one['median_seconds'] / best['median_seconds']:.2f} & "
            f"{fmt_speedup(best['speedup'])}"
        )
    write_table(
        "large_table.tex",
        r"$m{=}n$ & Seq. GCUPS & Lin $p{=}1$ & Best $p$ & GCUPS & $T_1/T_p$ & $S_p$",
        "rrrrrrr",
        body,
    )


def write_novec_table(summary):
    novec = [r for r in summary if r["study"] == "novec" and r["omp_wait_policy"] == "default"]
    vec = main_rows(summary, "scaling") + main_rows(summary, "large")
    body = []
    for row in sorted(novec, key=lambda r: (int(r["length_x"]), algorithm_order(r["algorithm"]), int(r["threads"]))):
        twin = find(vec, algorithm=row["algorithm"], length_x=row["length_x"], threads=row["threads"])
        body.append(
            f"{row['length_x']}$^2$ & {short_label(row['algorithm'])} & {row['threads']} & "
            f"{fmt_ms(twin['median_seconds']) if twin else '--'} & {fmt_ms(row['median_seconds'])} & "
            f"{(row['median_seconds'] / twin['median_seconds']) if twin else float('nan'):.1f}$\\times$"
        )
    write_table(
        "novec_table.tex",
        r"Size & Kernel & $p$ & SIMD (ms) & No SIMD (ms) & Ratio",
        "llrrrr",
        body,
    )


def load_perf():
    if not PERF_CSV.exists():
        return []
    with PERF_CSV.open(newline="", encoding="utf-8") as input_file:
        rows = list(csv.DictReader(input_file))
    for row in rows:
        for key, value in row.items():
            if key not in ("algorithm",):
                row[key] = float(value)
    return rows


def fmt_rate(value):
    value = max(value, 0.0)  # differences of two runs can be slightly negative noise
    if value < 0.001:
        return r"$<$0.001"
    if value < 0.1:
        return f"{value:.3f}"
    return f"{value:.2f}"


def write_perf_table():
    rows = load_perf()
    body = []
    for row in rows:
        body.append(
            f"{short_label(row['algorithm'])} & {int(row['threads'])} & "
            f"{row['cycles']:.1f} & {row['instructions']:.1f} & "
            f"{fmt_rate(row['mem_load_retired.l1_miss'])} & "
            f"{fmt_rate(row['mem_load_retired.l2_miss'])} & "
            f"{fmt_rate(row['mem_load_retired.l3_miss'])}"
        )
    write_table(
        "perf_table.tex",
        r"Kernel & $p$ & Cycles & Instr. & L1 miss & L2 miss & L3 miss",
        "lrrrrrr",
        body,
    )
    return rows


def write_linear_macros(summary, largest):
    lines = []
    perf = {(r["algorithm"], int(r["threads"])): r for r in load_perf()}
    for (algorithm, threads), name in [
        (("sequential", 1), "PerfSeq"),
        (("cell_wavefront", 1), "PerfCell"),
        (("cell_linear", 1), "PerfLin"),
        (("tiled_wavefront", 1), "PerfTiled"),
    ]:
        row = perf.get((algorithm, threads))
        if row:
            lines += [
                macro(f"{name}Cycles", f"{row['cycles']:.1f}"),
                macro(f"{name}LOne", fmt_rate(row["mem_load_retired.l1_miss"])),
                macro(f"{name}LTwo", fmt_rate(row["mem_load_retired.l2_miss"])),
                macro(f"{name}LThree", fmt_rate(row["mem_load_retired.l3_miss"])),
            ]
    rows = main_rows(summary, "large") + main_rows(summary, "scaling")
    for size in (largest, 65536):
        linear = [r for r in rows if r["algorithm"] == "cell_linear" and int(r["length_x"]) == size]
        sequential = find(rows, algorithm="sequential_linear", length_x=size)
        if not linear:
            continue
        one = find(linear, threads=1)
        best = min(linear, key=lambda r: r["median_seconds"])
        tag = "Big" if size == 65536 else "Sq"
        lines += [
            macro(f"Lin{tag}OneGCUPS", f"{one['gcups']:.2f}"),
            macro(f"Lin{tag}BestGCUPS", f"{best['gcups']:.1f}"),
            macro(f"Lin{tag}BestThreads", best["threads"]),
            macro(f"Lin{tag}BestSpeedup", fmt_speedup(best["speedup"])),
            macro(f"Lin{tag}OneSpeedup", fmt_speedup(one["speedup"])),
            macro(f"Lin{tag}ThreadGain", f"{one['median_seconds'] / best['median_seconds']:.1f}"),
        ]
        if sequential:
            lines.append(macro(f"Lin{tag}SeqGCUPS", f"{sequential['gcups']:.2f}"))
    novec = [r for r in summary if r["study"] == "novec"]
    vec = main_rows(summary, "scaling") + main_rows(summary, "large")
    for size, tag in [(largest, "Sq"), (65536, "Big")]:
        for threads, word in [(1, "One"), (PHYSICAL_CORES, "Ten")]:
            row = find(novec, algorithm="cell_linear", length_x=size, threads=threads)
            twin = find(vec, algorithm="cell_linear", length_x=size, threads=threads)
            if row and twin:
                lines.append(
                    macro(f"Novec{tag}{word}Ratio", f"{row['median_seconds'] / twin['median_seconds']:.1f}")
                )
                lines.append(macro(f"Novec{tag}{word}GCUPS", f"{row['gcups']:.2f}"))
        one = find(novec, algorithm="cell_linear", length_x=size, threads=1)
        ten = find(novec, algorithm="cell_linear", length_x=size, threads=PHYSICAL_CORES)
        if one and ten:
            lines.append(
                macro(f"Novec{tag}ThreadGain", f"{one['median_seconds'] / ten['median_seconds']:.1f}")
            )
    return lines


TILED_VARIANTS = ("tiled_wavefront", "tiled_tasks", "tiled_pipeline")


def write_sync_table(summary):
    scaling = main_rows(summary, "scaling")
    tile = main_rows(summary, "tile")
    largest = max(int(r["length_x"]) for r in scaling)
    groups = [(scaling, largest, 32), (tile, 4096, 32), (tile, 4096, 128)]
    body = []
    for rows, size, tile_size in groups:
        for algorithm in TILED_VARIANTS:
            values = []
            for threads in (1, 4, PHYSICAL_CORES, 19, 20):
                row = find(rows, algorithm=algorithm, length_x=size, threads=threads,
                           tile_size=tile_size)
                values.append(fmt_speedup(row["speedup"]) if row else "--")
            body.append(f"{size}$^2$, $B{{=}}${tile_size} & {short_label(algorithm)} & "
                        + " & ".join(values))
        body.append(r"\addlinespace")
    body.pop()
    write_table(
        "sync_table.tex",
        r"Problem & Sync & $S_1$ & $S_4$ & $S_{10}$ & $S_{19}$ & $S_{20}$",
        "llrrrrr",
        body,
    )
    path = GENERATED_DIR / "sync_table.tex"
    path.write_text(path.read_text().replace(r"\addlinespace \\", r"\addlinespace"), encoding="utf-8")


def write_batch_table(summary):
    rows = main_rows(summary, "batch")
    if not rows:
        return []
    body = []
    one = {r["algorithm"]: r for r in rows if int(r["threads"]) == 1}
    for threads in sorted({int(r["threads"]) for r in rows}):
        scalar = find(rows, algorithm="batch_seq", threads=threads)
        simd = find(rows, algorithm="batch_simd", threads=threads)
        body.append(
            f"{threads} & {fmt_ms(scalar['median_seconds'])} & "
            f"{one['batch_seq']['median_seconds'] / scalar['median_seconds']:.1f} & "
            f"{fmt_percent(scalar['balance_bound'])} & {simd['gcups']:.1f} & "
            f"{one['batch_simd']['median_seconds'] / simd['median_seconds']:.1f}"
        )
    write_table(
        "batch_table.tex",
        r"$p$ & Scalar (ms) & $T_1/T_p$ & $U_p$ & SIMD GCUPS & $T_1/T_p$",
        "rrrrrr",
        body,
    )
    pairs = int(rows[0]["batch"])
    length = int(rows[0]["length_x"])
    lines = [macro("BatchPairs", pairs), macro("BatchLength", length)]
    for algorithm, tag in [("batch_seq", "Scalar"), ("batch_simd", "Simd")]:
        ten = find(rows, algorithm=algorithm, threads=PHYSICAL_CORES)
        best = min((r for r in rows if r["algorithm"] == algorithm), key=lambda r: r["median_seconds"])
        lines += [
            macro(f"Batch{tag}OneGCUPS", f"{one[algorithm]['gcups']:.2f}"),
            macro(f"Batch{tag}TenGain", f"{one[algorithm]['median_seconds'] / ten['median_seconds']:.1f}"),
            macro(f"Batch{tag}BestGain", f"{one[algorithm]['median_seconds'] / best['median_seconds']:.1f}"),
            macro(f"Batch{tag}BestThreads", best["threads"]),
            macro(f"Batch{tag}BestGCUPS", f"{best['gcups']:.1f}"),
        ]
    return lines


def write_sync_macros(summary):
    scaling = main_rows(summary, "scaling")
    tile = main_rows(summary, "tile")
    largest = max(int(r["length_x"]) for r in scaling)
    lines = []
    for algorithm, tag in [("tiled_wavefront", "Barrier"), ("tiled_tasks", "Tasks"),
                           ("tiled_pipeline", "Pipe")]:
        rows = [r for r in scaling if r["algorithm"] == algorithm and int(r["length_x"]) == largest]
        one = find(rows, threads=1)
        ten = find(rows, threads=PHYSICAL_CORES)
        best = max(rows, key=lambda r: r["speedup"])
        lines += [
            macro(f"{tag}OneSpeedup", fmt_speedup(one["speedup"])),
            macro(f"{tag}TenSpeedup", fmt_speedup(ten["speedup"])),
            macro(f"{tag}TenMs", fmt_ms(ten["median_seconds"])),
            macro(f"{tag}BestSpeedup", fmt_speedup(best["speedup"])),
            macro(f"{tag}BestThreads", best["threads"]),
            macro(f"{tag}BestGCUPS", f"{best['gcups']:.2f}"),
            macro(f"{tag}SelfGain", f"{one['median_seconds'] / ten['median_seconds']:.1f}"),
        ]
        t128 = find(tile, algorithm=algorithm, length_x=4096, threads=PHYSICAL_CORES, tile_size=128)
        t32 = find(tile, algorithm=algorithm, length_x=4096, threads=PHYSICAL_CORES, tile_size=32)
        t16 = find(tile, algorithm=algorithm, length_x=4096, threads=PHYSICAL_CORES, tile_size=16)
        for row, size_tag in [(t16, "Sixteen"), (t32, "ThirtyTwo"), (t128, "OneTwoEight")]:
            if row:
                lines.append(macro(f"{tag}Tile{size_tag}Speedup", fmt_speedup(row["speedup"])))
    perf = {(r["algorithm"], int(r["threads"])): r for r in load_perf()}
    row = perf.get(("tiled_pipeline", 1))
    if row:
        lines += [
            macro("PerfPipeCycles", f"{row['cycles']:.1f}"),
            macro("PerfPipeLOne", fmt_rate(row["mem_load_retired.l1_miss"])),
            macro("PerfPipeLTwo", fmt_rate(row["mem_load_retired.l2_miss"])),
        ]
    return lines


def to_words(number):
    """LaTeX macro names cannot contain digits: 1024 -> OneZeroTwoFour."""
    names = "Zero One Two Three Four Five Six Seven Eight Nine".split()
    return "".join(names[int(digit)] for digit in str(number))


def macro(name, value):
    return f"\\newcommand{{\\{name}}}{{{value}}}"


def write_metrics(rows, summary, largest, scaling_selected, tile_threads, tile_selected, extra=()):
    lines = list(extra) + [
        macro("BenchmarkProfile", tex_escape(summary[0]["profile"])),
        macro("OmpPlaces", tex_escape(summary[0]["omp_places"])),
        macro("OmpProcBind", tex_escape(summary[0]["omp_proc_bind"])),
        macro("RawRows", len(rows)),
        macro("ConfigCount", len(summary)),
        macro("LargestProblem", f"{largest}$\\times${largest}"),
        macro("TileThreads", tile_threads),
    ]
    parallel_rows = [
        row for row in scaling_selected if row["algorithm"] in ("cell_wavefront", "tiled_wavefront")
    ]
    best = max(parallel_rows, key=lambda row: row["speedup"])
    lines += [
        macro("BestMethod", algorithm_label(best["algorithm"])),
        macro("BestThreads", best["threads"]),
        macro("BestSpeedup", fmt_speedup(best["speedup"])),
        macro("BestGCUPS", f"{best['gcups']:.2f}"),
    ]
    best_cell = max(
        (row for row in parallel_rows if row["algorithm"] == "cell_wavefront"),
        key=lambda row: row["speedup"],
    )
    lines += [
        macro("BestCellSpeedup", fmt_speedup(best_cell["speedup"])),
        macro("BestCellThreads", best_cell["threads"]),
    ]
    sequential = find(scaling_selected, algorithm="sequential")
    linear_sequential = find(scaling_selected, algorithm="sequential_linear")
    if linear_sequential:
        lines.append(macro("SeqLinLargestMs", fmt_ms(linear_sequential["median_seconds"])))
    lines += write_linear_macros(summary, largest)
    lines.append(macro("SeqLargestMs", fmt_ms(sequential["median_seconds"])))
    lines.append(macro("SeqLargestGCUPS", f"{sequential['gcups']:.2f}"))
    scaling = main_rows(summary, "scaling")
    for size in sorted({int(row["length_x"]) for row in scaling}):
        row = find(scaling, algorithm="cell_wavefront", length_x=size, threads=1)
        if row:
            lines.append(macro(f"CellOneGCUPS{to_words(size)}", f"{row['gcups']:.3f}"))
    words = {1: "One", 10: "Ten", 16: "Sixteen", 19: "Nineteen", 20: "Twenty"}
    for prefix, algorithm in [
        ("Cell", "cell_wavefront"),
        ("Tiled", "tiled_wavefront"),
        ("Lin", "cell_linear"),
    ]:
        for threads, word in words.items():
            row = find(scaling_selected, algorithm=algorithm, threads=threads)
            lines += [
                macro(f"{prefix}{word}Ms", fmt_ms(row["median_seconds"]) if row else "N/A"),
                macro(f"{prefix}{word}Speedup", fmt_speedup(row["speedup"]) if row else "N/A"),
                macro(
                    f"{prefix}{word}Bound",
                    f"{100.0 * row['balance_bound']:.0f}\\%" if row else "N/A",
                ),
            ]
    best_tile = max(tile_selected, key=lambda row: row["speedup"])
    lines += [
        macro("BestTile", best_tile["tile_size"]),
        macro("BestTileSpeedup", fmt_speedup(best_tile["speedup"])),
    ]
    for size_name, tile in [("Small", 16), ("Big", 512)]:
        row = find(tile_selected, tile_size=tile)
        lines.append(macro(f"Tile{size_name}Speedup", fmt_speedup(row["speedup"]) if row else "N/A"))
    (GENERATED_DIR / "metrics.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_figures(summary, tile_threads):
    os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "build" / "matplotlib"))
    # Fixed timestamp: regenerated PDFs are byte-identical, so git stays clean.
    os.environ.setdefault("SOURCE_DATE_EPOCH", "0")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    scaling = main_rows(summary, "scaling")
    largest = max(int(row["length_x"]) for row in scaling)
    styles = {
        "cell_wavefront": ("o", "C0"),
        "tiled_wavefront": ("s", "C1"),
        "cell_linear": ("^", "C2"),
    }

    figure, (left, right) = plt.subplots(1, 2, figsize=(6.6, 2.7))
    for algorithm, (marker, color) in styles.items():
        rows = sorted(
            (r for r in scaling if int(r["length_x"]) == largest and r["algorithm"] == algorithm),
            key=lambda row: int(row["threads"]),
        )
        left.plot(
            [int(r["threads"]) for r in rows],
            [r["speedup"] for r in rows],
            marker=marker,
            color=color,
            label=algorithm_label(algorithm),
        )
        left.plot(
            [int(r["threads"]) for r in rows],
            [r["balance_bound"] * int(r["threads"]) for r in rows],
            linestyle=":",
            color=color,
            linewidth=1,
        )
    left.axvline(PHYSICAL_CORES, color="0.7", linewidth=0.8)
    left.set_yscale("log")
    left.set_xlabel("OpenMP threads")
    left.set_ylabel("Speedup over sequential")
    left.set_title(f"(a) {largest}$^2$; dotted: $p\\cdot U_p$ bound", fontsize=9)
    left.grid(True, alpha=0.25)
    left.legend(fontsize=7)

    sizes = sorted({int(row["length_x"]) for row in scaling})
    for algorithm, (marker, color) in styles.items():
        for threads, linestyle in [(PHYSICAL_CORES, "-"), (1, "--")]:
            values = []
            for size in sizes:
                row = find(scaling, algorithm=algorithm, length_x=size, threads=threads)
                values.append(row["speedup"] if row else math.nan)
            right.plot(
                sizes,
                values,
                marker=marker,
                color=color,
                linestyle=linestyle,
                label=f"{short_label(algorithm)}, p={threads}",
            )
    right.axhline(1.0, color="0.6", linewidth=0.8)
    right.set_xscale("log", base=2)
    right.set_xticks(sizes)
    right.set_xticklabels([str(size) for size in sizes], fontsize=7)
    right.set_xlabel("Sequence length m = n")
    right.set_title("(b) Speedup vs. problem size", fontsize=9)
    right.grid(True, alpha=0.25)
    right.legend(fontsize=6.5)
    figure.tight_layout()
    figure.savefig(FIGURE_DIR / "speedup_scaling.pdf")
    plt.close(figure)

    tile_rows = [r for r in main_rows(summary, "tile") if r["algorithm"] == "tiled_wavefront"]
    figure, axis = plt.subplots(figsize=(5.0, 2.8))
    for threads, color in [(1, "0.5"), (4, "C2"), (PHYSICAL_CORES, "C1"), (19, "C3")]:
        rows = sorted(
            (r for r in tile_rows if int(r["threads"]) == threads),
            key=lambda row: int(row["tile_size"]),
        )
        if rows:
            axis.plot(
                [int(r["tile_size"]) for r in rows],
                [r["speedup"] for r in rows],
                marker="o",
                color=color,
                label=f"p={threads}",
            )
    axis.set_xscale("log", base=2)
    ticks = sorted({int(r["tile_size"]) for r in tile_rows})
    axis.set_xticks(ticks)
    axis.set_xticklabels([str(t) for t in ticks])
    axis.set_xlabel("Tile size B")
    axis.set_ylabel("Speedup over sequential")
    axis.set_title("Tile sensitivity (4096$^2$)", fontsize=9)
    axis.grid(True, alpha=0.25)
    axis.legend(fontsize=7)
    figure.tight_layout()
    figure.savefig(FIGURE_DIR / "tile_sensitivity.pdf")
    plt.close(figure)

    shape_rows = [r for r in main_rows(summary, "shape") if r["algorithm"] != "sequential"]
    if shape_rows:
        shapes = []
        for row in sorted(shape_rows, key=lambda r: -int(r["length_x"])):
            label = f"{row['length_x']}x{row['length_y']}"
            if label not in shapes:
                shapes.append(label)
        width = 0.27
        figure, axis = plt.subplots(figsize=(5.0, 2.8))
        for offset, algorithm in [
            (-width, "cell_wavefront"),
            (0.0, "tiled_wavefront"),
            (width, "cell_linear"),
        ]:
            values, bounds = [], []
            for shape in shapes:
                row = next(
                    r
                    for r in shape_rows
                    if f"{r['length_x']}x{r['length_y']}" == shape and r["algorithm"] == algorithm
                )
                values.append(row["speedup"])
                bounds.append(row["balance_bound"] * int(row["threads"]))
            positions = [index + offset for index in range(len(shapes))]
            axis.bar(positions, values, width, label=algorithm_label(algorithm),
                     color=styles[algorithm][1])
            axis.scatter(positions, bounds, marker="_", s=200, color="k")
        axis.set_xticks(range(len(shapes)))
        axis.set_xticklabels(shapes)
        axis.set_ylabel("Speedup (p=10)")
        axis.set_title("Equal-cell shapes; black tick: $p\\cdot U_p$ bound", fontsize=9)
        axis.grid(True, axis="y", alpha=0.25)
        axis.legend(fontsize=7)
        figure.tight_layout()
        figure.savefig(FIGURE_DIR / "shape_sensitivity.pdf")
        plt.close(figure)

    # Point-to-point synchronization against the barrier version.
    tile_rows_all = main_rows(summary, "tile")
    tile_sizes = sorted({int(r["tile_size"]) for r in tile_rows_all})
    tile_index = {size: index for index, size in enumerate(tile_sizes)}
    figure, (left, right) = plt.subplots(1, 2, figsize=(6.6, 2.7))
    sync_styles = {
        "tiled_wavefront": ("s", "C1"),
        "tiled_tasks": ("D", "C4"),
        "tiled_pipeline": ("v", "C3"),
    }
    for algorithm, (marker, color) in sync_styles.items():
        rows = sorted(
            (r for r in scaling if int(r["length_x"]) == largest and r["algorithm"] == algorithm),
            key=lambda r: int(r["threads"]),
        )
        left.plot([int(r["threads"]) for r in rows], [r["speedup"] for r in rows],
                  marker=marker, color=color, label=short_label(algorithm))
        rows = sorted(
            (r for r in tile_rows_all if r["algorithm"] == algorithm
             and int(r["threads"]) == PHYSICAL_CORES),
            key=lambda r: int(r["tile_size"]),
        )
        # Categorical x positions: one slot per tile size, equally spaced.
        right.plot([tile_index[int(r["tile_size"])] for r in rows], [r["speedup"] for r in rows],
                   marker=marker, color=color, label=short_label(algorithm))
    left.axvline(PHYSICAL_CORES, color="0.7", linewidth=0.8)
    left.set_xlabel("OpenMP threads")
    left.set_ylabel("Speedup over sequential")
    left.set_title(f"(a) {largest}$^2$, B=32", fontsize=9)
    left.grid(True, alpha=0.25)
    left.legend(fontsize=7)
    from matplotlib.ticker import FixedFormatter, FixedLocator, NullLocator

    right.set_xlim(-0.4, len(tile_sizes) - 0.6)
    right.set_ylim(bottom=0)
    right.xaxis.set_major_locator(FixedLocator(list(range(len(tile_sizes)))))
    right.xaxis.set_major_formatter(FixedFormatter([str(t) for t in tile_sizes]))
    right.xaxis.set_minor_locator(NullLocator())
    right.set_xlabel("Tile size B")
    right.set_title("(b) 4096$^2$, 10 threads", fontsize=9)
    right.grid(True, alpha=0.25)
    figure.tight_layout()
    figure.savefig(FIGURE_DIR / "sync_scaling.pdf")
    plt.close(figure)

    # Linear-space cell wavefront: throughput against threads for each size.
    linear_rows = [
        r for r in main_rows(summary, "scaling") + main_rows(summary, "large")
        if r["algorithm"] == "cell_linear" and int(r["length_x"]) >= 2048
    ]
    if linear_rows:
        figure, axis = plt.subplots(figsize=(5.0, 2.8))
        sizes = sorted({int(r["length_x"]) for r in linear_rows})
        colors = plt.cm.viridis([index / max(1, len(sizes) - 1) for index in range(len(sizes))])
        for size, color in zip(sizes, colors):
            rows = sorted(
                (r for r in linear_rows if int(r["length_x"]) == size),
                key=lambda r: int(r["threads"]),
            )
            axis.plot(
                [int(r["threads"]) for r in rows],
                [r["gcups"] for r in rows],
                marker="o",
                markersize=3,
                color=color,
                label=f"{size}$^2$",
            )
        axis.axvline(PHYSICAL_CORES, color="0.7", linewidth=0.8)
        axis.set_xlabel("OpenMP threads")
        axis.set_ylabel("GCUPS")
        axis.set_title("Linear-space cell wavefront (SIMD over a diagonal)", fontsize=9)
        axis.grid(True, alpha=0.25)
        axis.legend(fontsize=7, ncol=2)
        figure.tight_layout()
        figure.savefig(FIGURE_DIR / "linear_scaling.pdf")
        plt.close(figure)


def main():
    args = parse_args()
    input_path = args.input.resolve()
    if not input_path.exists():
        raise SystemExit(f"benchmark input does not exist: {input_path}")
    rows = load_rows(input_path)
    validate_scores(rows)
    summary = aggregate(rows)
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = write_summary(summary)
    largest, scaling_selected = write_scaling_table(summary)
    write_size_table(summary)
    tile_threads, tile_selected = write_tile_table(summary)
    write_shape_table(summary)
    smt_macros = write_smt_table(summary)
    write_sync_table(summary)
    smt_macros += write_batch_table(summary) + write_sync_macros(summary)
    write_large_table(summary)
    write_novec_table(summary)
    write_perf_table()
    write_metrics(rows, summary, largest, scaling_selected, tile_threads, tile_selected, smt_macros)
    make_figures(summary, tile_threads)
    print(f"Wrote {summary_path}")
    print(f"Wrote generated LaTeX to {GENERATED_DIR}")
    print(f"Wrote figures to {FIGURE_DIR}")


if __name__ == "__main__":
    main()
