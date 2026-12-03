#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output="${project_root}/results/environment.txt"
mkdir -p "$(dirname "${output}")"

{
  echo "Captured: $(date --iso-8601=seconds)"
  echo "Host: $(hostname)"
  echo "Kernel: $(uname -srmo)"
  echo
  echo "=== lscpu ==="
  lscpu
  echo
  echo "=== memory ==="
  free -h
  echo
  echo "=== compiler ==="
  "${CXX:-g++}" --version
  echo
  echo "=== OpenMP settings used by scripts/run_benchmarks.py ==="
  echo "OMP_PLACES=cores"
  echo "OMP_PROC_BIND=close"
  echo "OMP_WAIT_POLICY=<runtime default> (study 'smt' also uses ACTIVE and PASSIVE)"
  echo
  echo "=== build flags (Makefile) ==="
  make -s -C "${project_root}" -pn 2>/dev/null | grep -E '^CXXFLAGS (\?|:)?=' | head -1 || true
  echo
  # Background load matters: with 20 workers on 20 logical CPUs, any other
  # busy process forces one worker to time-share and stalls every barrier.
  echo "=== background load before benchmark ==="
  uptime
  ps -eo pid,pcpu,psr,comm --sort=-pcpu | head -8
} > "${output}"

echo "Wrote ${output}"
