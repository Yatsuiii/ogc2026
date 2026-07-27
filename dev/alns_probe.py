"""Component destroy-and-repair ALNS probe (starts from a saved feasible incumbent).

Why this exists: every move in the shipped engine is monotone and re-homes evictees one
block at a time. A destroy-and-repair move can cross a barrier that no single-block move
can, but only if the repair can actually re-create what it destroyed. It could not: the
candidate generator caps positions at OGC_MAX_CAND per orientation and ranks them against
the CURRENTLY placed blocks, so 36-68% of a converged incumbent's own (x, y) spots are no
longer offered once the block is pulled out (dev/reach_diag.py). A plain rebuild therefore
starts ~1M objective in the hole and the beam never wins it back (0/167 accepts).

Fix, and the reason this probe can only improve: every destroyed block carries its
incumbent placement as its first alternative, and the all-keep path is force-retained in
the beam at every level. Re-inserting a subset of a feasible configuration is always
feasible -- crane entry/exit checks only look at blocks PRESENT, and removing blocks only
removes obstructions -- so the all-keep path always survives and the best rebuild is the
incumbent by construction. Everything the beam explores on top of that is upside.

Usage: alns_probe.py <sub_dir> <instance> <incumbent_sol> <budget_s> <out_json>
Env: ALNS_SIZES ALNS_BEAM ALNS_ALT ALNS_ORDERS ALNS_CAND ALNS_SEED ALNS_LOG
"""

import json
import os
import random
import sys
import time

sub, instance_path, solution_path = sys.argv[1:4]
budget = float(sys.argv[4])
output_path = sys.argv[5]

sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as S  # noqa: E402

SIZES = [int(v) for v in os.environ.get("ALNS_SIZES", "8,12,18,26").split(",")]
BEAM = int(os.environ.get("ALNS_BEAM", "16"))
ALT = int(os.environ.get("ALNS_ALT", "4"))
ORDERS = os.environ.get("ALNS_ORDERS", "tardy,edd,constrained,regret2").split(",")
LOG = os.environ.get("ALNS_LOG", "1") == "1"
SEED_COMPONENT_SPOTS = os.environ.get("ALNS_SPOTS", "1") == "1"
S._MAX_CANDIDATES_PER_ORIENT = int(
    os.environ.get("ALNS_CAND", str(S._MAX_CANDIDATES_PER_ORIENT)))
rng = random.Random(int(os.environ.get("ALNS_SEED", "12345")))

with open(instance_path, encoding="utf-8") as fh:
    prob = json.load(fh)
with open(solution_path, encoding="utf-8") as fh:
    sol = json.load(fh)
# run_one dumps sorted string keys; the checker consumes EXIT before ENTRY per time.
sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))

rc0 = S.check_feasibility(prob, sol)
if not rc0["feasible"]:
    raise SystemExit(f"incumbent infeasible at stage {rc0['stage']}")

bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
bw = S._bay_weights(prob["bays"])
w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
AS, PL, SC, LD = S._parse_solution(prob, sol)

# A node is (placements, score, all_keep): placements are the component blocks fixed so
# far, in this level's order; all_keep marks the path that reproduces the incumbent.
KEEP = 2
component_spots: dict[int, list[tuple[float, float]]] = {}
last_keeps: dict[int, dict] = {}


def obj_now() -> float:
    return S._compute_objective_approx(prob, AS, LD, bw)


def _orient_positions(bay, j: int, bd: dict, oi: int) -> tuple | None:
    """Candidate (x, y) spots for this bay/orientation, or None if it can't fit at all."""
    bb = S.bg._block_bbox(bd, oi)
    if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
        return None
    aabbs = [b.bounding_rect() for b in PL[j]]
    positions = list(S._gen_candidates(bay, PL[j], aabbs, bb))
    if SEED_COMPONENT_SPOTS:
        seen = set(positions)
        for spot in component_spots.get(j, []):
            if spot not in seen:
                positions.append(spot)
                seen.add(spot)
    return positions


def _score_at(bid: int, bd: dict, j: int, bay, oi: int, px: float, py: float,
               r: float, proc: float, due: float, load: float, pen: float
               ) -> tuple[float, dict] | None:
    blk = S.Block(bid, bd, px, py, oi)
    if not bay.contains_block(blk):
        return None
    entry, ex = S.bg._find_earliest_slot(blk, bay, PL[j], SC[j], r, proc)
    if entry is None:
        return None
    s = S.bg._placement_score(max(0, ex - due), load, LD, j, pen, bw, w1, w2, w3,
                              blk.bounding_rect()[3])
    return s, {"block_id": bid, "bay_id": j, "x": px, "y": py,
               "orient_idx": oi, "entry": entry, "exit": ex}


