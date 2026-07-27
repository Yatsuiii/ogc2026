"""
Recoverable-tardiness probe.

For a feasible constructed solution, take each TARDY block and ask: with every
OTHER block frozen, does an ON-TIME placement exist anywhere in its bay
(fine (x,y,orient) grid, exact geometry) -- i.e. enter at release, exit at
release+proc, crane- and collision-feasible against whoever is present then?

The constructor only tries bounding-box-corner positions. If on-time slots
exist at positions it never enumerates (nested into concavities), the tardiness
is a PLACEMENT-MODEL artifact, not fundamental -> concavity-aware placement is
the lever. Reports, per instance, the fraction of tardy blocks with a recoverable
on-time slot and how many of those slots are NON-bbox-corner (nested).
"""
import os
import sys

from ogc_lib import ROOT, load

SUB_DIR = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB_DIR not in sys.path:
    sys.path.insert(0, SUB_DIR)
import contextlib, io  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as _m  # noqa: E402
bg = _m.bg
from utils import Bay, Block  # noqa: E402
import pack, strategies as S  # noqa: E402

GRID_STEP = 2


def present_during(assignments, j, a, b, exclude):
    """Blocks in bay j whose [entry,exit) intersects [a,b)."""
    out = []
    for bid, asg in assignments.items():
        if bid == exclude or asg["bay_id"] != j:
            continue
        if asg["entry_time"] < b and a < asg["exit_time"]:
            out.append(bid)
    return out


def ontime_slot_exists(prob, bays, assignments, bid):
    """Does an on-time (enter=release, exit=release+proc) slot exist for bid
    with others frozen? Returns (exists, at_bbox_corner)."""
    blk = prob["blocks"][bid]
    r, p = blk["release_time"], blk["processing_time"]
    entry, exit_t = r, r + p
    j = assignments[bid]["bay_id"]
    bay = bays[j]
    # present sets (others frozen)
    at_entry = [Block(block_id=k, block_data=prob["blocks"][k],
                      x=int(assignments[k]["x"]), y=int(assignments[k]["y"]),
                      orient_idx=assignments[k]["orient_idx"])
                for k in present_during(assignments, j, entry, entry + 1, bid)
                if assignments[k]["entry_time"] < entry < assignments[k]["exit_time"]]
    interior = present_during(assignments, j, entry, exit_t, bid)
    interior_blocks = [Block(block_id=k, block_data=prob["blocks"][k],
                             x=int(assignments[k]["x"]), y=int(assignments[k]["y"]),
                             orient_idx=assignments[k]["orient_idx"]) for k in interior]
    # bbox-corner xs/ys (what the constructor would try)
    corner_xs, corner_ys = set(), set()
    for ib in interior_blocks:
        bb = ib.bounding_rect()
        corner_xs.add(bg.math.ceil(bb[2])); corner_ys.add(bg.math.ceil(bb[3]))

    n_orient = len(blk["shape"])
    for oi in range(n_orient):
        bb = bg._block_bbox(blk, oi)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        if bw > bay.width + 1e-6 or bh > bay.height + 1e-6:
            continue
        x0 = max(0, int(bg.math.ceil(-bb[0])))
        y0 = max(0, int(bg.math.ceil(-bb[1])))
        xmax = int(bay.width - bw) + 1
        ymax = int(bay.height - bh) + 1
        for x in range(x0, max(x0 + 1, xmax), GRID_STEP):
            for y in range(y0, max(y0 + 1, ymax), GRID_STEP):
                nb = Block(block_id=bid, block_data=blk, x=x, y=y, orient_idx=oi)
                if not bay.contains_block(nb):
                    continue
                # entry crane (vs blocks present strictly before/at entry)
                if _m.check_entry(bay, at_entry, nb, fast=True):
                    continue
                # exit crane (vs interior blocks present at exit)
                at_exit = [ib for ib, k in zip(interior_blocks, interior)
                           if assignments[k]["entry_time"] < exit_t < assignments[k]["exit_time"]]
                if _m.check_exit(bay, at_exit + [nb], nb, fast=True):
                    continue
                # collisions vs all interior
                if _m.check_collisions(bay, [nb] + interior_blocks):
                    continue
                at_corner = (x in corner_xs or x <= x0 + 1) and (y in corner_ys or y <= y0 + 1)
                return True, at_corner
    return False, False


def probe_instance(name, max_tardy=60):
    prob = load(name)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    sol, assignments = pack.pack(prob, S.order_edd(prob), assign=None)
    r = pack.evaluate(prob, sol)
    if not r["feasible"]:
        return None
    tardy = [bid for bid, a in assignments.items()
             if a["exit_time"] > prob["blocks"][bid]["due_date"]]
    tardy = tardy[:max_tardy]
    recov = 0
    nested = 0
    for bid in tardy:
        ok, corner = ontime_slot_exists(prob, bays, assignments, bid)
        if ok:
            recov += 1
            if not corner:
                nested += 1
    return {"instance": name, "Z1": r["obj1"], "n_tardy_total": len(
                [b for b, a in assignments.items() if a["exit_time"] > prob["blocks"][b]["due_date"]]),
            "n_probed": len(tardy), "recoverable": recov,
            "recoverable_nested": nested}


if __name__ == "__main__":
    names = sys.argv[1:] or ["prob_21", "prob_27", "prob_38", "prob_31", "prob_40", "prob_13"]
    for nm in names:
        res = probe_instance(nm)
        if res:
            print(f"{res['instance']:9s} Z1={res['Z1']:.0f} tardy={res['n_tardy_total']:3d} "
                  f"probed={res['n_probed']:3d} on-time-slot-exists={res['recoverable']:3d} "
                  f"(nested={res['recoverable_nested']})", flush=True)
        else:
            print(f"{nm}: infeasible construction", flush=True)
