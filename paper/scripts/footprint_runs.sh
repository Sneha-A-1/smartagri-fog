#!/usr/bin/env bash
# Runs every footprint configuration in its own process and writes one JSON line per run.
# Usage (from the repository root): bash paper/scripts/footprint_runs.sh > footprint.jsonl
for intensity in 20 100; do for farms in 1 2 4 8 16 32; do for alg in mct edge_ward aura; do for seed in 1 2; do
  uv run python paper/scripts/footprint_run.py "$farms" "$intensity" "$alg" "$seed" 2>/dev/null | grep '^{'
done; done; done; done
