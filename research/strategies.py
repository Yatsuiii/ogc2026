"""
Construction ordering rules (Part 7) and bay-assignment rules (Part 8).

Orderings return a list of block ids. Assignments return {bid: bay_id}.
All are pure functions of the instance (no packing), so they isolate the
structural decision being tested.
"""
import numpy as np

from ogc_lib import block_features


# ===========================================================================
# ORDERINGS
# ===========================================================================

def _feat(prob):
    n_bays = len(prob["bays"])
    return [block_features(b, n_bays) for b in prob["blocks"]]


def order_edd(prob):
    bd = prob["blocks"]
    return sorted(range(len(bd)), key=lambda i: (bd[i]["due_date"], bd[i]["processing_time"]))


def order_spt(prob):
    bd = prob["blocks"]
    return sorted(range(len(bd)), key=lambda i: bd[i]["processing_time"])


def order_release(prob):
    bd = prob["blocks"]
    return sorted(range(len(bd)), key=lambda i: (bd[i]["release_time"], bd[i]["due_date"]))


def order_minslack(prob):
    """Least flexible first: slack = due-release-proc ascending, tie by due."""
    bd = prob["blocks"]
    return sorted(range(len(bd)),
                  key=lambda i: (bd[i]["due_date"] - bd[i]["release_time"] - bd[i]["processing_time"],
                                 bd[i]["due_date"]))


def order_critical_ratio(prob):
    """due ascending but among same-due, least slack then biggest footprint first."""
    f = _feat(prob)
    bd = prob["blocks"]
    return sorted(range(len(bd)),
                  key=lambda i: (bd[i]["due_date"], f[i]["slack"], -f[i]["foot_area0"]))


def order_area_desc(prob):
    """Largest footprint first (LPT-style packing), tie by due."""
    f = _feat(prob)
    bd = prob["blocks"]
    return sorted(range(len(bd)), key=lambda i: (-f[i]["foot_area0"], bd[i]["due_date"]))


def order_edd_area(prob):
    """EDD primary, largest-footprint secondary (pack big critical blocks first)."""
    f = _feat(prob)
    bd = prob["blocks"]
    return sorted(range(len(bd)), key=lambda i: (bd[i]["due_date"], -f[i]["foot_area0"]))


def order_density(prob):
    """due ascending, then footprint*proc (space-time demand) descending."""
    f = _feat(prob)
    bd = prob["blocks"]
    return sorted(range(len(bd)),
                  key=lambda i: (bd[i]["due_date"], -(f[i]["foot_area0"] * bd[i]["processing_time"])))


def order_schedule_first(prob):
    """Relaxation-first (schedule-then-geometry): relax geometry to a per-bay AREA
    cumulative resource, list-schedule each block (EDD) into the earliest window
    where added footprint fits under bay capacity, then ORDER all blocks by that
    relaxed entry time. A capacity-aware, congestion-spread order."""
    n_bays = len(prob["bays"])
    bay_area = [b["width"] * b["height"] for b in prob["bays"]]
    horizon = max(b["due_date"] for b in prob["blocks"]) + max(
        b["processing_time"] for b in prob["blocks"]) + 2
    load = [np.zeros(horizon) for _ in range(n_bays)]
    pref = assign_pref(prob)
    f = _feat(prob)
    sched = {}
    for bid in order_edd(prob):
        blk = prob["blocks"][bid]
        j = pref[bid]
        r, p, foot = blk["release_time"], blk["processing_time"], f[bid]["foot_area0"]
        entry = r
        while entry + p < horizon and (load[j][entry:entry + p] + foot > bay_area[j]).any():
            entry += 1
        load[j][entry:entry + p] += foot
        sched[bid] = entry
    return sorted(range(len(prob["blocks"])), key=lambda i: (sched[i], prob["blocks"][i]["due_date"]))


ORDERINGS = {
    "edd": order_edd,
    "schedule_first": order_schedule_first,
    "spt": order_spt,
    "release": order_release,
    "minslack": order_minslack,
    "critical_ratio": order_critical_ratio,
    "area_desc": order_area_desc,
    "edd_area": order_edd_area,
    "density": order_density,
}


# ===========================================================================
# ASSIGNMENTS
# ===========================================================================

def fitting_bays(prob, bid):
    return [j for j in range(len(prob["bays"])) if _fits(prob, bid, j)]


def assign_pref(prob):
    """Most-preferred bay AMONG bays the block fits in (fit-respecting)."""
    out = {}
    for i, b in enumerate(prob["blocks"]):
        fb = fitting_bays(prob, i) or list(range(len(prob["bays"])))
        out[i] = max(fb, key=lambda j: b["bay_preferences"][j])
    return out


