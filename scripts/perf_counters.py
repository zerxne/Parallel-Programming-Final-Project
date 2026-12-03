#!/usr/bin/env python3
"""Measure per-cell hardware counters for each kernel with `perf stat`.

perf counts the whole process, which also generates the sequences and touches
the freshly allocated DP matrix.  To isolate the kernel, every configuration
is run twice with no warm-up, once with 1 timed repetition and once with
1 + EXTRA repetitions; the difference divided by EXTRA is the cost of one
kernel execution.  Counts are summed over all threads (perf's default).
"""

import argparse
import csv
import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXECUTABLE = ROOT / "bin" / "sw_bench"
EVENTS = [
    "cycles",
    "instructions",
    "mem_load_retired.l1_miss",
    "mem_load_retired.l2_miss",
    "mem_load_retired.l3_miss",
]
EXTRA = 5
SIZE = 8192
CASES = [
    ("sequential", 1),
    ("sequential_linear", 1),
    ("cell_wavefront", 1),
    ("cell_linear", 1),
    ("tiled_wavefront", 1),
    ("tiled_pipeline", 1),
    ("cell_wavefront", 10),
    ("cell_linear", 10),
    ("tiled_wavefront", 10),
    ("tiled_pipeline", 10),
]


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=pathlib.Path, required=True)
    return parser.parse_args()


def run_perf(algorithm, threads, repetitions):
    command = [
        "perf", "stat", "-x", ",", "-e", ",".join(EVENTS),
        str(EXECUTABLE),
        "--algorithm", algorithm,
        "--length-x", str(SIZE), "--length-y", str(SIZE),
        "--threads", str(threads), "--tile-size", "32",
        "--warmup", "0", "--repetitions", str(repetitions),
        "--no-verify",
    ]
    environment = os.environ.copy()
    environment.update({"OMP_PLACES": "cores", "OMP_PROC_BIND": "close"})
    environment.pop("OMP_WAIT_POLICY", None)
    completed = subprocess.run(
        command, check=True, text=True, capture_output=True, env=environment
    )
    counts = {}
    for line in completed.stderr.splitlines():
        fields = line.split(",")
        if len(fields) >= 3 and fields[2] in EVENTS:
            if not fields[0].strip().isdigit():
                raise SystemExit(f"perf could not count {fields[2]}: {line}")
            counts[fields[2]] = int(fields[0])
    missing = set(EVENTS) - counts.keys()
    if missing:
        raise SystemExit(f"perf output lacks {sorted(missing)}:\n{completed.stderr}")
    return counts


def main():
    args = parse_args()
    cells = SIZE * SIZE
    rows = []
    for algorithm, threads in CASES:
        print(f"perf {algorithm} {SIZE}x{SIZE} threads={threads}", flush=True)
        short = run_perf(algorithm, threads, 1)
        long = run_perf(algorithm, threads, 1 + EXTRA)
        row = {"algorithm": algorithm, "length": SIZE, "threads": threads}
        for event in EVENTS:
            row[event] = (long[event] - short[event]) / (EXTRA * cells)
        rows.append(row)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=["algorithm", "length", "threads"] + EVENTS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
