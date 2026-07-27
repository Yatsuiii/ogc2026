"""Macro destroy-and-reconstruct probe: a genuinely larger, GRASP-style version of
dev/alns_probe.py, built to test whether a bigger connected congestion region can cross a
barrier that the 8-26 block component ALNS could not (see dev/METHODS_LOG.md 2026-07-16:
that axis topped out at 0% to -0.92% and is closed as a *neighborhood* question -- this
tests whether *scale* changes the answer, not whether beam tuning does).

Differences from alns_probe.py, all deliberate:
  - Components are 40-100 blocks, grown from 2-3 tardy seeds at once (not one), so a
    component can span most of a congested bay/epoch rather than one obstruction chain.
  - The beam is narrow (default 6) and alt-per-step small (default 4) -- tractable at this
    scale is the point, not beam power. If this alone can't find a barrier-crossing move,
    a wider beam on a smaller region already couldn't either (dev/alns_probe.py result).
  - MACRO_FORCE_KEEP=1 (default) reproduces alns_probe.py's monotone-safe guarantee: the
    all-keep path is force-retained through every beam cut, so this run can never finish
    worse than the incumbent it started from. MACRO_FORCE_KEEP=0 drops that guarantee --
    the incumbent placement is offered as ONE alternative like any other and can be beamed
    out, so the search can genuinely land somewhere that does not reproduce the incumbent
    substructure at all. That run is NOT safe: it is checked feasible and only accepted if
    it beats the running best, but a rejected free run is thrown away, not reverted-to-same.
  - No improvement gate at any intermediate step either way -- partial states may get worse
    before the component is fully rebuilt, which is the entire premise of a macro move.

Usage: macro_probe.py <sub_dir> <instance> <incumbent_sol> <budget_s> <out_json>
Env: MACRO_SIZES MACRO_SEEDS MACRO_BEAM MACRO_ALT MACRO_CAND MACRO_ORDERS
     MACRO_FORCE_KEEP MACRO_SEED MACRO_LOG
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

SIZES = [int(v) for v in os.environ.get("MACRO_SIZES", "40,60,80,100").split(",")]
SEEDS_PER = int(os.environ.get("MACRO_SEEDS", "2"))
BEAM = int(os.environ.get("MACRO_BEAM", "6"))
ALT = int(os.environ.get("MACRO_ALT", "4"))
ORDERS = os.environ.get("MACRO_ORDERS", "constrained,edd,tardy").split(",")
FORCE_KEEP = os.environ.get("MACRO_FORCE_KEEP", "1") == "1"
LOG = os.environ.get("MACRO_LOG", "1") == "1"
S._MAX_CANDIDATES_PER_ORIENT = int(
    os.environ.get("MACRO_CAND", str(S._MAX_CANDIDATES_PER_ORIENT)))
rng = random.Random(int(os.environ.get("MACRO_SEED", "12345")))

with open(instance_path, encoding="utf-8") as fh:
    prob = json.load(fh)
with open(solution_path, encoding="utf-8") as fh:
    sol = json.load(fh)
sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))

rc0 = S.check_feasibility(prob, sol)
if not rc0["feasible"]:
    raise SystemExit(f"incumbent infeasible at stage {rc0['stage']}")

bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
bw = S._bay_weights(prob["bays"])
w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
AS, PL, SC, LD = S._parse_solution(prob, sol)

KEEP = 2


def obj_now() -> float:
    return S._compute_objective_approx(prob, AS, LD, bw)


def _orient_positions(bay, j: int, bd: dict, oi: int):
    bb = S.bg._block_bbox(bd, oi)
    if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
        return None
    aabbs = [b.bounding_rect() for b in PL[j]]
    return list(S._gen_candidates(bay, PL[j], aabbs, bb))


def _score_at(bid: int, bd: dict, j: int, bay, oi: int, px: float, py: float,
               r: float, proc: float, due: float, load: float, pen: float):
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


def alt_placements(bid: int, cap: int) -> list[tuple[float, dict]]:
    """Top-`cap` scored NEW placements for bid -- the incumbent's own placement is handled
    separately in expand(), not offered here (see the note there)."""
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
    return found[:cap]


def build_macro_component(seeds: list[int], size: int) -> list[int]:
    """Grow a congestion region from several seeds at once, so a single component can span
    most of a congested bay/epoch instead of one obstruction chain. Same space-time weight
    as alns_probe.py's build_component (temporal overlap x workload, other-bay x 0.35), just
    started from a multi-seed frontier and grown to macro scale."""
    members, mset = list(seeds), set(seeds)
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
                    wgt *= 0.35
                if wgt > cand.get(oid, 0.0):
                    cand[oid] = wgt
        if not cand:
            break
        ranked = sorted(cand.items(), key=lambda kv: -kv[1])
        top = ranked[:4] if rng.random() < 0.3 else ranked[:1]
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


def expand(base: tuple, nodes: list[tuple], bid: int, keep: dict) -> list[tuple]:
    out: list[tuple] = []
    for placements, _s, was_keep in nodes:
        materialize(base, placements)
        if was_keep:
            # `placements` so far is a strict subset of the original checker-feasible
            # configuration (every block in it still sits at its incumbent placement), so
            # adding `bid` at ITS incumbent placement is also guaranteed feasible -- and
            # _incr_feasible_insert has confirmed false negatives on exactly this reuse
            # pattern (arbitrary-order reinsertion of a dense bay; see
            # dev/METHODS_LOG.md 2026-07-17: forcing a rejected keep placement through and
            # checking the full rebuilt state with the real Stage-5 checker showed it was
            # always genuinely feasible). It was validated against the engine's own
            # forward-construction order, not this one, so it is bypassed only on this
            # still-pure-keep lineage, never once a node has taken a non-keep placement.
            S._insert_block(keep, PL, SC, LD, blocks, AS)
            out.append((placements + [dict(keep)], obj_now(), True))
            S._remove_block(bid, AS, PL, SC, LD, blocks)
        elif S._incr_feasible_insert(prob, bays, AS, bid, keep):
            S._insert_block(keep, PL, SC, LD, blocks, AS)
            out.append((placements + [dict(keep)], obj_now(), False))
            S._remove_block(bid, AS, PL, SC, LD, blocks)
        for _sc, a in alt_placements(bid, ALT):
            if not S._incr_feasible_insert(prob, bays, AS, bid, a):
                continue
            S._insert_block(a, PL, SC, LD, blocks, AS)
            out.append((placements + [a], obj_now(), False))
            S._remove_block(bid, AS, PL, SC, LD, blocks)
    out.sort(key=lambda t: t[1])
    cut = out[:BEAM]
    if not FORCE_KEEP:
        return cut
    if any(nd[KEEP] for nd in cut):
        return cut
    keeps = [nd for nd in out if nd[KEEP]]
    return (cut[:-1] + keeps[:1]) if keeps else cut


def rebuild(members: list[int], mode: str, deadline: float) -> float | None:
    order = static_order(members, mode)
    keeps = {b: dict(AS[b]) for b in members}
    inc = S._snapshot_state(AS, PL, SC, LD)
    for b in members:
        S._remove_block(b, AS, PL, SC, LD, blocks)
    base = S._snapshot_state(AS, PL, SC, LD)

    nodes: list[tuple] = [([], obj_now(), True)]
    for step in range(len(members)):
        if time.monotonic() >= deadline:
            S._restore_state(inc, AS, PL, SC, LD)
            return None
        bid = order[step]
        nodes = expand(base, nodes, bid, keeps[bid])
        if not nodes:
            S._restore_state(inc, AS, PL, SC, LD)
            return None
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
    n_seeds = min(SEEDS_PER, len(pool))
    top = pool[:max(6, n_seeds * 3)]
    seeds = rng.sample(top, min(n_seeds, len(top)))
    size = SIZES[rng.randrange(len(SIZES))]
    mode = ORDERS[rng.randrange(len(ORDERS))]
    comp = build_macro_component(seeds, size)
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
        if LOG:
            print(f"  accept seeds={seeds} size={len(comp)} order={mode} gain={gain:+,.0f} "
                  f"obj={best_obj:,.0f} force_keep={FORCE_KEEP} [{time.monotonic() - t0:.1f}s]",
                  flush=True)
    else:
        S._restore_state(best_state, AS, PL, SC, LD)

S._restore_state(best_state, AS, PL, SC, LD)
cand = {"operations": S._build_operations(AS)}
rc = S.check_feasibility(prob, cand)
if not rc["feasible"]:
    raise SystemExit(f"macro probe produced INFEASIBLE at stage {rc['stage']}")
with open(output_path, "w", encoding="utf-8") as fh:
    json.dump(cand, fh, separators=(",", ":"))

d = rc["objective"] - rc0["objective"]
print(f"MACRO {os.path.basename(instance_path)} beam={BEAM} alt={ALT} "
      f"cand={S._MAX_CANDIDATES_PER_ORIENT} force_keep={FORCE_KEEP} "
      f"attempts={attempts} accepts={accepts}")
print(f"  obj {rc0['objective']:,.0f} -> {rc['objective']:,.0f}  "
      f"delta={d:+,.0f} ({100 * d / rc0['objective']:+.2f}%)  "
      f"Z1 {rc0['obj1']:.0f} -> {rc['obj1']:.0f}  feasible={rc['feasible']}")
for (sz, mode), (n, acc, gain, secs, dl) in sorted(stats.items()):
    fin = sorted(x for x in dl if x != float("inf"))
    lo = f"{fin[0]:+,.0f}" if fin else "-"
    med = f"{fin[len(fin) // 2]:+,.0f}" if fin else "-"
    print(f"  size={sz:<4} order={mode:<11} tries={n:<3} accepts={acc:<3} "
          f"gain={gain:>11,.0f}  best={lo:>12}  median={med:>12}  "
          f"failed={len(dl) - len(fin):<3} {secs / max(1, n):.1f}s/try")
