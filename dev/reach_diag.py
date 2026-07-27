"""Reachability diagnostic: can the repair primitive re-create the incumbent at all?

For every block in a converged incumbent: pull it out, then ask the two questions the
rebuild depends on.
  1. POSITION  -- does _gen_candidates still propose the block's own (x, y) for its own
     orientation? Candidate positions are generated against the CURRENTLY placed blocks,
     so a spot that existed when the block was placed may no longer be offered.
  2. ENTRY     -- _find_earliest_slot returns the EARLIEST feasible entry at a position.
     If the block's incumbent entry is later than that, no re-insertion can reproduce it:
     the repair will always pull it early, where it obstructs whoever needed that slot.

Usage: reach_diag.py <sub_dir> <instance> <incumbent_sol>
"""

import json
import os
import sys

sub, instance_path, solution_path = sys.argv[1:4]
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as S  # noqa: E402

with open(instance_path, encoding="utf-8") as fh:
    prob = json.load(fh)
with open(solution_path, encoding="utf-8") as fh:
    sol = json.load(fh)
sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))

bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
AS, PL, SC, LD = S._parse_solution(prob, sol)

pos_ok = pos_miss = 0
early_same = early_pulled = no_slot = 0
pull_total = 0
tardy_pulled = 0

for bid in sorted(AS):
    a = dict(AS[bid])
    j, oi = a["bay_id"], a["orient_idx"]
    bd = blocks[bid]
    S._remove_block(bid, AS, PL, SC, LD, blocks)

    bay = bays[j]
    aabbs = [b.bounding_rect() for b in PL[j]]
    bb = S.bg._block_bbox(bd, oi)
    cands = S._gen_candidates(bay, PL[j], aabbs, bb)
    here = (int(round(a["x"])), int(round(a["y"])))
    if any((int(round(cx)), int(round(cy))) == here for cx, cy in cands):
        pos_ok += 1
    else:
        pos_miss += 1

    blk = S.Block(bid, bd, a["x"], a["y"], oi)
    entry, _ex = S.bg._find_earliest_slot(
        blk, bay, PL[j], SC[j], bd["release_time"], bd["processing_time"])
    if entry is None:
        no_slot += 1
    elif entry < a["entry"] - 1e-6:
        early_pulled += 1
        pull_total += a["entry"] - entry
        if a["exit"] > bd["due_date"]:
            tardy_pulled += 1
    else:
        early_same += 1

    S._insert_block(a, PL, SC, LD, blocks, AS)

n = len(AS)
print(f"{os.path.basename(instance_path)}  n={n}")
print(f"  POSITION  own (x,y) still offered by _gen_candidates : {pos_ok}/{n}"
      f"   MISSING: {pos_miss}  ({100 * pos_miss / n:.1f}%)")
print(f"  ENTRY     earliest-slot == incumbent entry            : {early_same}/{n}")
print(f"            earliest-slot PULLS IT EARLIER              : {early_pulled}"
      f"  ({100 * early_pulled / n:.1f}%)  mean pull={pull_total / max(1, early_pulled):.1f}")
print(f"            no slot at its own position                 : {no_slot}")
print(f"  of the pulled-earlier blocks, {tardy_pulled} are currently TARDY")
