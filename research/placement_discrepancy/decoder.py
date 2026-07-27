"""Action-level placement discrepancy decoder.

Purpose:
- keep the stable greedy EDD/default ordering control;
- expose top-k distinct feasible placement actions per block;
- guarantee action index 0 reproduces the existing stable greedy decoder;
- support exact prefix resume from snapshots for sparse discrepancy rollouts.
"""

from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass

ROOT = "/home/Yatsuiii/ogc2026"
MODS = os.path.join(ROOT, "research/claude_decoder/v107_modules")
sys.path.insert(0, MODS)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _fast_incr_feasible_insert(  # noqa: C901
    prob_info: dict, bays: list, placed_j: list, schedule_j: list,
    Xbid: int, Xa: dict
) -> bool:
    bd = prob_info["blocks"][Xbid]
    eX, xX, jX = Xa["entry"], Xa["exit"], Xa["bay_id"]
    if eX < bd["release_time"] - 1e-6:
        return False
    if xX - eX < bd["processing_time"] - 1e-6:
        return False
    if not (0 <= jX < len(bays)):
        return False
    if not (0 <= Xa["orient_idx"] < len(bd["shape"])):
        return False

    bay = bays[jX]
    X = M._blk(prob_info, Xbid, Xa)
    if not bay.contains_block(X):
        return False

    present_entry = [placed_j[i] for i, (e, x) in enumerate(schedule_j) if e <= eX < x]
    if M.check_entry(bay, present_entry, X, fast=True):
        return False
    present_exit = [placed_j[i] for i, (e, x) in enumerate(schedule_j) if e < xX and x >= xX]
    if M.check_exit(bay, present_exit, X, fast=True):
        return False

    for i, (eY, xY) in enumerate(schedule_j):
        Y = placed_j[i]
        if eY < xX and eX < xY:
            if M.check_collisions(bay, [X, Y]):
                return False
        if eX <= eY < xX:
            if M.check_entry(bay, [X], Y, fast=True):
                return False
        if eY == eX:
            if M.check_entry(bay, [Y], X, fast=True):
                return False
        if eX < xY <= xX:
            if M.check_exit(bay, [X], Y, fast=True):
                return False
    return True


class State:
    __slots__ = ("assignments", "placed", "schedules", "rects", "loads", "primary")

    def __init__(self, n_bays: int):
        self.assignments: dict = {}
        self.placed = [[] for _ in range(n_bays)]
        self.schedules = [[] for _ in range(n_bays)]
        self.rects = [[] for _ in range(n_bays)]
        self.loads = [0.0] * n_bays
        self.primary = 0.0

    def snapshot(self) -> tuple:
        return (
            {b: dict(a) for b, a in self.assignments.items()},
            [list(p) for p in self.placed],
            [list(s) for s in self.schedules],
            [list(r) for r in self.rects],
            list(self.loads),
            self.primary,
        )

    def restore(self, snap: tuple) -> None:
        a, p, s, r, ld, pr = snap
        self.assignments = {b: dict(x) for b, x in a.items()}
        self.placed = [list(x) for x in p]
        self.schedules = [list(x) for x in s]
        self.rects = [list(x) for x in r]
        self.loads = list(ld)
        self.primary = pr


@dataclass
class Action:
    assign: dict
    score: float
    bay_count: int
    fit_count: int
    tardiness_exposure: float
    overlap_pressure: int
    workload: float
    second_gap: float = 0.0

    def key(self) -> tuple:
        a = self.assign
        return (a["bay_id"], a["orient_idx"], a["x"], a["y"], a["entry"], a["exit"])


