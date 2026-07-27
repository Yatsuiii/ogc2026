"""R5.1 tail opportunity-cost ablation.

Dev-only harness. It compares the same submission under one tail-phase env
change at a time, in fresh Python processes, so CP/xbay/retime are evaluated as
displaced-work decisions rather than isolated local-improvement oracles.

Default experiments:
  default_vs_no_cpsat: OGC_CPSAT=0
  default_vs_no_xbay:  OGC_XBAY=0
  default_vs_retime:   OGC_CP_RETIME=1

Use small instance sets first; full local validation is noisy and expensive.

Environment:
  SUB=archive/submissions/submission_v39
  INSTS=31,38,40
  T=120
  REPEATS=1
  EXPERIMENTS=default_vs_no_cpsat,default_vs_no_xbay,default_vs_retime
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

WORKER = r"""
import contextlib
import hashlib
import io
import json
import os
import sys
import time

submission, instance, budget = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(submission))
import myalgorithm as M

with open(instance) as handle:
    problem = json.load(handle)

started = time.monotonic()
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    solution = M.algorithm(problem, budget)
    result = M.check_feasibility(problem, solution)
elapsed = time.monotonic() - started
canonical = json.dumps(solution, sort_keys=True, separators=(",", ":")).encode()

print(json.dumps({
    "feasible": result.get("feasible"),
    "objective": result.get("objective"),
    "z1": result.get("obj1"),
    "z2": result.get("obj2"),
    "z3": result.get("obj3"),
    "stage": result.get("stage"),
    "seconds": elapsed,
    "solution_sha256": hashlib.sha256(canonical).hexdigest(),
    "log_tail": captured.getvalue().splitlines()[-12:],
}, sort_keys=True))
"""


EXPERIMENTS = {
    "default_vs_no_cpsat": {"OGC_CPSAT": "0"},
    "default_vs_no_xbay": {"OGC_XBAY": "0"},
    "default_vs_retime": {"OGC_CP_RETIME": "1"},
}


def _instance_path(number: int) -> Path:
    directory = "instances" if number <= 20 else "instances2"
    return ROOT / "dev" / directory / f"prob_{number}.json"


def _run(submission: str, instance: Path, budget: float,
         overrides: dict[str, str], timeout: float):
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = "0"
    env.setdefault("OGC_GUROBI", "0")
    env.update(overrides)
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-c", WORKER, submission, str(instance), str(budget)],
            cwd=ROOT,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "status": "timeout",
            "wall_seconds": time.monotonic() - started,
            "error": str(exc),
        }
    lines = proc.stdout.strip().splitlines()
    if proc.returncode != 0 or not lines:
        return {
            "status": "process_error",
            "returncode": proc.returncode,
            "wall_seconds": time.monotonic() - started,
            "stderr_tail": proc.stderr.splitlines()[-12:],
            "stdout_tail": lines[-12:],
        }
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        return {
            "status": "parse_error",
            "returncode": proc.returncode,
            "wall_seconds": time.monotonic() - started,
            "error": str(exc),
            "stdout_tail": lines[-12:],
        }
    data.update({
        "status": "ok",
        "returncode": proc.returncode,
        "wall_seconds": time.monotonic() - started,
    })
    return data


def main():
    submission = os.environ.get("SUB", "archive/submissions/submission_v39")
    instances = [
        int(part) for part in os.environ.get("INSTS", "31,38,40").split(",")
        if part.strip()
    ]
    budget = float(os.environ.get("T", "120"))
    repeats = int(os.environ.get("REPEATS", "1"))
    selected = [
        item for item in os.environ.get(
            "EXPERIMENTS",
            "default_vs_no_cpsat,default_vs_no_xbay,default_vs_retime",
        ).split(",") if item.strip()
    ]
    timeout = max(60.0, budget + 90.0)

    output = {
        "submission": submission,
        "budget": budget,
        "repeats": repeats,
        "experiments": [],
    }
    for name in selected:
        if name not in EXPERIMENTS:
            raise SystemExit(f"unknown experiment: {name}")
        variant_env = EXPERIMENTS[name]
        rows = []
        for repeat in range(repeats):
            for inst in instances:
                path = _instance_path(inst)
                control = _run(submission, path, budget, {}, timeout)
                variant = _run(submission, path, budget, variant_env, timeout)
                delta = None
                pct = None
                if (
                    control.get("status") == "ok"
                    and variant.get("status") == "ok"
                    and control.get("feasible")
                    and variant.get("feasible")
                    and control.get("objective")
                ):
                    delta = variant["objective"] - control["objective"]
                    pct = 100.0 * delta / control["objective"]
                rows.append({
                    "instance": inst,
                    "repeat": repeat,
                    "control": control,
                    "variant": variant,
                    "variant_env": variant_env,
                    "delta": delta,
                    "pct_delta": pct,
                })
                print(json.dumps({
                    "experiment": name,
                    "instance": inst,
                    "repeat": repeat,
                    "delta": delta,
                    "pct_delta": pct,
                    "control_obj": control.get("objective"),
                    "variant_obj": variant.get("objective"),
                }, sort_keys=True), flush=True)
        ok = [
            row for row in rows
            if row["delta"] is not None
        ]
        output["experiments"].append({
            "name": name,
            "variant_env": variant_env,
            "rows": rows,
            "summary": {
                "pairs": len(ok),
                "wins": sum(1 for row in ok if row["delta"] < 0),
                "ties": sum(1 for row in ok if row["delta"] == 0),
                "losses": sum(1 for row in ok if row["delta"] > 0),
                "mean_pct_delta": (
                    sum(row["pct_delta"] for row in ok) / len(ok) if ok else None
                ),
            },
        })

    text = json.dumps(output, indent=2, sort_keys=True)
    out_path = os.environ.get("OUT")
    if out_path:
        Path(out_path).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
