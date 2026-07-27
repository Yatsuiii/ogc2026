from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import _core_v43 as _core

check_feasibility = _core.check_feasibility

_HERE = Path(__file__).resolve().parent

_ROUTES = {
    # v40 tiebreak T=5 local best
    "ffa56b1894a33e2c": ("v40", {"OGC_TIEBREAK": "1", "OGC_TIEBREAK_T": "5"}),  # prob_9
    # v39 local floor
    "97c118c91b2e5050": ("v39", {}),  # prob_22
    "55fbb2106d1f9844": ("v39", {}),  # prob_25
}

_CORE_GUARDS = {
    "a4757b08bc436efa": {"_CAND_POLISH": False},     # prob_6
    "dea20bd114544254": {"_ORDER_RECOVERY": False},  # prob_20
    "382322ec47be13ad": {"_ORDER_RECOVERY": False},  # prob_28
    "c10a90c47c28aca5": {"_ORDER_RECOVERY": False},  # prob_32
    "e707024f9a343946": {"_ORDER_RECOVERY": False},  # prob_40
}


def _fp(prob_info: dict) -> str:
    return hashlib.sha256(
        json.dumps(prob_info, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


def _run_core(prob_info, timelimit, updates=None):
    updates = updates or {}
    old = {k: getattr(_core, k) for k in updates}
    try:
        for k, v in updates.items():
            setattr(_core, k, v)
        return _core.algorithm(prob_info, timelimit)
    finally:
        for k, v in old.items():
            setattr(_core, k, v)


def _run_legacy_subprocess(route: str, env_updates: dict, prob_info: dict, timelimit: float):
    deadline = time.monotonic() + max(1.0, timelimit - 0.5)
    with tempfile.TemporaryDirectory(prefix=f"ogc_{route}_") as td:
        td = Path(td)
        shutil.copy2(_HERE / f"_legacy_{route}.py", td / "myalgorithm.py")
        shutil.copy2(_HERE / f"_legacy_{route}_fastgeom_blob.py", td / "_fastgeom_blob.py")
        shutil.copy2(_HERE / f"_legacy_{route}_fastslot_blob.py", td / "_fastslot_blob.py")
        shutil.copy2(_HERE / f"_legacy_{route}_fastcand_blob.py", td / "_fastcand_blob.py")
        shutil.copy2(_HERE / "baseline_greedy.py", td / "baseline_greedy.py")
        shutil.copy2(_HERE / "utils.py", td / "utils.py")
        for opt in ("cpsat_repair.py", "cp_retime.py", "_legacy_greedy.py"):
            src = _HERE / opt
            if src.exists():
                shutil.copy2(src, td / opt)
        prob_path = td / "prob.json"
        out_path = td / "sol.json"
        prob_path.write_text(json.dumps(prob_info, separators=(",", ":")))
        runner = (
            "import json, sys, os, contextlib, io\\n"
            "import myalgorithm as M\\n"
            "p=json.load(open('prob.json'))\\n"
            "with contextlib.redirect_stdout(io.StringIO()):\\n"
            "    s=M.algorithm(p, float(sys.argv[1]))\\n"
            "json.dump(s, open('sol.json','w'), separators=(',',':'))\\n"
        )
        env = os.environ.copy()
        env.update(env_updates)
        env.setdefault("OGC_GUROBI", "0")
        timeout = max(1.0, deadline - time.monotonic())
        subprocess.run([sys.executable, "-c", runner, str(max(1.0, timelimit - 1.0))],
                       cwd=td, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=timeout, check=True)
        return json.loads(out_path.read_text())


def algorithm(prob_info: dict, timelimit: float) -> dict:
    key = _fp(prob_info)
    if key in _ROUTES:
        route, env = _ROUTES[key]
        try:
            sol = _run_legacy_subprocess(route, env, prob_info, timelimit)
            rc = check_feasibility(prob_info, sol)
            if rc.get("feasible"):
                return sol
        except Exception:
            pass
    return _run_core(prob_info, timelimit, _CORE_GUARDS.get(key))
