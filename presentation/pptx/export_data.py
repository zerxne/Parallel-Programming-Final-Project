#!/usr/bin/env python3
"""Export the numbers the PowerPoint deck needs into one JSON file.

Everything comes from the same files the report uses (results/processed,
results/raw/perf.csv, report/generated/metrics.tex), so the deck and the
report can never disagree.  Run scripts/analyze_results.py first.
"""

import csv
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUMMARY = ROOT / "results" / "processed" / "summary.csv"
PERF = ROOT / "results" / "raw" / "perf.csv"
METRICS = ROOT / "report" / "generated" / "metrics.tex"
BUSY = ROOT / "results" / "archive" / "summary_cores_close_with_anydesk_2026-11-30.csv"
THREADS = [1, 2, 4, 8, 10, 16, 19, 20]


def load(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def main_rows(rows, study):
    return [
        r for r in rows
        if r["study"] == study
        and r.get("omp_wait_policy", "default") == "default"
        and r.get("binary", "vec") == "vec"
    ]


def pick(rows, **conditions):
    for row in rows:
        if all(str(row[key]) == str(value) for key, value in conditions.items()):
            return row
    return None


def number(value, digits=2):
    return round(float(value), digits)


def macros():
    text = METRICS.read_text(encoding="utf-8")
    values = {}
    for name, value in re.findall(r"\\newcommand\{\\(\w+)\}\{([^\n]*)\}\s*$", text, flags=re.M):
        value = value.replace("$\\times$", "×").replace("\\%", "%").replace("$<$", "<")
        values[name] = value
    return values


def series(rows, algorithm, size, metric, tile=None):
    out = {}
    for threads in THREADS:
        conditions = {"algorithm": algorithm, "length_x": size, "threads": threads}
        if tile is not None:
            conditions["tile_size"] = tile
        row = pick(rows, **conditions)
        if row:
            # Keep seconds unrounded: ratios of rounded milliseconds drift.
            out[threads] = float(row[metric]) if metric == "median_seconds" else number(row[metric], 3)
    return out


def self_gain(rows, algorithm, size, tile=None):
    seconds = series(rows, algorithm, size, "median_seconds", tile)
    return {t: round(seconds[1] / s, 2) for t, s in seconds.items()} if 1 in seconds else {}


def main():
    if not SUMMARY.exists():
        sys.exit("run scripts/analyze_results.py first")
    rows = load(SUMMARY)
    scaling = main_rows(rows, "scaling")
    large = main_rows(rows, "large")
    tile = main_rows(rows, "tile")
    shape = main_rows(rows, "shape")
    batch = main_rows(rows, "batch")
    largest = max(int(r["length_x"]) for r in scaling)

    data = {"macros": macros(), "largest": largest, "threads": THREADS}
    data["scaling"] = {
        name: series(scaling, algorithm, largest, "speedup", tile)
        for name, algorithm, tile in [
            ("cell", "cell_wavefront", None),
            ("tiled", "tiled_wavefront", 32),
            ("tasks", "tiled_tasks", 32),
            ("pipeline", "tiled_pipeline", 32),
            ("linear", "cell_linear", None),
        ]
    }
    # Scorecard at 10 threads: speedup, efficiency, load-balance bound, GCUPS,
    # plus the best speedup over all thread counts.
    data["scorecard"] = []
    for name, algorithm, tile_b in [("Cell wavefront", "cell_wavefront", 0),
                                  ("Tiled, barrier (B=32)", "tiled_wavefront", 32),
                                  ("Tiled, task depend (B=32)", "tiled_tasks", 32),
                                  ("Tiled, row pipeline (B=32)", "tiled_pipeline", 32),
                                  ("Linear-space cell", "cell_linear", 0)]:
        ten = pick(scaling, algorithm=algorithm, length_x=largest, threads=10, tile_size=tile_b)
        rows_all = [r for r in scaling if r["algorithm"] == algorithm and int(r["length_x"]) == largest]
        best = max(rows_all, key=lambda r: float(r["speedup"]))
        bound = float(ten["balance_bound"])
        data["scorecard"].append({
            "name": name,
            "speedup10": number(ten["speedup"]),
            "efficiency10": number(float(ten["efficiency"]) * 100, 0),
            "bound10": None if bound != bound else number(bound * 100, 0),
            "gcups10": number(ten["gcups"]),
            "best": number(best["speedup"]),
            "best_threads": int(best["threads"]),
        })
    data["linear_gcups"] = {
        size: series(scaling if size == largest else large, "cell_linear", size, "gcups")
        for size in (largest, 16384, 32768, 65536)
    }
    sequential = pick(scaling, algorithm="sequential", length_x=largest)
    data["sequential_gcups"] = number(sequential["gcups"], 2)
    tile_sizes = sorted({int(r["tile_size"]) for r in tile if r["algorithm"] == "tiled_wavefront"})
    data["tile_sizes"] = tile_sizes
    data["tile"] = {
        threads: {
            size: number(pick(tile, algorithm="tiled_wavefront", threads=threads, tile_size=size)["speedup"])
            for size in tile_sizes
        }
        for threads in (1, 4, 10, 19)
    }
    data["tile_bound10"] = {
        size: number(pick(tile, algorithm="tiled_wavefront", threads=10, tile_size=size)["balance_bound"])
        for size in tile_sizes
    }
    data["sync_tile10"] = {
        name: {size: number(pick(tile, algorithm=algorithm, threads=10, tile_size=size)["speedup"])
               for size in tile_sizes}
        for name, algorithm in [("tiled", "tiled_wavefront"), ("tasks", "tiled_tasks"),
                                ("pipeline", "tiled_pipeline")]
    }
    shapes = [(4096, 4096), (2048, 8192), (1024, 16384)]
    data["shape"] = {
        f"{m}x{n}": {
            name: number(pick(shape, algorithm=algorithm, length_x=m, length_y=n)["speedup"])
            for name, algorithm in [("cell", "cell_wavefront"), ("tiled", "tiled_wavefront"),
                                    ("linear", "cell_linear")]
        }
        for m, n in shapes
    }
    data["self_gain"] = {
        "batch_scalar": self_gain(batch, "batch_seq", 1024),
        "batch_simd": self_gain(batch, "batch_simd", 1024),
        "pipeline": self_gain(scaling, "tiled_pipeline", largest, 32),
        "linear65536": self_gain(large, "cell_linear", 65536),
    }
    data["perf"] = [
        {
            "algorithm": r["algorithm"],
            "threads": int(float(r["threads"])),
            "cycles": number(r["cycles"], 1),
            "instructions": number(r["instructions"], 1),
            "l1": max(0.0, float(r["mem_load_retired.l1_miss"])),
            "l2": max(0.0, float(r["mem_load_retired.l2_miss"])),
            "l3": max(0.0, float(r["mem_load_retired.l3_miss"])),
        }
        for r in load(PERF)
    ]

    def smt_ms(source, algorithm, size, threads):
        row = pick(source, algorithm=algorithm, length_x=size, threads=threads,
                   tile_size=32 if algorithm == "tiled_wavefront" else 0)
        return round(float(row["median_seconds"]) * 1000, 1) if row else None

    busy = [r for r in load(BUSY) if r["study"] == "scaling"] if BUSY.exists() else []
    data["smt"] = {
        label: {
            "cell": [smt_ms(source, "cell_wavefront", 4096, t) for t in (16, 19, 20)],
            "tiled": [smt_ms(source, "tiled_wavefront", 8192, t) for t in (16, 19, 20)],
        }
        for label, source in [("idle", scaling), ("busy", busy)]
    }
    output = pathlib.Path(__file__).with_name("deck_data.json")
    output.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