def _fits(prob, bid, bay_id):
    """Does ANY orientation of block bid fit in bay_id (bbox)?"""
    bay = prob["bays"][bay_id]
    blk = prob["blocks"][bid]
    for o in blk["shape"]:
        vs = [v for l in o["layers"] if l for v in l]
        xs = [v[0] for v in vs]; ys = [v[1] for v in vs]
        bw = max(xs) - min(xs); bh = max(ys) - min(ys)
        if bw <= bay["width"] + 1e-6 and bh <= bay["height"] + 1e-6:
            return True
    return False


def _interval(blk, mode="early"):
    r, d, p = blk["release_time"], blk["due_date"], blk["processing_time"]
    if mode == "early":
        return r, r + p
    # mandatory core
    lo, hi = max(r, d - p), min(d, r + p)
    return (lo, hi) if lo < hi else (r, r + p)


def assign_peak_shave(prob, order_by="area", interval_mode="early", lam=0.0):
    """Temporal peak-shaving bay assignment (hypothesis H1).

    Greedily assign blocks (largest footprint first) to the bay that minimizes
    the resulting peak area-load RATIO inside the block's presence interval,
    among bays where the block fits. lam>0 adds a soft preference-penalty term
    so near-ties go to the preferred bay (keeps Z3 low).
    """
    n_bays = len(prob["bays"])
    bay_area = [b["width"] * b["height"] for b in prob["bays"]]
    horizon = max(b["due_date"] for b in prob["blocks"]) + 1
    load = [np.zeros(horizon) for _ in range(n_bays)]

    f = _feat(prob)
    if order_by == "area":
        seq = sorted(range(len(prob["blocks"])), key=lambda i: -f[i]["foot_area0"])
    else:
        seq = order_edd(prob)

    assign = {}
    for bid in seq:
        blk = prob["blocks"][bid]
        a, b = _interval(blk, interval_mode)
        foot = f[bid]["foot_area0"]
        prefs = blk["bay_preferences"]
        s_max = max(prefs)
        best = None
        best_key = None
        for bay_id in range(n_bays):
            if not _fits(prob, bid, bay_id):
                continue
            seg = load[bay_id][a:b]
            new_peak = (seg.max() + foot) / bay_area[bay_id] if len(seg) else foot / bay_area[bay_id]
            pref_pen = (s_max - prefs[bay_id])
            key = (new_peak + lam * pref_pen, pref_pen, bay_id)
            if best_key is None or key < best_key:
                best_key = key
                best = bay_id
        if best is None:
            fb = fitting_bays(prob, bid) or list(range(n_bays))
            best = max(fb, key=lambda j: prefs[j])
        load[best][a:b] += foot
        assign[bid] = best
    return assign


def assign_random(prob, seed=0):
    """Fit-respecting uniform-random assignment (a maximally-different start)."""
    rng = np.random.default_rng(seed)
    out = {}
    for i in range(len(prob["blocks"])):
        fb = fitting_bays(prob, i) or list(range(len(prob["bays"])))
        out[i] = int(rng.choice(fb))
    return out


def assign_area_overflow(prob, interval_mode="mand"):
    """MASTER PROBLEM 1: minimize TOTAL area-time overflow (Σ max(0, load−cap)).
    LPT-style greedy: biggest space-time demand first, to the bay adding least overflow."""
    n_bays = len(prob["bays"])
    bay_area = [b["width"] * b["height"] for b in prob["bays"]]
    horizon = max(b["due_date"] for b in prob["blocks"]) + 2
    load = [np.zeros(horizon) for _ in range(n_bays)]
    f = _feat(prob)
    seq = sorted(range(len(prob["blocks"])),
                 key=lambda i: -f[i]["foot_area0"] * prob["blocks"][i]["processing_time"])
    assign = {}
    for bid in seq:
        blk = prob["blocks"][bid]
        a, b = _interval(blk, interval_mode)
        foot = f[bid]["foot_area0"]
        prefs = blk["bay_preferences"]
        best, bk = None, None
        for j in fitting_bays(prob, bid) or range(n_bays):
            seg = load[j][a:b]
            cur = np.maximum(0, seg - bay_area[j]).sum()
            new = np.maximum(0, seg + foot - bay_area[j]).sum()
            key = (new - cur, max(prefs) - prefs[j], j)
            if bk is None or key < bk:
                bk, best = key, j
        load[best][a:b] += foot
        assign[bid] = best
    return assign