class OrderDecoder:
    def __init__(self, prob: dict, checkpoint_every: int = 16):
        self.prob = prob
        self.blocks = prob["blocks"]
        self.n = len(self.blocks)
        self.bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
        self.nb = len(self.bays)
        self.w1 = float(prob["weights"]["w1"])
        self.w2 = float(prob["weights"]["w2"])
        self.w3 = float(prob["weights"]["w3"])
        self.bay_weights = M._bay_weights(prob["bays"])
        self.ck_every = checkpoint_every
        self.stats = {"decode_calls": 0, "resume_hits": 0, "resume_blocks_total": 0}
        self.fits: dict[int, list[tuple[int, int, tuple]]] = {}
        self.fit_bays: dict[int, tuple[int, ...]] = {}
        self.window_overlap: list[int] = [0] * self.n
        for b in range(self.n):
            bd = self.blocks[b]
            fits = []
            for j, bay in enumerate(self.bays):
                for oi in range(len(bd["shape"])):
                    bb = bg._block_bbox(bd, oi)
                    if (math.ceil(-bb[0]) <= math.floor(bay.width - bb[2])
                            and math.ceil(-bb[1]) <= math.floor(bay.height - bb[3])):
                        fits.append((j, oi, bb))
            self.fits[b] = fits
            self.fit_bays[b] = tuple(sorted({j for j, _oi, _bb in fits}))
        self._precompute_overlap_pressure()
        M._blk_memo.clear()
        M._base_packs.clear()

    def _precompute_overlap_pressure(self) -> None:
        for i, bi in enumerate(self.blocks):
            cnt = 0
            for j, bj in enumerate(self.blocks):
                if i == j:
                    continue
                if max(bi["release_time"], bj["release_time"]) <= min(bi["due_date"], bj["due_date"]):
                    cnt += 1
            self.window_overlap[i] = cnt

    def _z2(self, loads) -> float:
        weighted = [u * load for u, load in zip(self.bay_weights, loads)]
        return max(weighted) - min(weighted)

    def _action_score(self, bid: int, assign: dict, loads, bb) -> float:
        bd = self.blocks[bid]
        prefs = bd["bay_preferences"]
        new_loads = list(loads)
        new_loads[assign["bay_id"]] += bd["workload"]
        return (
            self.w1 * max(0, assign["exit"] - bd["due_date"])
            + self.w2 * self._z2(new_loads)
            + self.w3 * (max(prefs) - prefs[assign["bay_id"]])
            + 1e-4 * (assign["y"] + bb[3])
        )

    def enumerate_actions(self, st: State, bid: int, top_k: int = 4) -> list[Action]:
        bd = self.blocks[bid]
        rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
        workload, prefs = bd["workload"], bd["bay_preferences"]
        smax = max(prefs)
        bay_active: dict[int, tuple[list, list]] = {}
        actions: list[Action] = []
        seen = set()
        bay_count = len(self.fit_bays[bid])
        tardy_exposure = self.w1 * max(0.0, rel + proc - due)
        overlap = self.window_overlap[bid]
        fit_count = len(self.fits[bid])

        for j, oi, bb in self.fits[bid]:
            bay = self.bays[j]
            cached = bay_active.get(j)
            if cached is None:
                active, aabbs = [], []
                for blk, rect, (_e, x) in zip(st.placed[j], st.rects[j], st.schedules[j]):
                    if x > rel:
                        active.append(blk)
                        aabbs.append(rect)
                cached = active, aabbs
                bay_active[j] = cached
            active, aabbs = cached
            positions = M._gen_candidates(bay, active, aabbs, bb)
            local_found = 0
            while positions and local_found < top_k:
                _score, assign = M._scan_candidates(
                    positions, bid, bd, j, oi, bb, bay, st.placed[j],
                    st.schedules[j], rel, proc, due, workload, smax - prefs[j],
                    st.loads, self.bay_weights, self.w1, self.w2, self.w3,
                    float("inf"), None,
                )
                if assign is None:
                    break
                rejected = (assign["x"], assign["y"])
                positions = [p for p in positions if p != rejected]
                if not _fast_incr_feasible_insert(self.prob, self.bays, st.placed[j], st.schedules[j], bid, assign):
                    continue
                key = (assign["bay_id"], assign["orient_idx"], assign["x"], assign["y"], assign["entry"], assign["exit"])
                if key in seen:
                    continue
                seen.add(key)
                actions.append(Action(
                    assign=assign,
                    score=self._action_score(bid, assign, st.loads, bb),
                    bay_count=bay_count,
                    fit_count=fit_count,
                    tardiness_exposure=tardy_exposure,
                    overlap_pressure=overlap,
                    workload=workload,
                ))
                local_found += 1

        if not actions:
            fb = self._fallback(st, bid)
            if fb is not None:
                bb = bg._block_bbox(bd, fb["orient_idx"])
                actions.append(Action(
                    assign=fb,
                    score=self._action_score(bid, fb, st.loads, bb),
                    bay_count=bay_count,
                    fit_count=fit_count,
                    tardiness_exposure=tardy_exposure,
                    overlap_pressure=overlap,
                    workload=workload,
                ))

        if not actions:
            return actions
        greedy = min(range(len(actions)), key=lambda i: actions[i].score)
        greedy_action = actions[greedy]
        others = actions[:greedy] + actions[greedy + 1:]
        others.sort(key=lambda a: (a.score, a.assign["bay_id"], a.assign["orient_idx"],
                                   a.assign["entry"], a.assign["x"], a.assign["y"]))
        ordered = [greedy_action] + others
        if len(ordered) >= 2:
            gap = ordered[1].score - ordered[0].score
            for a in ordered:
                a.second_gap = gap
        return ordered[:top_k]

    def _fallback(self, st: State, bid: int):
        bd = self.blocks[bid]
        for j, oi, bb in self.fits[bid]:
            entry = max(int(bd["release_time"]), max((int(e) for _a, e in st.schedules[j]), default=0))
            a = {"block_id": bid, "bay_id": j, "x": math.ceil(-bb[0]), "y": math.ceil(-bb[1]),
                 "orient_idx": oi, "entry": entry, "exit": entry + int(bd["processing_time"])}
            if _fast_incr_feasible_insert(self.prob, self.bays, st.placed[j], st.schedules[j], bid, a):
                return a
        return None

    def _apply_assign(self, st: State, bid: int, assign: dict) -> None:
        bd = self.blocks[bid]
        st.primary += (
            self.w1 * max(0, assign["exit"] - bd["due_date"])
            + self.w3 * (max(bd["bay_preferences"]) - bd["bay_preferences"][assign["bay_id"]])
        )
        M._insert_block(assign, st.placed, st.schedules, st.loads, self.blocks, st.assignments)
        st.rects[assign["bay_id"]].append(st.placed[assign["bay_id"]][-1].bounding_rect())

    def decode(
        self,
        order,
        discrepancies: dict[int, int] | None = None,
        top_k: int = 4,
        base_ckpts: list | None = None,
        resume_at: int = 0,
        record_trace: bool = False,
    ):
        self.stats["decode_calls"] += 1
        st = State(self.nb)
        start, ckpts = self._resume(st, base_ckpts, resume_at)
        self.stats["resume_blocks_total"] += start
        if start > 0:
            self.stats["resume_hits"] += 1
        trace = [] if record_trace else None
        discrepancies = discrepancies or {}
        for k in range(start, self.n):
            bid = order[k]
            need_k = top_k if (record_trace or k in discrepancies) else 1
            actions = self.enumerate_actions(st, bid, top_k=need_k)
            if not actions:
                return st, ckpts, float("inf"), k, trace
            idx = discrepancies.get(k, 0)
            if idx >= len(actions):
                return st, ckpts, float("inf"), k, trace
            chosen = actions[idx]
            self._apply_assign(st, bid, chosen.assign)
            if trace is not None:
                trace.append({
                    "pos": k,
                    "block_id": bid,
                    "chosen_idx": idx,
                    "action_count": len(actions),
                    "chosen_score": chosen.score,
                    "bay_count": chosen.bay_count,
                    "fit_count": chosen.fit_count,
                    "tardy_exposure": chosen.tardiness_exposure,
                    "overlap_pressure": chosen.overlap_pressure,
                    "workload": chosen.workload,
                    "second_gap": chosen.second_gap,
                    "actions": [
                        {
                            "idx": i,
                            "score": a.score,
                            "assign": a.assign,
                        }
                        for i, a in enumerate(actions)
                    ],
                })
            if (k + 1) % self.ck_every == 0:
                ckpts.append((k + 1, st.snapshot()))
        cost = st.primary + self.w2 * self._z2(st.loads)
        return st, ckpts, cost, self.n, trace

    def _resume(self, st: State, base_ckpts, resume_at: int):
        if base_ckpts is not None and resume_at > 0:
            for idx, snap in reversed(base_ckpts):
                if idx <= resume_at:
                    st.restore(snap)
                    return idx, [(i, s) for i, s in base_ckpts if i <= idx]
        return 0, [(0, st.snapshot())]

    def objective_from_state(self, st: State) -> dict:
        obj1 = 0.0
        obj3 = 0.0
        for b, a in st.assignments.items():
            bd = self.blocks[b]
            obj1 += max(0.0, a["exit"] - bd["due_date"])
            obj3 += max(bd["bay_preferences"]) - bd["bay_preferences"][a["bay_id"]]
        if self.nb >= 2:
            obj2 = math.floor(max(
                abs(self.bay_weights[j1] * st.loads[j1] - self.bay_weights[j2] * st.loads[j2])
                for j1 in range(self.nb) for j2 in range(self.nb) if j1 != j2
            ))
        else:
            obj2 = 0.0
        objective = self.w1 * obj1 + self.w2 * obj2 + self.w3 * obj3
        return {"feasible": True, "objective": objective, "obj1": obj1, "obj2": obj2, "obj3": obj3}

    def check(self, st: State):
        sol = {"operations": M._build_operations(st.assignments)}
        rc = check_feasibility(self.prob, sol)
        return sol, rc

    def cache_metrics(self) -> dict:
        calls = max(1, self.stats["decode_calls"])
        return {
            "decode_calls": self.stats["decode_calls"],
            "resume_hits": self.stats["resume_hits"],
            "resume_blocks_avg": self.stats["resume_blocks_total"] / calls,
            "resume_fraction_avg": self.stats["resume_blocks_total"] / (calls * max(1, self.n)),
        }


def load_instance(name: str) -> dict:
    import json
    idx = int(name.split("_")[1])
    d = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, d, f"{name}.json")) as fh:
        return json.load(fh)


def edd_order(prob: dict) -> list[int]:
    return sorted(
        range(len(prob["blocks"])),
        key=lambda b: (prob["blocks"][b]["due_date"], prob["blocks"][b]["processing_time"], b),
    )
