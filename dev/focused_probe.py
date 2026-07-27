"""Run selected OGC instances concurrently through probe_run.py.

Usage: focused_probe.py <submission_dir> <T> <instance> [<instance> ...]
"""

from __future__ import annotations

import os
import subprocess
import sys


sub = sys.argv[1]
budget = sys.argv[2]
instances = [int(value) for value in sys.argv[3:]]
root = "/home/Yatsuiii/ogc2026"
processes = []

for instance in instances:
    group = "instances" if instance <= 20 else "instances2"
    command = [
        sys.executable,
        "dev/probe_run.py",
        sub,
        f"dev/{group}/prob_{instance}.json",
        f"dev/focused_{os.path.basename(sub)}_p{instance}.json",
        budget,
    ]
    processes.append((instance, subprocess.Popen(
        command,
        cwd=root,
        env={**os.environ, "PYTHONHASHSEED": "0", "SHOW_LOGS": "0"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )))

failed = False
for instance, process in processes:
    output = process.communicate()[0].strip()
    print(output or f"prob_{instance}: no output", flush=True)
    failed |= process.returncode != 0

raise SystemExit(1 if failed else 0)
