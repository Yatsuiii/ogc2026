"""
Validation harness for the incremental single-block feasibility checker.

Goal: prove that a SCOPED feasibility check (calling utils' own check_entry /
check_exit / check_collisions on only the temporally-overlapping blocks) gives
the SAME verdict as full check_feasibility -- and crucially NEVER says "feasible"
when the truth is "infeasible" (a false-feasible would mean we submit a broken
solution).

We also measure speed (scoped vs full) and the false-infeasible rate (lost
opportunities from being conservative).
"""
import sys, json, time, random
sys.path.insert(0, '/home/Yatsuiii/ogc2026/submission')
import myalgorithm as ma
import baseline_greedy as bg
from utils import Bay, Block, check_entry, check_exit, check_collisions, check_feasibility
import io, contextlib


def _blk(prob, bid, a):
    return Block(block_id=bid, block_data=prob['blocks'][bid],
                 x=int(round(a['x'])), y=int(round(a['y'])),
                 orient_idx=a['orient_idx'])


def incr_feasible_insert(prob, bays, assignments, Xbid, Xa):
    """
    assignments: current state WITHOUT Xbid (dict bid->assignment).
    Xa: candidate assignment for Xbid (keys: bay_id,x,y,orient_idx,entry,exit).
    Returns True iff inserting Xbid keeps the full solution feasible.
    Conservative superset of Stage 5's checks -> never false-feasible.
    """
    bd = prob['blocks'][Xbid]
    eX, xX, jX = Xa['entry'], Xa['exit'], Xa['bay_id']
    # Stage 1 local
    if eX < bd['release_time'] - 1e-6: return False
    if xX - eX < bd['processing_time'] - 1e-6: return False
    if not (0 <= jX < len(bays)): return False
    if not (0 <= Xa['orient_idx'] < len(bd['shape'])): return False

    bay = bays[jX]
    X = _blk(prob, Xbid, Xa)
    # Boundary
    if not bay.contains_block(X):
        return False

    # Gather blocks in same bay (with their intervals)
    same_bay = [(bid, a) for bid, a in assignments.items() if a['bay_id'] == jX]

    # X's own ENTRY: present = blocks already there at eX (entry_Y <= eX < exit_Y).
    # Inclusive of entry_Y == eX (conservative).
    present_entry = [_blk(prob, bid, a) for bid, a in same_bay
                     if a['entry'] <= eX and a['exit'] > eX]
    if check_entry(bay, present_entry, X, fast=True):
        return False

    # X's own EXIT: present = blocks there at xX (entry_Y < xX < exit_Y),
    # inclusive of exit_Y == xX (conservative).
    present_exit = [_blk(prob, bid, a) for bid, a in same_bay
                    if a['entry'] < xX and a['exit'] >= xX]
    if check_exit(bay, present_exit, X, fast=True):
        return False

    # X obstructs Y entering while X present: entry_X <= entry_Y < exit_X
    # X obstructs Y exiting while X present: entry_X < exit_Y <= exit_X
    # X spatial collision with Y overlapping [eX,xX): entry_Y < xX and eX < exit_Y
    for bid, a in same_bay:
        eY, xY = a['entry'], a['exit']
        Y = _blk(prob, bid, a)
        # spatial overlap (half-open)
        if eY < xX and eX < xY:
            if check_collisions(bay, [X, Y]):
                return False
        # X obstructs Y's entry
        if eX <= eY < xX:
            if check_entry(bay, [X], Y, fast=True):
                return False
        # same-time entry: also ensure Y doesn't obstruct X (order-independent safety)
        if eY == eX:
            if check_entry(bay, [Y], X, fast=True):
                return False
        # X obstructs Y's exit
        if eX < xY <= xX:
            if check_exit(bay, [X], Y, fast=True):
                return False
    return True


