"""Dense-class tail ablation.

Probe the schedule-side levers that might move the board-P2-like dense class:
cross-bay relocate / deep-room, tardy-clear reserve, and the dense reserve slices.

This is intentionally small and instance-focused. It compares a control run against
one tail configuration change at a time, in fresh processes, and reports objective
deltas plus the phase markers captured from stdout.

Defaults:
  INSTS=31,38,39
  T=240
  VARIANTS=default,no_xbay,no_deeproom,no_tardy,no_retime,wide_tardy,wide_xbay
"""
from __future__ import annotations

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
import utils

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
    "log_tail": captured.getvalue().splitlines()[-20:],
}, sort_keys=True))
"""


VARIANTS = {
    "default": {},
    "no_xbay": {"OGC_XBAY": "0"},
    "no_deeproom": {"OGC_DEEPROOM": "0"},
    "no_tardy": {"OGC_TARDY": "0"},
    "no_retime": {"OGC_CP_RETIME": "0", "OGC_MIP_RETIME": "0"},
    "wide_tardy": {"OGC_TARDY_T": "180", "OGC_TARDY_MAX_Z1": "200"},
    "wide_xbay": {"OGC_XBAY_FRAC_DENSE": "0.05", "OGC_XBAY_FRAC": "0.10"},
}


def _instance_path(number: int) -> Path:
    directory = "instances" if number <= 20 else "instances2"
    return ROOT / "dev" / directory / f"prob_{number}.json"


def _run(submission: str, instance: Path, budget: float, overrides: dict[str, str],
         timeout: float):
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
        return {"status": "timeout", "wall_seconds": time.monotonic() - started,
                "error": str(exc)}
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
    submission = os.environ.get("SUB", "archive/submissions/submission_v70")
    instances = [int(part) for part in os.environ.get("INSTS", "31,38,39").split(",")
                 if part.strip()]
    budget = float(os.environ.get("T", "240"))
    selected = [name for name in os.environ.get(
        "VARIANTS",
        "default,no_xbay,no_tardy,no_retime,wide_tardy,wide_xbay",
        "default,no_xbay,no_deeproom,no_tardy,no_retime,wide_tardy,wide_xbay",
    ).split(",") if name.strip()]
    timeout = max(120.0, budget + 180.0)

    for inst in instances:
        path = _instance_path(inst)
        print(f"=== prob_{inst} ===", flush=True)
        control = _run(submission, path, budget, {}, timeout)
        print(json.dumps({
            "variant": "default",
            "instance": inst,
            "objective": control.get("objective"),
            "z1": control.get("z1"),
            "seconds": control.get("seconds"),
            "status": control.get("status"),
            "log_tail": control.get("log_tail", []),
        }, sort_keys=True), flush=True)
        base_obj = control.get("objective")
        for name in selected:
            if name == "default":
                continue
            variant = _run(submission, path, budget, VARIANTS[name], timeout)
            delta = None
            pct = None
            if (
                control.get("status") == "ok"
                and variant.get("status") == "ok"
                and control.get("feasible")
                and variant.get("feasible")
                and base_obj
            ):
                delta = variant["objective"] - base_obj
                pct = 100.0 * delta / base_obj
            print(json.dumps({
                "variant": name,
                "instance": inst,
                "delta": delta,
                "pct_delta": pct,
                "objective": variant.get("objective"),
                "z1": variant.get("z1"),
                "seconds": variant.get("seconds"),
                "status": variant.get("status"),
                "log_tail": variant.get("log_tail", []),
            }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
