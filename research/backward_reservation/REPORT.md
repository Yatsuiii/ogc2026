# Backward-reservation constructor -- research report (2026-07-19)

Target cell: **hidden P4**, primary local proxy **prob_32** (v102 = 4,438,944;
Z1=1153, Z2=639, Z3=988). Witnesses prob_34, prob_37.

## Hypothesis under test

The shipped pipeline places almost everything at its EARLIEST feasible slot. On
dense, tardiness-dominated instances (prob_32 class: w1=3333 >> w2=5, w3=600, so
Z1 is ~87% of the objective) the hope was that reserving space-time for a
critical subset FIRST -- placing them at their LATEST on-time slot -- would stop
easy blocks from consuming the crane corridors those critical blocks need, and
so cut tardiness. Fixed-layout retiming can't change geometry; a from-empty
bidirectional constructor can jointly choose geometry and timing.

## What was built (`construct.py`)

A genuinely from-empty constructor (never reads any v102 assignment/timing/
position/objective):

1. **Criticality ranking** (`rank_blocks`): z-scored blend of negative slack
   (dominant), footprint area, layer count (crane sweep demand), workload, and
   preference concentration.
2. **Real latest-feasible-slot search** (`find_latest_slot`): the time-reversed
   twin of the baseline's earliest search. It probes integer entries largest-
   first in `[release, due-proc]` and returns the LATEST that is fully feasible
   under the authoritative `check_entry`/`check_exit`/`check_collisions`. This is
   a real backward search, NOT an earliest-slot call with a flipped score.
3. **Backward reservation pass**: the top `frac` critical blocks, processed by
   descending due date, each placed at its latest on-time slot over all
   bays/orientations and up to `pos_cap` spatial candidates. Falls back to
   earliest-feasible (least tardy) only if no on-time slot exists anywhere.
4. **Forward fill**: remaining blocks by EDD, earliest feasible slot, baseline
   placement score.
5. Fractions swept: 0% (pure-forward control), 20%, 35%, 50%.

### Correctness note (the one real bug, fixed by design)