def run(inst, base_budget, n_moves=400, seed=0):
    rng = random.Random(seed)
    prob = json.load(open(f'/home/Yatsuiii/ogc2026/dev/instances/{inst}'))
    with contextlib.redirect_stdout(io.StringIO()):
        sol = bg.greedyalgorithm(prob, base_budget)
    r0 = check_feasibility(prob, sol)
    assert r0['feasible'], "baseline infeasible?!"
    blocks_data = prob['blocks']
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob['bays'])]
    bw = ma._bay_weights(prob['bays'])
    w1, w2, w3 = (prob['weights'][k] for k in ('w1', 'w2', 'w3'))

    base_assign, _, _, _ = ma._parse_solution(prob, sol)
    n_blocks = len(blocks_data)

    agree_T = agree_F = false_feasible = false_infeasible = 0
    t_incr = t_full = 0.0
    moves = 0

    for _ in range(n_moves):
        Xbid = rng.randrange(n_blocks)
        # state without X
        assignments = {b: dict(a) for b, a in base_assign.items() if b != Xbid}
        # candidate placement: mix of heuristic (likely feasible) and random (likely not)
        if rng.random() < 0.5:
            # heuristic earlier placement via _try_place_block
            a2, bp2, bs2, bl2 = ma._parse_solution(prob, sol)
            ma._remove_block(Xbid, a2, bp2, bs2, bl2, blocks_data)
            new = ma._try_place_block(Xbid, prob, bays, bp2, bs2, bl2, bw, w1, w2, w3)
            if new is None:
                continue
            Xa = new
        else:
            # random stress placement (often infeasible)
            bd = blocks_data[Xbid]
            jX = rng.randrange(len(bays))
            oi = rng.randrange(len(bd['shape']))
            bb = bg._block_bbox(bd, oi)
            bw_, bh_ = bb[2]-bb[0], bb[3]-bb[1]
            if bw_ > bays[jX].width or bh_ > bays[jX].height:
                continue
            px = rng.randint(0, max(0, int(bays[jX].width - bw_)))
            py = rng.randint(0, max(0, int(bays[jX].height - bh_)))
            eX = rng.randint(bd['release_time'], bd['release_time'] + 5)
            xX = eX + bd['processing_time'] + rng.randint(0, 3)
            Xa = {'block_id': Xbid, 'bay_id': jX, 'x': px, 'y': py,
                  'orient_idx': oi, 'entry': eX, 'exit': xX}

        # incremental verdict
        t0 = time.perf_counter()
        incr = incr_feasible_insert(prob, bays, assignments, Xbid, Xa)
        t_incr += time.perf_counter() - t0

        # full verdict: build full modified solution
        assignments[Xbid] = dict(Xa); assignments[Xbid]['block_id'] = Xbid
        full_sol = {'operations': ma._build_operations(assignments)}
        t0 = time.perf_counter()
        rf = check_feasibility(prob, full_sol)
        t_full += time.perf_counter() - t0
        full = rf['feasible']

        moves += 1
        if incr and full: agree_T += 1
        elif (not incr) and (not full): agree_F += 1
        elif incr and (not full):
            false_feasible += 1
            if false_feasible <= 3:
                print(f'  !!! FALSE-FEASIBLE bid={Xbid} stage={rf["stage"]} Xa={ {k:Xa[k] for k in ("bay_id","x","y","orient_idx","entry","exit")} }')
                for v in rf['violations'][:2]:
                    print(f'        {v}')
        else:
            false_infeasible += 1

    print(f'{inst:13s} moves={moves:4d}  agreeT={agree_T:4d} agreeF={agree_F:4d}  '
          f'FALSE_FEAS={false_feasible}  false_infeas={false_infeasible}  '
          f'| incr={1000*t_incr/max(moves,1):.2f}ms full={1000*t_full/max(moves,1):.2f}ms  '
          f'speedup={t_full/max(t_incr,1e-9):.0f}x')
    return false_feasible


if __name__ == '__main__':
    total_ff = 0
    for inst, bb in [('prob_4.json', 30), ('prob_11.json', 50), ('prob_2.json', 20), ('prob_17.json', 50)]:
        total_ff += run(inst, bb, n_moves=300)
    print(f'\nTOTAL FALSE-FEASIBLE across all = {total_ff}  (MUST be 0 to be safe)')
