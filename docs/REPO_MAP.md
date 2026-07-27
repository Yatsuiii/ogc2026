# Repo Map

This repository mixes a small starter solver with a large experimental workspace. Use this map to avoid starting in the wrong place.

## Recommended Entry Points

- `README.md`: top-level orientation.
- `Makefile`: simplest commands for install, test, solve, and visualization.
- `requirements.txt`: minimal starter dependencies.
- `submission/`: current submission package shape.
- `research/README.md`: research-oriented context.

## Directory Guide

### Core / starter flow

- `scripts/`: command-line entry points used by `make`.
- `solver/`: starter solver modules.
- `tests/`: starter regression tests.
- `submission/`: current submission code bundle.

### Competition starter assets

- `ogc2026/`: original starter package, baseline code, and tester app.
- `ogc2026/baseline/`: reference greedy baseline.
- `ogc2026/alg_tester/`: tester application from the starter material.

### Research and experimentation

- `dev/`: main scratchpad for high-iteration experiments, probes, compiled accelerators, and one-off analyses.
- `research/`: more structured research tracks, reports, and consolidated experiment outputs.
- `_quarantine_failed/`: preserved failed branches of work that are still useful for comparison or postmortem review.

### Historical snapshots

- `archive/submissions/`: archived solver submissions by iteration.
- `archive/workspaces/`: work directories associated with later submission lines.
- `archive/artifacts/`: archived zip artifacts.

## Practical Guidance

- If you want a minimal runnable path, stay in `Makefile`, `scripts/`, `solver/`, and `tests/`.
- If you want the latest exploratory work, inspect `dev/` and `research/`.
- If you need provenance for a behavior change, search `dev/SUBMISSION_LOG.md`, `dev/METHODS_LOG.md`, and the versioned trees under `archive/submissions/`.