def assign_interval_coloring(prob):
    """MASTER PROBLEM 3: balanced interval-graph coloring. Spread mutually-
    conflicting blocks (overlapping windows) across bays so few co-located rivals
    share a bay; capacity/preference break ties."""
    n_bays = len(prob["bays"])
    bay_area = [b["width"] * b["height"] for b in prob["bays"]]
    iv = [_interval(b, "early") for b in prob["blocks"]]
    n = len(prob["blocks"])
    nbrs = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if iv[i][0] < iv[j][1] and iv[j][0] < iv[i][1]:
                nbrs[i].append(j); nbrs[j].append(i)
    order = sorted(range(n), key=lambda i: -len(nbrs[i]))
    f = _feat(prob)
    assign, load = {}, [0.0] * n_bays
    for bid in order:
        prefs = prob["blocks"][bid]["bay_preferences"]
        best, bk = None, None
        for j in fitting_bays(prob, bid) or range(n_bays):
            rivals = sum(1 for k in nbrs[bid] if assign.get(k) == j)
            key = (rivals, load[j] / bay_area[j], max(prefs) - prefs[j], j)
            if bk is None or key < bk:
                bk, best = key, j
        assign[bid] = best
        load[best] += f[bid]["foot_area0"]
    return assign


def _cumulative_tardiness(prob, bids, bay_id, foot_of):
    """Estimated total tardiness of `bids` if all placed in bay_id, via a 1-D
    AREA-cumulative relaxation (list-schedule by EDD under bay area capacity).
    This is the 'insert block, solve cumulative schedule, estimate downstream
    tardiness' cost GPT asked for -- a true tardiness estimate, not an overflow proxy."""
    if not bids:
        return 0.0
    bay = prob["bays"][bay_id]
    cap = bay["width"] * bay["height"]
    horizon = max(prob["blocks"][b]["due_date"] for b in bids) + max(
        prob["blocks"][b]["processing_time"] for b in bids) + 2
    load = np.zeros(horizon)
    tard = 0.0
    for b in sorted(bids, key=lambda i: (prob["blocks"][i]["due_date"],
                                         prob["blocks"][i]["processing_time"])):
        blk = prob["blocks"][b]
        r, p, foot = blk["release_time"], blk["processing_time"], foot_of[b]
        entry = r
        while entry + p < horizon and (load[entry:entry + p] + foot > cap).any():
            entry += 1
        load[entry:entry + p] += foot
        tard += max(0, entry + p - blk["due_date"])
    return tard


def assign_true_tardiness(prob, rounds=6):
    """MASTER PROBLEM (true-tardiness): coordinate-descent over bay assignment to
    minimize total ESTIMATED tardiness (1-D cumulative relaxation per bay), with
    preference as a tiny tiebreak. Init from the fit-respecting preference assignment."""
    n_bays = len(prob["bays"])
    f = _feat(prob)
    foot_of = {i: f[i]["foot_area0"] for i in range(len(prob["blocks"]))}
    assign = assign_pref(prob)
    members = [[] for _ in range(n_bays)]
    for b, j in assign.items():
        members[j].append(b)
    est = [_cumulative_tardiness(prob, members[j], j, foot_of) for j in range(n_bays)]
    w3 = prob["weights"]["w3"]
    w1 = prob["weights"]["w1"]
    for _ in range(rounds):
        moved = False
        for b in range(len(prob["blocks"])):
            cur = assign[b]
            prefs = prob["blocks"][b]["bay_preferences"]
            best_j, best_gain = cur, 0.0
            for j in fitting_bays(prob, b) or [cur]:
                if j == cur:
                    continue
                src_new = _cumulative_tardiness(prob, [x for x in members[cur] if x != b], cur, foot_of)
                dst_new = _cumulative_tardiness(prob, members[j] + [b], j, foot_of)
                # delta objective (w1*tardiness + w3*pref); lower is better
                d_tard = (src_new + dst_new) - (est[cur] + est[j])
                d_pref = (prefs[cur] - prefs[j])  # losing pref[cur], gaining pref[j]
                gain = -(w1 * d_tard + w3 * d_pref)
                if gain > best_gain + 1e-6:
                    best_gain, best_j = gain, j
            if best_j != cur:
                members[cur].remove(b)
                members[best_j].append(b)
                est[cur] = _cumulative_tardiness(prob, members[cur], cur, foot_of)
                est[best_j] = _cumulative_tardiness(prob, members[best_j], best_j, foot_of)
                assign[b] = best_j
                moved = True
        if not moved:
            break
    return assign


ASSIGNMENTS = {
    "pref": assign_pref,
    "peakshave_area": lambda p: assign_peak_shave(p, order_by="area", lam=0.0),
    "peakshave_area_softpref": lambda p: assign_peak_shave(p, order_by="area", lam=0.05),
    "peakshave_mand": lambda p: assign_peak_shave(p, order_by="area", interval_mode="mand", lam=0.0),
}

# The three assignment "master problems" GPT asked to benchmark, plus baselines.
MASTERS = {
    "true_tardiness": assign_true_tardiness,
    "minmax_congestion": lambda p: assign_peak_shave(p, order_by="area", interval_mode="mand"),
    "area_overflow": assign_area_overflow,
    "interval_coloring": assign_interval_coloring,
    "random": lambda p: assign_random(p, seed=1),
    "pref": assign_pref,
}
