"""Parse timestamped [Alg] phase logs from dev/phase_roi_audit.py into a
start-objective / end-objective / seconds / gain-per-second table per phase.

Usage: python3 dev/parse_phase_roi.py <log1.log> [log2.log ...]
"""
import re
import sys

TS_RE = re.compile(r"^\[t=\s*([\d.]+)s\]\s*(.*)$")
OBJ_RE = re.compile(r"obj=([\d.]+)")

# Phase-start markers -> phase name
PHASE_STARTS = [
    (re.compile(r"Phase 1(?::| :) (baseline greedy|reusing precomputed)"), "Phase1-baseline"),
    (re.compile(r"Phase 1\.5: Gurobi"), "Phase1.5-gurobi"),
    (re.compile(r"Phase 2: reinsertion engine"), "Phase2-engine"),
    (re.compile(r"Phase 4: restarts"), "Phase4-restarts"),
    (re.compile(r"Phase 7: cross-bay relocate"), "Phase7-xbay"),
    (re.compile(r"Phase 9"), "Phase9-cpsat"),
    (re.compile(r"Phase 10: exact tardy"), "Phase10-tardy"),
]
# Phase-end / result markers that carry an objective (accept/reject/done)
PHASE_EVENTS = [
    (re.compile(r"Baseline: obj="), "Phase1-baseline-end"),
    (re.compile(r"Engine accepted: obj="), "Phase2-engine-end"),
    (re.compile(r"Engine rejected"), "Phase2-engine-end"),
    (re.compile(r"Restart improved: obj="), "Phase4-restarts-improve"),
    (re.compile(r"CP re-timing accepted: .* obj="), "CPretime-end"),
    (re.compile(r"CP re-timing rejected"), "CPretime-end"),
    (re.compile(r"Cross-bay relocate accepted: .* obj="), "Phase7-xbay-end"),
    (re.compile(r"Cross-bay relocate rejected"), "Phase7-xbay-end"),
    (re.compile(r"Final deep ejection accepted: .* obj="), "FinalEject-end"),
    (re.compile(r"Done  obj="), "Done"),
]


def parse_log(path):
    events = []  # (t, kind, label, obj_or_None)
    with open(path) as f:
        for line in f:
            m = TS_RE.match(line.strip())
            if not m:
                continue
            t = float(m.group(1))
            text = m.group(2)
            for rx, name in PHASE_STARTS:
                if rx.search(text):
                    events.append((t, "start", name, None))
            for rx, name in PHASE_EVENTS:
                if rx.search(text):
                    om = OBJ_RE.search(text)
                    obj = float(om.group(1)) if om else None
                    events.append((t, "event", name, obj))
    return events


def build_phase_table(events):
    """Turn the raw event stream into ordered (phase, t_start, t_end, obj_start, obj_end)."""
    rows = []
    last_obj = None
    last_t = 0.0
    pending_start = None
    for t, kind, name, obj in events:
        if kind == "start":
            pending_start = (name, t)
        elif kind == "event":
            phase_name = name.replace("-end", "").replace("-improve", "")
            t_start = pending_start[1] if pending_start else last_t
            obj_start = last_obj if last_obj is not None else obj
            if obj is not None:
                rows.append({
                    "phase": phase_name, "t_start": t_start, "t_end": t,
                    "obj_start": obj_start, "obj_end": obj,
                })
                last_obj = obj
            last_t = t
            pending_start = None
    return rows


def print_table(rows, label):
    print(f"\n=== {label} ===")
    print(f"{'phase':<22}{'t_start':>9}{'t_end':>9}{'secs':>8}{'obj_start':>14}{'obj_end':>14}{'gain':>12}{'gain/s':>12}")
    for r in rows:
        secs = r["t_end"] - r["t_start"]
        gain = r["obj_start"] - r["obj_end"]
        gps = gain / secs if secs > 0.01 else 0.0
        print(f"{r['phase']:<22}{r['t_start']:>9.1f}{r['t_end']:>9.1f}{secs:>8.1f}"
              f"{r['obj_start']:>14,.0f}{r['obj_end']:>14,.0f}{gain:>12,.0f}{gps:>12,.0f}")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        events = parse_log(path)
        rows = build_phase_table(events)
        print_table(rows, path)
