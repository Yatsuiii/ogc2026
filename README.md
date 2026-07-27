# OGC2026

Research and solver workspace for the OGC 2026 shipyard block scheduling problem. This repository contains the baseline package from the competition starter kit, the evolving solver code used for local experimentation, submission snapshots, and research notes that document what worked, what failed, and why.

## Repository Status

- This is an active research repository, not a trimmed release package.
- The current best local snapshot is on `main`.
- Historical experiment branches and submission snapshots are intentionally preserved.
- Large local-only artifacts such as virtual environments, caches, generated plots, and instance datasets are excluded from Git.

## Layout

- `submission/`: current competition-style submission package.
- `solver/`: lighter solver modules used by the starter workflow.
- `scripts/`: entry points referenced by the Makefile.
- `tests/`: pytest coverage for the starter workflow.
- `ogc2026/`: original starter assets, baseline implementation, and tester app.
- `dev/`: heavy experiment workspace with probes, compiled helpers, diagnostics, and result snapshots.
- `research/`: structured research code, reports, and analysis outputs.
- `archive/submissions/`: archived submission source trees.
- `archive/workspaces/`: archived scratch/work directories tied to later solver lines.
- `archive/artifacts/`: archived submission zip artifacts.
- `_quarantine_failed/`: failed or rejected submission lines kept for auditability.
- `docs/REPO_MAP.md`: quick orientation for the major directories.

## Quick Start

Use the lighter starter workflow if you want a minimal runnable entry point:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
make test
make solve
```

Useful targets:

```bash
make install
make test
make solve
make vis
make lns
make tune
```

## Notes On Scope

This repository includes:

- baseline and submission code
- exploratory solver generations
- experiment logs and JSON outputs that were considered useful to retain
- audit and review documents for solver decisions

This repository does not include all local machine state. Ignored items include virtual environments, caches, local datasets under `dev/instances*`, generated results, and other workstation-specific artifacts.

## License

The repository is licensed under the MIT License. See `LICENSE`.
