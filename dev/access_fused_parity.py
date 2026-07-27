"""Shadow the exact fused top-k placement scan against the Python reference.

Usage:
    python dev/access_fused_parity.py SUBMISSION_DIR INSTANCE_JSON BUDGET_SECONDS

The constructor advances only with the Python reference result. The fused result is
computed against the identical state and must match exactly, including stable tie order.
"""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import sys


def _load_module(submission_dir: str):
    root = str(Path(submission_dir).resolve())
    sys.path.insert(0, root)
    return importlib.import_module("_access_graph")


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)

    module = _load_module(sys.argv[1])
    with open(sys.argv[2], encoding="utf-8") as fh:
        prob = json.load(fh)
    budget = float(sys.argv[3])
    limit = int(os.environ.get("AG_PARITY_CALLS", "2000"))
    mode = os.environ.get("AG_PARITY_MODE", "fused")
    calls = 0

    def shadow(state, prob_info, bays, bid, bay_weights, w1, w2, w3, cap):
        nonlocal calls
        expected = module._placement_options_python(
            state, prob_info, bays, bid, bay_weights, w1, w2, w3, cap)
        if calls < limit:
            if mode == "native":
                actual = module._placement_options_native_topk(
                    state, prob_info, bays, bid, bay_weights, w1, w2, w3, cap)
            else:
                actual = module._placement_options_fused(
                    state, prob_info, bays, bid, bay_weights, w1, w2, w3, cap,
                    exact_topk=True)
            if actual != expected:
                print(f"MISMATCH call={calls} bid={bid} cap={cap}")
                print(f"python={expected!r}")
                print(f"fused ={actual!r}")
                raise AssertionError("exact fused top-k parity failed")
            calls += 1
        return expected

    module._placement_options = shadow
    try:
        _sol, rc = module.construct_rung0(prob, budget)
        outcome = f"complete objective={rc['objective']:.0f}"
    except RuntimeError as exc:
        outcome = f"constructor stopped: {exc}"
    print(f"PARITY_OK mode={mode} calls={calls}/{limit} {outcome}")
    if calls == 0:
        raise RuntimeError("parity harness did not observe any placement scans")


if __name__ == "__main__":
    main()
