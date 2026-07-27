"""Joint-action MCTS constructor, built from empty.

Every prior from-empty constructor in this repo (order-only CP-SAT, EDD-fix,
backward-reservation, decoder, windowed CP-SAT, and the fixed-width beam in
`_access_graph.py`) fixes *how* it branches -- a static order, a static beam width,
or a static lookahead -- and then commits.  This module reuses that beam's validated
primitives (candidate generation, the fast incremental checker, the fused C scan) but
replaces the branching/commit rule with PUCT selection + progressive widening over a
real search tree, so joint order/placement decisions get many independently-evaluated
completions instead of one wide pass.

State = a `_access_graph.State` (partial bay schedule): assignments, per-bay placed
blocks, per-bay schedules, per-bay loads, running primary (obj1+obj3) cost, insertion
order, remaining block ids.  A tree edge = one block's placement (one of a handful of
top-scored (bay, orient, x, y) options for one of a handful of urgent remaining
blocks).  A completed leaf is scored ONLY by the real checker-feasible objective --
no partial-objective ranking is trusted as a proxy for a full trajectory's value.

Usage:
    python dev/mcts_construct.py INSTANCE_JSON BUDGET_SECONDS OUTPUT_JSON

Env knobs:
    MCTS_C_PUCT=1.4 MCTS_PW_C=2.0 MCTS_PW_ALPHA=0.5
    MCTS_FRONTIER=4 MCTS_PLACE_BRANCH=3
    MCTS_SETTLE_RESERVE=45 MCTS_ELITES=3
    MCTS_ROLLOUT_MODES=edd,release,slack,difficulty
    MCTS_SEED=1 MCTS_LOG=1 MCTS_LOG_EVERY=25
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBMISSION = os.path.join(ROOT, "archive/submissions/submission_v117_fromv110")
sys.path.insert(0, SUBMISSION)

import baseline_greedy as bg  # noqa: E402,F401
import _v95_core as M  # noqa: E402
import _access_graph as AG  # noqa: E402
from utils import Bay  # noqa: E402


C_PUCT = float(os.environ.get("MCTS_C_PUCT", "1.4"))
PW_C = float(os.environ.get("MCTS_PW_C", "2.0"))
PW_ALPHA = float(os.environ.get("MCTS_PW_ALPHA", "0.5"))
FRONTIER = max(2, int(os.environ.get("MCTS_FRONTIER", "4")))
PLACE_BRANCH = max(1, int(os.environ.get("MCTS_PLACE_BRANCH", "3")))
SETTLE_RESERVE = float(os.environ.get("MCTS_SETTLE_RESERVE", "45"))
ELITES = max(1, int(os.environ.get("MCTS_ELITES", "3")))
ROLLOUT_MODES = os.environ.get("MCTS_ROLLOUT_MODES", "edd,release,slack,difficulty").split(",")
SEED = int(os.environ.get("MCTS_SEED", "1"))
LOG = os.environ.get("MCTS_LOG", "1") == "1"
LOG_EVERY = max(1, int(os.environ.get("MCTS_LOG_EVERY", "25")))


class _Node:
    __slots__ = ("state", "parent", "action", "prior", "N", "W", "children", "untried")

    def __init__(self, state: "AG.State", parent: "_Node | None" = None,
                 action: dict | None = None, prior: float = 1.0):
        self.state = state
        self.parent = parent
        self.action = action
        self.prior = prior
        self.N = 0
        self.W = 0.0
        self.children: dict[tuple, "_Node"] = {}
        self.untried: list[tuple[tuple, float]] | None = None


def _action_key(assignment: dict) -> tuple:
    return (assignment["block_id"], assignment["bay_id"], assignment["x"],
            assignment["y"], assignment["orient_idx"], assignment["entry"])


def _action_pool(state: "AG.State", prob: dict, bays: list[Bay], bay_weights: list[float],
                 w1: float, w2: float, w3: float) -> list[tuple[tuple, float]]:
    """Sorted [(score, bid, assignment), prior] pool: a handful of urgent blocks, each
    with a handful of scored placement alternatives, prior = softmax(-score)."""
    half = max(1, FRONTIER // 2)
    frontier = list(dict.fromkeys(
        AG._urgent_frontier(prob, bays, state.remaining, half, mode="edd")
        + AG._urgent_frontier(prob, bays, state.remaining, half + 1, mode="difficulty")
    ))[:FRONTIER]
    pool: list[tuple[float, int, dict]] = []
    for bid in frontier:
        options = AG._placement_options(state, prob, bays, bid, bay_weights,
                                        w1, w2, w3, cap=PLACE_BRANCH)
        for score, assignment in options:
            pool.append((score, bid, assignment))
    if not pool:
        return []
    pool.sort(key=lambda t: t[0])
    smin = pool[0][0]
    temp = max(1.0, abs(smin) * 0.05 + 1.0)
    exps = [math.exp(-(s - smin) / temp) for s, _b, _a in pool]
    z = sum(exps) or 1.0
    return [(item, e / z) for item, e in zip(pool, exps)]


def _ensure_untried(node: _Node, prob: dict, bays: list[Bay], bay_weights: list[float],
                    w1: float, w2: float, w3: float) -> None:
    if node.untried is not None:
        return
    node.untried = _action_pool(node.state, prob, bays, bay_weights, w1, w2, w3)
    if node.untried:
        return
    bid = next(iter(node.state.remaining))
    fb = AG._fallback_options(node.state, prob, bays, bid, bay_weights, w1, w2, w3)
    node.untried = [((fb[0][0], bid, fb[0][1]), 1.0)] if fb else []


def _expand_next(node: _Node, prob: dict, w1: float, w3: float) -> _Node | None:
    """Materialize the next not-yet-expanded action from `node.untried` as a real
    child node, or None if every widened action already has a child."""
    k = min(len(node.untried), max(1, math.ceil(PW_C * ((node.N + 1) ** PW_ALPHA))))
    if len(node.children) >= k:
        return None
    for (_score, bid, assignment), prior in node.untried:
        key = _action_key(assignment)
        if key in node.children:
            continue
        child_state = AG._insert(node.state, prob, assignment, w1, w3)
        child_state.remaining = node.state.remaining - {bid}
        child = _Node(child_state, node, assignment, prior)
        node.children[key] = child
        return child
    return None


def _puct_best(node: _Node) -> _Node:
    parent_sqrt = math.sqrt(max(1, node.N))
    best_child, best_score = None, -1e18
    for child in node.children.values():
        q = (child.W / child.N) if child.N > 0 else 0.0
        u = C_PUCT * child.prior * parent_sqrt / (1 + child.N)
        s = q + u
        if s > best_score:
            best_score, best_child = s, child
    return best_child


def _select(root: _Node, prob: dict, bays: list[Bay], bay_weights: list[float],
           w1: float, w2: float, w3: float) -> tuple[_Node, bool]:
    node = root
    while True:
        if not node.state.remaining:
            return node, True
        _ensure_untried(node, prob, bays, bay_weights, w1, w2, w3)
        if not node.untried:
            return node, True  # dead end: no legal placement for anything remaining
        child = _expand_next(node, prob, w1, w3)
        if child is not None:
            return child, False
        node = _puct_best(node)


def _pick_urgent(prob: dict, bays: list[Bay], remaining: frozenset[int], mode: str) -> int:
    if mode == "release":
        return min(remaining, key=lambda b: (prob["blocks"][b]["release_time"],
                                             prob["blocks"][b]["due_date"], b))
    return AG._urgent_frontier(prob, bays, remaining, 1, mode=mode)[0]


def _rollout_complete(state: "AG.State", prob: dict, bays: list[Bay], bay_weights: list[float],
                      w1: float, w2: float, w3: float, mode: str,
                      deadline: float) -> "AG.State":
    """Mixed-policy greedy completion to a full assignment. Clones once, then mutates
    the scratch copy in place (same pattern as `_access_graph._probe_cost`'s committed
    rollout) -- a fresh clone per inserted block would make full-length rollouts O(n^2)."""
    trial = state.clone()
    blocks = prob["blocks"]
    while trial.remaining:
        cur_mode = mode if time.monotonic() < deadline else "edd"
        bid = _pick_urgent(prob, bays, trial.remaining, cur_mode)
        options = AG._placement_options(trial, prob, bays, bid, bay_weights, w1, w2, w3, cap=1)
        if not options:
            options = AG._fallback_options(trial, prob, bays, bid, bay_weights, w1, w2, w3)
        if not options:
            trial.remaining = trial.remaining - {bid}
            continue
        assignment = options[0][1]
        bd = blocks[bid]
        pref = max(bd["bay_preferences"]) - bd["bay_preferences"][assignment["bay_id"]]
        trial.primary_cost += (w1 * max(0, assignment["exit"] - bd["due_date"]) + w3 * pref)
        M._insert_block(assignment, trial.placed, trial.schedules, trial.loads, blocks,
                        trial.assignments)
        trial.order = trial.order + (bid,)
        trial.remaining = trial.remaining - {bid}
    return trial


def _backprop(node: _Node | None, value: float) -> None:
    while node is not None:
        node.N += 1
        node.W += value
        node = node.parent


def _record_elite(elites: dict[tuple, tuple[float, dict]], obj: float, order: tuple,
                  sol: dict) -> None:
    prev = elites.get(order)
    if prev is not None and prev[0] <= obj:
        return
    elites[order] = (obj, sol)
    if len(elites) > ELITES * 6:
        keep = dict(sorted(elites.items(), key=lambda kv: kv[1][0])[:ELITES * 2])
        elites.clear()
        elites.update(keep)


def _simulate(root: _Node, prob: dict, bays: list[Bay], bay_weights: list[float],
             w1: float, w2: float, w3: float, ref_obj: float, deadline: float,
             elites: dict) -> float | None:
    leaf, terminal = _select(root, prob, bays, bay_weights, w1, w2, w3)
    if terminal:
        final_state = leaf.state
    else:
        mode = ROLLOUT_MODES[random.randrange(len(ROLLOUT_MODES))]
        final_state = _rollout_complete(leaf.state, prob, bays, bay_weights, w1, w2, w3,
                                        mode, deadline)
    sol = {"operations": M._build_operations(final_state.assignments)}
    rc = M.check_feasibility(prob, sol)
    if rc["feasible"]:
        value = (ref_obj - rc["objective"]) / ref_obj
        if len(final_state.remaining if hasattr(final_state, "remaining") else ()) == 0:
            _record_elite(elites, rc["objective"], final_state.order, sol)
        _backprop(leaf, value)
        return rc["objective"]
    _backprop(leaf, -1.0)
    return None


def _build_reference(state0: "AG.State", prob: dict, bays: list[Bay],
                     bay_weights: list[float], w1: float, w2: float, w3: float,
                     start: float, construct_deadline: float, budget: float) -> tuple:
    """A single EDD-only greedy completion: the search's safety net (always feasible
    if any full assignment is reachable at all) and the reward-normalization scale."""
    ref_deadline = min(construct_deadline, start + max(10.0, 0.15 * budget))
    ref_state = _rollout_complete(state0, prob, bays, bay_weights, w1, w2, w3, "edd",
                                  ref_deadline)
    ref_sol = {"operations": M._build_operations(ref_state.assignments)}
    ref_rc = M.check_feasibility(prob, ref_sol)
    ref_obj = ref_rc["objective"] if ref_rc["feasible"] else (
        w1 * sum(b["processing_time"] for b in prob["blocks"]) + 1.0)
    if LOG:
        tag = "feasible" if ref_rc["feasible"] else "INFEASIBLE"
        print(f"REF (EDD safety net) {tag} obj={ref_obj:,.0f} "
              f"elapsed={time.monotonic() - start:.1f}s", flush=True)
    return ref_state, ref_sol, ref_rc, ref_obj


def _run_search(root: _Node, prob: dict, bays: list[Bay], bay_weights: list[float],
                w1: float, w2: float, w3: float, ref_obj: float, construct_deadline: float,
                elites: dict, best_seen: float, start: float) -> None:
    sims = 0
    feas_sims = 0
    while time.monotonic() < construct_deadline:
        obj = _simulate(root, prob, bays, bay_weights, w1, w2, w3, ref_obj,
                        construct_deadline, elites)
        sims += 1
        if obj is not None:
            feas_sims += 1
            best_seen = min(best_seen, obj)
        if LOG and sims % LOG_EVERY == 0:
            print(f"sim={sims} feas={feas_sims} root_children={len(root.children)} "
                  f"root_N={root.N} best_seen={best_seen:,.0f} "
                  f"elapsed={time.monotonic() - start:.1f}s", flush=True)
    if LOG:
        print(f"MCTS search done: sims={sims} feasible={feas_sims} "
              f"root_children={len(root.children)} elites={len(elites)} "
              f"elapsed={time.monotonic() - start:.1f}s", flush=True)


def _settle_elites(prob: dict, elites: dict, deadline: float,
                   best_sol: dict | None, best_rc: dict | None) -> tuple[dict, dict]:
    ranked = sorted(elites.values(), key=lambda kv: kv[0])[:ELITES]
    remaining_budget = max(0.0, deadline - time.monotonic())
    per_elite = remaining_budget / max(1, len(ranked)) if ranked else 0.0
    for obj, sol in ranked:
        elite_deadline = min(deadline, time.monotonic() + per_elite)
        settled_sol, settled_rc = AG._settle_full(prob, sol, elite_deadline)
        if LOG:
            print(f"SETTLE elite raw={obj:,.0f} -> settled="
                  f"{settled_rc['objective']:,.0f} feasible={settled_rc['feasible']}",
                  flush=True)
        if settled_rc["feasible"] and (best_rc is None
                                       or settled_rc["objective"] < best_rc["objective"]):
            best_sol, best_rc = settled_sol, settled_rc
    return best_sol, best_rc


def mcts_construct(prob: dict, budget: float) -> tuple[dict, dict]:
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    n_bays = len(bays)
    n = len(prob["blocks"])
    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    bay_weights = M._bay_weights(prob["bays"])
    start = time.monotonic()
    deadline = start + budget
    settle_reserve = min(SETTLE_RESERVE, budget * 0.25)
    construct_deadline = deadline - settle_reserve

    state0 = AG.State({}, [[] for _ in bays], [[] for _ in bays], [0.0] * n_bays,
                      0.0, (), frozenset(range(n)))
    ref_state, ref_sol, ref_rc, ref_obj = _build_reference(
        state0, prob, bays, bay_weights, w1, w2, w3, start, construct_deadline, budget)
    best_sol, best_rc = (ref_sol, ref_rc) if ref_rc["feasible"] else (None, None)

    elites: dict[tuple, tuple[float, dict]] = {}
    if ref_rc["feasible"]:
        elites[ref_state.order] = (ref_rc["objective"], ref_sol)

    root = _Node(state0)
    best_seen = ref_rc["objective"] if ref_rc["feasible"] else float("inf")
    _run_search(root, prob, bays, bay_weights, w1, w2, w3, ref_obj, construct_deadline,
               elites, best_seen, start)

    best_sol, best_rc = _settle_elites(prob, elites, deadline, best_sol, best_rc)
    if best_sol is None:
        raise RuntimeError("MCTS constructor produced no feasible solution")
    return best_sol, best_rc


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    instance_path, budget_s, output_path = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    with open(instance_path, encoding="utf-8") as fh:
        prob = json.load(fh)
    random.seed(SEED)
    M._blk_memo.clear()
    M._base_packs.clear()
    started = time.monotonic()
    sol, rc = mcts_construct(prob, budget_s)
    elapsed = time.monotonic() - started
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(sol, fh, indent=2, sort_keys=True)
    print(f"FINAL feasible={rc['feasible']} objective={rc['objective']:,.0f} "
          f"Z1={rc['obj1']:,.0f} Z2={rc['obj2']:,.0f} Z3={rc['obj3']:,.0f} "
          f"elapsed={elapsed:.1f}s output={output_path}", flush=True)


if __name__ == "__main__":
    main()
