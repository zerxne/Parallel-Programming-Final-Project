#!/usr/bin/env python3
"""Run the reproducible Smith-Waterman experiment matrix.

The executable emits one row per timed repetition. This driver adds study and
run metadata, flushes every completed case, and never times process startup,
sequence generation, allocation, or sequential verification.

OpenMP placement follows the proposal: OMP_PLACES=cores, OMP_PROC_BIND=close,
and the runtime's default wait policy.  The separate "smt" study repeats the
16/19/20-thread points with OMP_WAIT_POLICY=ACTIVE and PASSIVE to diagnose
the 20-thread slowdown (all 20 logical CPUs busy while another process also
needs a CPU), instead of silently changing the main configuration.
"""

import argparse
import csv
import datetime as dt
import os
import pathlib
import subprocess
import sys
import uuid


ROOT = pathlib.Path(__file__).resolve().parents[1]
EXECUTABLE = ROOT / "bin" / "sw_bench"
BINARIES = {"vec": EXECUTABLE, "novec": ROOT / "bin" / "sw_bench_novec"}
FIELDNAMES = [
    "run_id",
    "started_at",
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
    "repetition",
    "seconds",
    "score",
    "gcups",
    "match",
    "mismatch",
    "gap",
    "batch",
]
DEFAULT_WAIT = "default"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=("quick", "full"), default="quick")
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--similarity", type=float, default=0.25)
    parser.add_argument("--omp-places", default="cores")
    parser.add_argument("--omp-proc-bind", default="close")
    parser.add_argument("--append", action="store_true")
    return parser.parse_args()


def invoke(case, repetitions, warmup, seed, similarity, omp_places, omp_proc_bind):
    command = [
        str(BINARIES[case["binary"]]),
        "--algorithm",
        case["algorithm"],
        "--length-x",
        str(case["length_x"]),
        "--length-y",
        str(case["length_y"]),
        "--threads",
        str(case["threads"]),
        "--tile-size",
        str(case.get("tile_size", 32)),
        "--seed",
        str(seed),
        "--similarity",
        str(similarity),
        "--warmup",
        str(warmup),
        "--repetitions",
        str(repetitions),
        "--no-verify",
        "--csv",
    ]
    if case["batch"] > 1:
        command += ["--batch", str(case["batch"])]
    environment = os.environ.copy()
    environment["OMP_PLACES"] = omp_places
    environment["OMP_PROC_BIND"] = omp_proc_bind
    environment.pop("OMP_WAIT_POLICY", None)
    if case["wait_policy"] != DEFAULT_WAIT:
        environment["OMP_WAIT_POLICY"] = case["wait_policy"]
    completed = subprocess.run(
        command, check=True, text=True, capture_output=True, env=environment
    )
    return list(csv.DictReader(completed.stdout.splitlines()))


def add_case(
    cases,
    study,
    algorithm,
    m,
    n,
    threads=1,
    tile_size=32,
    wait_policy=DEFAULT_WAIT,
    binary="vec",
    batch=1,
):
    case = {
        "binary": binary,
        "batch": batch,
        "study": study,
        "algorithm": algorithm,
        "length_x": m,
        "length_y": n,
        "threads": threads,
        "tile_size": tile_size,
        "wait_policy": wait_policy,
    }
    key = tuple(case.items())
    if not any(tuple(existing.items()) == key for existing in cases):
        cases.append(case)