Out-of-time-order insertion (reserve late blocks first, then insert earlier-
entering blocks) can retroactively break an already-placed block's crane
entry/exit -- a violation the incremental new-vs-existing checks never see. The
first smoke test produced Stage-2/Stage-3 infeasible solutions from exactly this.
Rather than bolt on a post-hoc repair loop (what the baseline does), the fix
makes every placement feasibility-preserving: `_placement_feasible` checks BOTH
directions (own crane path AND the induced obstruction on every already-placed
block whose entry/exit falls inside the new block's interval), plus Stage-5
simultaneous-entry/exit ordering. Every fraction is then feasible by
construction, verified by the authoritative `check_feasibility`.

## Results on prob_32 (pos_cap=12, tie=latest; settle = v102 monotone engine, 180s)

| variant                 | raw obj     | raw Z1 | reserved on-time | settled obj   | settled Z1 | vs v102  |
|-------------------------|-------------|--------|------------------|---------------|------------|----------|
| **frac=0 (forward)**    | 23,971,949  | 6843   | --               | **4,028,426** | 922        | **-9.25%** |
| frac=0.20               | 30,886,384  | 8788   | 40/40 (100%)     | (not settled) | --         | --       |
| frac=0.35               | 28,773,106  | 8172   | 65/70 (92.9%)    | 4,595,924     | 1048       | +3.54%   |
| frac=0.50               | 25,570,528  | 7001   | 82/100 (82.0%)   | 5,393,827     | 1119       | +21.51%  |

(The RAW objective is dominated by forward-placer strength: frac=0 is Z1=3088 at
pos_cap=20 vs Z1=6843 at pos_cap=12. All reservation-vs-control comparisons here
hold pos_cap fixed, so the effect measured is the reservation mechanism, not
packing width.)

## Verdict: backward reservation FAILS. Axis closed.

Reservation is **monotonically worse than the pure-forward control at every
fraction, both raw and after settle** (settled 4.03M -> 4.60M -> 5.39M as frac
rises). The promotion gate (>=15% improvement on prob_32) is not just missed, it
is the wrong sign. Because prob_32 did not improve, the witness gate (prob_34/
prob_37 for the mechanism) was correctly never opened.

### Which of the three suspected causes?

- **Latest-slot feasibility: NOT the cause.** The backward search works; reserved
  blocks are placed on-time at 82-100% rates. The primitive is sound.
- **Reservation selection: NOT the primary cause.** Tightest-slack-first
  selection reserves the right (most-critical) blocks, and they land on-time.
- **Backward/forward interaction: THIS is the cause.** prob_32 is uniformly
  tight (slack 0-7, zero intrinsically-tardy blocks, tiny horizon). There are no
  genuinely-slack "easy" blocks to displace: the complement is just as critical.
  Reserving late corridors for the subset boxes the complement out, and the
  complement absorbs MORE added tardiness than the reservation saves. After
  settle, the committed reservation geometry constrains the engine's
  neighborhood, so it reaches a strictly worse basin than it does from a clean
  forward seed. The premise ("easy blocks steal critical corridors") does not
  hold on this class -- everything is critical.

Per the mission's closing instruction: the failure is understood, so the axis is
closed rather than papered over with more gates.

## Unexpected byproduct (NOT the reservation mechanism)

The frac=0 **forward** control -- a fresh from-empty EDD/earliest constructor
with the feasibility-preserving predicate -- settled with the v102 engine to
**4,028,426 (-9.25% vs v102's 4,438,944)**, Z1=922 < v102's 1153. Independently
re-checked feasible (Stage 5, 200/200 blocks) with the byte-identical
`check_feasibility`.

This is almost certainly **trajectory/basin luck**, not a reservation result:
the reservation seeds (worse raw seeds) settle to strictly worse basins, which
confirms the seed matters, and my forward seed differs from v102's internal
baseline seed, so the LNS lands in a different (here, better) basin -- exactly
the path-dependent-LNS behaviour already documented for this project. Robustness
(prob_32 @300s) and generalization (prob_34, prob_37 forward+settle) are reported
below to judge whether it is a prob_32-only fluke or worth a separate axis. It
does NOT rescue backward reservation.

### Byproduct characterization: does forward+settle generalize? NO.

| instance | forward seed Z1 | settled obj | settled Z1 | v102 ref | delta   |
|----------|-----------------|-------------|------------|----------|---------|
| prob_32  | 6843            | 4,028,426   | 922        | 4,438,944| **-9.25%**  |
| prob_34  | 6252            | 2,172,029   | 423        | 1,603,897| **+35.42%** |
| prob_37  | 16573           | 6,079,187   | 1435       | 4,984,153| **+21.97%** |

- prob_32 forward+settle is **reproducible** (identical 4,028,426 at both 180s
  and 300s -- a converged basin, not wall-clock-depth noise).
- It **does not generalize**: on both witnesses the fresh forward seed settles to
  a strictly WORSE basin than v102's shipped solution (+35%, +22%). 1 win / 2
  losses. This is exactly the path-dependent-LNS/trajectory-roulette behaviour
  already documented for the project: a different seed lands the LNS in a
  different basin, occasionally better (prob_32), usually not. It is NOT a
  shippable mechanism and does not warrant a new axis on its own. If prob_32's
  hidden analogue (P4 is the target) happened to share this basin it would be a
  lucky single-cell gain, but there is no evidence it transfers.

Note: `settle_run.py` initially printed all deltas against prob_32's reference
(4,438,944); the objectives above are correct and the deltas here use each
instance's own reference. The script was fixed to key the reference by instance.

## Files

- `construct.py` -- the constructor (latest/earliest slot search, ranking, beam-ready).
- `run.py` -- fraction-sweep driver (raw objective + Z1/Z2/Z3 + on-time rate).
- `settle_run.py` -- settle a raw seed with the v102 monotone engine (separate process).
- `fwd_settle.sh` -- forward(frac=0)+settle for one instance (byproduct harness).
- `prob_32_r40.json` -- reduced 40-block smoke instance.