def alt_placements(bid: int, cap: int, keep: dict | None) -> list[tuple[float, dict]]:
    """Top-`cap` scored placements for bid over all (bay, orient, position), with its
    incumbent placement `keep` forced in first and the best slot in every bay retained.
    Same slot search and score the engine uses -- _try_place_block widened to top-k."""
    bd = blocks[bid]
    r, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    load, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    found: list[tuple[float, dict]] = []
    for j, bay in enumerate(bays):
        pen = smax - prefs[j]
        for oi in range(len(bd["shape"])):
            positions = _orient_positions(bay, j, bd, oi)
            if positions is None:
                continue
            for px, py in positions:
                hit = _score_at(bid, bd, j, bay, oi, px, py, r, proc, due, load, pen)
                if hit is not None:
                    found.append(hit)
    found.sort(key=lambda t: t[0])
    keep_list = [(-1.0, dict(keep))] if keep is not None else []
    out = keep_list + found[:cap]
    have = {a["bay_id"] for _s, a in out}
    for s, a in found:
        if a["bay_id"] not in have:
            out.append((s, a))
            have.add(a["bay_id"])
    return out


def build_component(seed: int, size: int) -> list[int]:
    """Grow a congestion component out from `seed` by space-time conflict weight: blocks
    sharing its bay inside the window it wants to occupy (its space/crane blockers), plus
    blocks in other bays overlapping that window (the homes it could take instead)."""
    members, mset = [seed], {seed}
    while len(members) < size:
        cand: dict[int, float] = {}
        for m in members:
            am, bm = AS[m], blocks[m]
            lo, hi = bm["release_time"], max(AS[m]["exit"], bm["due_date"])
            for oid, ao in AS.items():
                if oid in mset:
                    continue
                ov = min(ao["exit"], hi) - max(ao["entry"], lo)
                if ov <= 0:
                    continue
                wgt = ov * blocks[oid]["workload"]
                if ao["bay_id"] != am["bay_id"]:
                    wgt *= 0.35  # other-bay overlappers: destinations, not blockers
                if wgt > cand.get(oid, 0.0):
                    cand[oid] = wgt
        if not cand:
            break
        ranked = sorted(cand.items(), key=lambda kv: -kv[1])
        top = ranked[:3] if rng.random() < 0.3 else ranked[:1]
        pick = top[rng.randrange(len(top))][0]
        members.append(pick)
        mset.add(pick)
    return members


def static_order(members: list[int], mode: str) -> list[int]:
    if mode == "edd":
        return sorted(members, key=lambda b: blocks[b]["due_date"])
    if mode == "tardy":
        return sorted(members, key=lambda b: (-max(0, AS[b]["exit"] - blocks[b]["due_date"]),
                                              blocks[b]["due_date"]))
    if mode == "constrained":
        return sorted(members, key=lambda b: (blocks[b]["due_date"] - blocks[b]["release_time"]
                                              - blocks[b]["processing_time"]))
    order = list(members)
    rng.shuffle(order)
    return order


def materialize(base: tuple, placements: list[dict]) -> None:
    S._restore_state(base, AS, PL, SC, LD)
    for a in placements:
        S._insert_block(a, PL, SC, LD, blocks, AS)


def pick_regret(base: tuple, node: list[dict], remaining: list[int], keep: dict) -> int:
    """Regret-2 over the beam-best node: place next the block that suffers most if it does
    not get its best slot. Chosen once per depth and applied to EVERY node, so all nodes at
    a depth hold the same placed set and stay score-comparable."""
    materialize(base, node)
    best_bid, best_regret = remaining[0], -1.0
    for bid in remaining:
        alts = alt_placements(bid, 2, None)
        if not alts:
            return bid  # unplaceable now -> deal with it before it gets worse
        regret = (alts[1][0] - alts[0][0]) if len(alts) > 1 else float("inf")
        if regret > best_regret:
            best_bid, best_regret = bid, regret
    return best_bid


def expand(base: tuple, nodes: list[tuple], bid: int, keep: dict) -> list[tuple]:
    """One beam level: place `bid` into every node, keeping each node's top alternatives.
    No improvement gate -- a partial state is allowed to get worse. The all-keep path is
    force-retained through the cut so the rebuild can never end below the incumbent."""
    out: list[tuple] = []
    for placements, _s, was_keep in nodes:
        materialize(base, placements)
        for _sc, a in alt_placements(bid, ALT, keep):
            if not S._incr_feasible_insert(prob, bays, AS, bid, a):
                continue
            S._insert_block(a, PL, SC, LD, blocks, AS)
            # entry must match too: the same (bay, x, y, orient) also shows up as a
            # regular alternative with an EARLIER entry (the slot search pulls ~3% of
            # blocks forward once their neighbours are gone), and mistaking that for the
            # keep path lets the real one get cut, which is how the rebuild loses.
            is_keep = was_keep and all(a[k] == keep[k] for k in
                                       ("bay_id", "x", "y", "orient_idx", "entry"))
            out.append((placements + [a], obj_now(), is_keep))
            S._remove_block(bid, AS, PL, SC, LD, blocks)
    out.sort(key=lambda t: t[1])
    cut = out[:BEAM]
    if any(nd[KEEP] for nd in cut):
        return cut
    keeps = [nd for nd in out if nd[KEEP]]
    return (cut[:-1] + keeps[:1]) if keeps else cut