def experiment_matrix(profile):
    logical_cpus = os.cpu_count() or 1
    # Proposal thread set plus 19: one fewer than the logical CPU count, used
    # to separate the SMT effect from "every CPU is occupied" interference.
    proposed_threads = [1, 2, 4, 8, 10, 16, 19, 20]
    if profile == "quick":
        sizes = [256, 512, 1024, 2048]
        threads = [value for value in [1, 2, 4] if value <= logical_cpus]
        shape_cells = [(1024, 1024), (512, 2048), (256, 4096)]
        shape_threads = threads[-1]
        tile_problem = 1024
        tile_sizes = [16, 32, 64, 128]
        smt_threads = []
        large_sizes = [4096]
        novec_sizes = [2048]
        novec_threads = [1, 4]
        batch_length, batch_pairs = 256, 64
        repetitions = 3
    else:
        sizes = [256, 512, 1024, 2048, 4096, 8192]
        threads = [value for value in proposed_threads if value <= logical_cpus]
        shape_cells = [(4096, 4096), (2048, 8192), (1024, 16384)]
        shape_threads = 10 if logical_cpus >= 10 else logical_cpus
        tile_problem = 4096
        # 256 and 512 expose the "tile too large" side of the trade-off that
        # the proposal predicted: 4096/512 = 8 tiles per side < 10 threads.
        tile_sizes = [16, 32, 64, 128, 256, 512]
        smt_threads = [value for value in [16, 19, 20] if value <= logical_cpus]
        large_sizes = [16384, 32768, 65536]
        novec_sizes = [8192, 65536]
        novec_threads = [value for value in [1, 10] if value <= logical_cpus]
        # 640 pairs of 1024^2 = 10x the cells of 8192^2, long enough (>18 ms
        # even at 10 threads with SIMD) for start-up costs not to dominate.
        batch_length, batch_pairs = 1024, 640
        repetitions = 5

    cases = []
    for size in sizes:
        add_case(cases, "scaling", "sequential", size, size)
        add_case(cases, "scaling", "sequential_linear", size, size)
        for thread_count in threads:
            add_case(cases, "scaling", "cell_wavefront", size, size, thread_count)
            add_case(cases, "scaling", "tiled_wavefront", size, size, thread_count, 32)
            add_case(cases, "scaling", "tiled_tasks", size, size, thread_count, 32)
            add_case(cases, "scaling", "tiled_pipeline", size, size, thread_count, 32)
            add_case(cases, "scaling", "cell_linear", size, size, thread_count)

    # Linear-space kernels need O(m+n) memory, so they can run sizes where the
    # full (m+1)(n+1) matrix would need 1-16 GiB.
    for size in large_sizes:
        add_case(cases, "large", "sequential_linear", size, size)
        for thread_count in threads:
            add_case(cases, "large", "cell_linear", size, size, thread_count)

    # Same cell_linear source built with -fno-tree-vectorize.
    for size in novec_sizes:
        add_case(cases, "novec", "sequential_linear", size, size, binary="novec")
        for thread_count in novec_threads:
            add_case(cases, "novec", "cell_linear", size, size, thread_count, binary="novec")

    add_case(cases, "tile", "sequential", tile_problem, tile_problem)
    for algorithm in ("tiled_wavefront", "tiled_tasks", "tiled_pipeline"):
        for thread_count in threads:
            for tile_size in tile_sizes:
                add_case(
                    cases,
                    "tile",
                    algorithm,
                    tile_problem,
                    tile_problem,
                    thread_count,
                    tile_size,
                )

    # Inter-sequence ceiling: many independent pairs, no dependencies at all.
    for algorithm in ("batch_seq", "batch_simd"):
        for thread_count in threads:
            add_case(cases, "batch", algorithm, batch_length, batch_length, thread_count,
                     batch=batch_pairs)

    for m, n in shape_cells:
        add_case(cases, "shape", "sequential", m, n)
        add_case(cases, "shape", "cell_wavefront", m, n, shape_threads)
        add_case(cases, "shape", "tiled_wavefront", m, n, shape_threads, 32)
        add_case(cases, "shape", "cell_linear", m, n, shape_threads)

    # Wait-policy diagnosis; the default-policy points come from "scaling".
    for wait_policy in ("ACTIVE", "PASSIVE"):
        for thread_count in smt_threads:
            add_case(cases, "smt", "cell_wavefront", 4096, 4096, thread_count, 32, wait_policy)
            add_case(cases, "smt", "tiled_wavefront", 8192, 8192, thread_count, 32, wait_policy)
    return cases, repetitions


def main():
    args = parse_args()
    for binary in BINARIES.values():
        if not binary.exists():
            raise SystemExit(f"{binary} is missing; run `make all` first")
    if not 0.0 <= args.similarity <= 1.0:
        raise SystemExit("--similarity must be in [0,1]")

    cases, repetitions = experiment_matrix(args.profile)
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if args.append and args.output.exists() else "w"
    write_header = mode == "w" or args.output.stat().st_size == 0
    run_id = str(uuid.uuid4())
    started_at = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")

    print(
        f"Running {len(cases)} cases ({repetitions} repetitions each); "
        f"OMP_PLACES={args.omp_places} OMP_PROC_BIND={args.omp_proc_bind}; "
        f"output={args.output}",
        flush=True,
    )
    with args.output.open(mode, newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()
        for index, case in enumerate(cases, start=1):
            print(
                f"[{index:03d}/{len(cases):03d}] {case['study']} "
                f"{case['algorithm']} {case['length_x']}x{case['length_y']} "
                f"threads={case['threads']} tile={case['tile_size']} "
                f"wait={case['wait_policy']} bin={case['binary']} batch={case['batch']}",
                flush=True,
            )
            rows = invoke(
                case,
                repetitions=repetitions,
                warmup=1,
                seed=args.seed,
                similarity=args.similarity,
                omp_places=args.omp_places,
                omp_proc_bind=args.omp_proc_bind,
            )
            for row in rows:
                row.update(
                    {
                        "run_id": run_id,
                        "started_at": started_at,
                        "profile": args.profile,
                        "study": case["study"],
                        "omp_places": args.omp_places,
                        "omp_proc_bind": args.omp_proc_bind,
                        "omp_wait_policy": case["wait_policy"],
                        "binary": case["binary"],
                    }
                )
                writer.writerow(row)
            output_file.flush()
    print("Benchmark run completed.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        if error.stdout:
            print(error.stdout, file=sys.stderr)
        if error.stderr:
            print(error.stderr, file=sys.stderr)
        raise
