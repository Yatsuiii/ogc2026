"""Probe-set comparator for baseline-vs-candidate submission branches.

Run the 193-style baseline and a candidate branch on a small fixed probe set,
then fail fast if any dense-risk probe regresses. This is meant as a cheap
pre-flight check before any full-40 run.

Usage:
  python3 dev/p2_guardrail.py archive/submissions/submission_v70 _quarantine_failed/submissions/submission_v75_p2_ctor
  python3 dev/p2_guardrail.py archive/submissions/submission_v70 _quarantine_failed/submissions/submission_v75_p2_ctor --time 60
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RUN_ONE = ROOT / "dev" / "run_one.py"


def _instance_path(num: int) -> Path:
    subdir = "instances" if num <= 20 else "instances2"
    return ROOT / "dev" / subdir / f"prob_{num}.json"


def _parse_run_one(output: str) -> dict:
    m = re.search(
        r"(?P<tag>[^:]+): obj=(?P<obj>[^ ]+) Z1=(?P<z1>[^ ]+) Z2=(?P<z2>[^ ]+) "
        r"Z3=(?P<z3>[^ ]+) \[(?P<sec>[^ ]+)s fastslot=(?P<fs>[A-Zpy]+)\]",
        output.strip().splitlines()[-1],
    )
    if not m:
        raise ValueError(f"could not parse run_one output: {output!r}")
    obj = m.group("obj")
    return {
        "tag": m.group("tag"),
        "obj": None if obj == "None" else float(obj),
        "z1": float(m.group("z1")),
        "z2": float(m.group("z2")),
        "z3": float(m.group("z3")),
        "sec": float(m.group("sec")),
        "fastslot": m.group("fs"),
    }


def _run(subdir: str, inst: Path, budget: float) -> dict:
    proc = subprocess.run(
        [sys.executable, str(RUN_ONE), subdir, str(inst), "/tmp/_p2_guardrail.json",
         str(budget)],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"run_one failed for {subdir} {inst.name} rc={proc.returncode}\n"
            f"stderr:\n{proc.stderr}"
        )
    return _parse_run_one(proc.stdout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline", help="baseline submission dir")
    ap.add_argument("candidate", help="candidate submission dir")
    ap.add_argument("--time", type=float, default=60.0)
    ap.add_argument(
        "--instances",
        default="1,5,9,14,20,27,38",
        help="comma-separated probe numbers (default checks dense-risk set)",
    )
    ap.add_argument(
        "--dense",
        default="27,38",
        help="comma-separated probes that must not regress (default 27,38)",
    )
    ap.add_argument(
        "--target",
        default="1,5,9,14,20",
        help="comma-separated probes allowed to change if dense probes stay safe",
    )
    args = ap.parse_args()

    probes = [int(x) for x in args.instances.split(",") if x.strip()]
    dense = {int(x) for x in args.dense.split(",") if x.strip()}
    target = {int(x) for x in args.target.split(",") if x.strip()}

    rows = []
    dense_regress = []
    other_regress = []

    for num in probes:
        inst = _instance_path(num)
        base = _run(args.baseline, inst, args.time)
        cand = _run(args.candidate, inst, args.time)
        if base["obj"] is None or cand["obj"] is None:
            raise RuntimeError(f"non-feasible result on prob_{num}")
        delta = cand["obj"] - base["obj"]
        rows.append({
            "instance": num,
            "baseline": base["obj"],
            "candidate": cand["obj"],
            "delta": delta,
            "dense": num in dense,
        })
        print(
            f"prob_{num:02d}: base={base['obj']:.1f} cand={cand['obj']:.1f} "
            f"delta={delta:+.1f}"
        )
        if delta > 1e-6 and num in dense:
            dense_regress.append(num)
        elif delta > 1e-6 and num not in target:
            other_regress.append(num)

    total_base = sum(r["baseline"] for r in rows)
    total_cand = sum(r["candidate"] for r in rows)
    print(
        f"sum(probes): baseline={total_base:.1f} candidate={total_cand:.1f} "
        f"delta={total_cand - total_base:+.1f}"
    )

    if dense_regress or other_regress:
        if dense_regress:
            print(f"FAIL dense regressions: {dense_regress}")
        if other_regress:
            print(f"FAIL off-target regressions: {other_regress}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