def rebuild(members: list[int], mode: str, deadline: float) -> float | None:
    """Destroy `members`, beam-rebuild them, and leave the state at the best complete
    rebuild (returning its objective) or exactly as found (returning None)."""
    global component_spots, last_keeps
    order = None if mode == "regret2" else static_order(members, mode)
    keeps = {b: dict(AS[b]) for b in members}
    last_keeps = keeps
    component_spots = {}
    for assignment in keeps.values():
        component_spots.setdefault(assignment["bay_id"], []).append(
            (assignment["x"], assignment["y"]))
    inc = S._snapshot_state(AS, PL, SC, LD)
    for b in members:
        S._remove_block(b, AS, PL, SC, LD, blocks)
    base = S._snapshot_state(AS, PL, SC, LD)

    nodes: list[tuple] = [([], obj_now(), True)]
    left = list(members)
    for step in range(len(members)):
        if time.monotonic() >= deadline:
            S._restore_state(inc, AS, PL, SC, LD)
            return None
        bid = (order[step] if order is not None
               else pick_regret(base, nodes[0][0], left, keeps[left[0]]))
        nodes = expand(base, nodes, bid, keeps[bid])
        if not nodes:
            S._restore_state(inc, AS, PL, SC, LD)
            return None
        left.remove(bid)
    materialize(base, nodes[0][0])
    return nodes[0][1]


def seed_pool() -> list[int]:
    tardy = [b for b, a in AS.items() if a["exit"] > blocks[b]["due_date"]]
    tardy.sort(key=lambda b: -(AS[b]["exit"] - blocks[b]["due_date"]))
    return tardy


best_obj = rc0["objective"]
best_state = S._snapshot_state(AS, PL, SC, LD)
deadline = time.monotonic() + budget
stats: dict[tuple, list] = {}
attempts = accepts = 0

while time.monotonic() < deadline - 0.5:
    pool = seed_pool()
    if not pool:
        break
    seed = pool[rng.randrange(min(12, len(pool)))]
    size = SIZES[rng.randrange(len(SIZES))]
    mode = ORDERS[rng.randrange(len(ORDERS))]
    comp = build_component(seed, size)
    t0 = time.monotonic()
    got = rebuild(comp, mode, deadline)
    attempts += 1
    st = stats.setdefault((len(comp), mode), [0, 0, 0.0, 0.0, []])
    st[0] += 1
    st[3] += time.monotonic() - t0
    st[4].append(float("inf") if got is None else got - best_obj)
    if got is not None and got < best_obj - 1e-6:
        gain = best_obj - got
        best_obj = got
        best_state = S._snapshot_state(AS, PL, SC, LD)
        accepts += 1
        st[1] += 1
        st[2] += gain
        stolen = []
        for b in comp:
            bx, by = AS[b]["x"], AS[b]["y"]
            own = last_keeps[b]
            for other in comp:
                if other == b:
                    continue
                oth = last_keeps[other]
                if abs(bx - oth["x"]) < 1e-6 and abs(by - oth["y"]) < 1e-6 \
                        and not (abs(bx - own["x"]) < 1e-6 and abs(by - own["y"]) < 1e-6):
                    stolen.append((b, other))
        if LOG:
            tag = f" STOLEN={stolen}" if stolen else ""
            print(f"  accept seed={seed} size={len(comp)} order={mode} gain={gain:+,.0f} "
                  f"obj={best_obj:,.0f} [{time.monotonic() - t0:.1f}s]{tag}", flush=True)
    else:
        S._restore_state(best_state, AS, PL, SC, LD)

S._restore_state(best_state, AS, PL, SC, LD)
cand = {"operations": S._build_operations(AS)}
rc = S.check_feasibility(prob, cand)
if not rc["feasible"]:
    raise SystemExit(f"ALNS produced INFEASIBLE at stage {rc['stage']}")
with open(output_path, "w", encoding="utf-8") as fh:
    json.dump(cand, fh, separators=(",", ":"))

d = rc["objective"] - rc0["objective"]
print(f"ALNS {os.path.basename(instance_path)} beam={BEAM} alt={ALT} "
      f"cand={S._MAX_CANDIDATES_PER_ORIENT} attempts={attempts} accepts={accepts}")
print(f"  obj {rc0['objective']:,.0f} -> {rc['objective']:,.0f}  "
      f"delta={d:+,.0f} ({100 * d / rc0['objective']:+.2f}%)  "
      f"Z1 {rc0['obj1']:.0f} -> {rc['obj1']:.0f}  feasible={rc['feasible']}")
for (sz, mode), (n, acc, gain, secs, dl) in sorted(stats.items()):
    fin = sorted(x for x in dl if x != float("inf"))
    lo = f"{fin[0]:+,.0f}" if fin else "-"
    med = f"{fin[len(fin) // 2]:+,.0f}" if fin else "-"
    print(f"  size={sz:<3} order={mode:<11} tries={n:<3} accepts={acc:<3} "
          f"gain={gain:>11,.0f}  best={lo:>12}  median={med:>12}  "
          f"failed={len(dl) - len(fin):<3} {secs / max(1, n):.1f}s/try")
