# Controlled bay-0 admission/exchange portfolio: prob_22 final diagnostic

This is the final causally-justified experiment in the prob_22/P3-proxy research
line. It does NOT reopen anything from `research/pref_regret_beam/` (beam
ordering, regret selection, spatial diversity, parent/bay-balanced survivor
selection, singleton anchors — all six rounds there stay closed and untouched).

Files created:
- `research/pref_exchange/pref_exchange.py` — candidate ranking (incoming/outgoing/
  pairs) + trial driver. Reuses `pref_regret_beam.py`'s frozen constructor and
  `anchor_portfolio.py`'s `construct_anchored`/`run_trial` machinery verbatim (an
  exchange pair is just `anchors={incoming: 0, outgoing: 1}`, no new construction
  mechanism was written).

## Motivation

Round 6 (singleton anchors, in `pref_regret_beam/REPORT.md`) showed forcing one
preference-deficit block into bay 0 mostly fails or backfires (8/12 anchors made
the settled result worse), because admission silently competes with bay 0's
EXISTING occupants for capacity/timing rather than freeing any. This round tests
the natural fix: choose the incoming block AND an outgoing victim together, so
admission is causally paired with the capacity it needs, before reconstructing
from empty and settling.

## Candidate generation (from the settled 885,235 solution only, never mutated
## locally — every trial reconstructs from empty)

- **Incoming** (29 candidates): currently bay 1, prefer bay 0, ranked by
  preference gain = `max(bay_preferences) - preference[1]` descending.
- **Outgoing** (51 candidates): currently bay 0, ranked by preference loss if
  moved to bay 1 = `preference[0] - preference[1]` ascending (smallest loss =
  best victim).
- **Pairs**: incoming x outgoing, scored by `net_gain = incoming.gain -
  outgoing.loss` descending, tie-broken by settled-interval temporal overlap
  descending, then workload-difference ascending.

Verified against the task's confirmed examples before running anything: `in=61,
out=17` and `in=55, out=17` both compute to `net_gain=82` exactly, matching the
task's stated theoretical Z3 gains.

**Structural finding**: block 17 has, by a wide margin, the smallest preference
loss (18) of all 51 outgoing candidates, so it dominates every one of the top-20
ranked pairs — every single-exchange trial below has `outgoing=17`. This
foreshadowed the escalation constraint: with all top candidates sharing one
victim, "avoid reusing an incoming or outgoing block" leaves almost no compatible
pairs among the top singles (moot here since no single cleared the escalation
gate anyway).

## Single-exchange results (all 20 top-ranked pairs, 60s construct + 60s settle)

| incoming | outgoing | theoretical gain | final obj | vs 885,235 | Z1 | Z2 | Z3 | moved blocks |
|---|---|---|---|---|---|---|---|---|
| 55 | 17 | 82 | 979,035 | -10.60% | 6 | 2079 | 2232 | 9 |
| 61 | 17 | 82 | 929,231 | -4.97% | 5 | 1922 | 2142 | 13 |
| 33 | 17 | 82 | 939,444 | -6.12% | 6 | 1682 | 2136 | 9 |
| 5 | 17 | 82 | 973,863 | -10.01% | 6 | 1155 | 2226 | 11 |
| 14 | 17 | 82 | 965,829 | -9.10% | 6 | 1677 | 2202 | 11 |
| 67 | 17 | 82 | 1,041,177 | -17.62% | 6 | 1193 | 2394 | 13 |
| 88 | 17 | 82 | **917,266** | **-3.62% (best)** | 2 | 1400 | 2216 | 10 |
| 15 | 17 | 82 | **NO FEASIBLE SOLUTION** | | | | | 0 |
| 24 | 17 | 82 | 1,064,715 | -20.27% | 12 | 3173 | 2238 | 11 |
| 28 | 17 | 82 | 954,030 | -7.77% | 4 | 2366 | 2234 | 10 |
| 98 | 17 | 80 | 954,030 | -7.77% | 4 | 2366 | 2234 | 10 |
| 78 | 17 | 80 | 982,912 | -11.03% | 4 | 1060 | 2316 | 14 |
| 13 | 17 | 74 | 1,010,185 | -14.11% | 9 | 2596 | 2206 | 14 |
| 43 | 17 | 72 | 979,035 | -10.60% | 6 | 2079 | 2232 | 9 |
| 90 | 17 | 72 | 1,102,140 | -24.50% (worst) | 13 | 1337 | 2312 | 12 |
| 32 | 17 | 64 | 935,394 | -5.67% | 2 | 776 | 2266 | 15 |
| 37 | 17 | 64 | 952,507 | -7.60% | 4 | 2925 | 2226 | 11 |
| 99 | 17 | 58 | 958,532 | -8.28% | 6 | 2978 | 2174 | 13 |
| 87 | 17 | 58 | 1,020,651 | -15.30% | 9 | 2618 | 2232 | 10 |
| 73 | 17 | 52 | 984,309 | -11.19% | 8 | 1615 | 2182 | 13 |

## The critical finding: theoretical gain never materializes, and the actual
## direction is uniformly WRONG

**Every single one of the 20 controlled exchanges made the settled objective
WORSE, not better** — from -3.62% (best) to -24.50% (worst), with one (block 15)
not even reaching a feasible complete solution within the frozen rollback budget.
Despite substantial theoretical Z3 gains (52-82), **actual Z3 went UP in every
single trial** (2064 baseline -> 2136-2394 range) — the exact opposite of the
intended effect. Z1 and Z2 mostly worsened too. Every trial moved 9-15 OTHER
blocks to different bays (vs. the reference), confirming forcing BOTH bay
assignments early in the strict-EDD sequence cascades into a substantially
different, and substantially worse, downstream reconstruction.

This is a stronger negative result than round 6's singleton anchors (best
singleton was +1.00%; the best exchange here is -3.62%, i.e. exchanges are WORSE
than doing nothing, and worse than singletons). The hypothesis that "freeing the
scarce resource before admitting the preferred block" would recover the
theoretical gain is **falsified**: forcing TWO commitments simultaneously
compounds the downstream disruption rather than resolving it, because the
theoretical preference-gain calculation only accounts for those two blocks'
immediate preference terms — it does not, and structurally cannot without
re-solving, account for how the entire rest of the schedule reorganizes once two
early EDD-sequence decisions are pinned. The settled 885,235 solution was already
a coherent, mutually-consistent set of bay/timing decisions across ~100 blocks;
substituting any two of them and rebuilding from empty finds a *different* coherent
solution, and every one of the 20 tried is worse overall than the original one,
because the original's Z1/Z2/Z3 balance was not simply "one bad choice away" from
better — it's the byproduct of the whole trajectory.

## Escalation

Best single exchange = **-3.62%** (i.e., it does not improve the objective at
all). This is far short of the >=2% escalation threshold. Per the task's rule, **no
pair or triple combinations were tested** (correctly skipped by the driver).

## Gate verdict

**FAILS.** Overall best = 917,266 (-3.62%, i.e. worse than the 885,235
reference) — nowhere near the 796,024 target, and no single exchange even
improves the baseline, let alone by the required 2%/5%. Per the task's explicit
instruction, **prob_22/P3-proxy research is now closed** in its entirety. No
full-40, integration, C port, randomness, or additional beam-policy experiments
follow.

## Status: CLOSED — prob_22/P3-proxy research line ends here

Summary across the complete prob_22 research arc (`research/pref_regret_beam/`
rounds 1-6 + this round):
- Round 1: plain EDD + beam=60 + bay_sig dedup + pure cost-sort = raw **911,901**
  (-8.3% vs v102's 995,030). This remains the best result found across all seven
  rounds of research.
- Rounds 2-4: regret-based selection (exact and approximate) and spatial/parent/
  bay-balanced diversity engineering all made things worse — closed.
- Round 5: composing the frozen raw constructor with v102's proven settlement
  engine reached 885,235 (-2.9% vs raw), but stalled instantly and never
  approached the gate — closed.
- Round 6: forcing single preference-deficit blocks into their preferred bay
  mostly backfired (best +1.00%) — closed.
- Round 7 (this document): forcing coordinated incoming/outgoing bay-0 exchanges
  made things uniformly WORSE (best -3.62%, i.e. below baseline) — closed, no
  escalation triggered.

**The constructor's ceiling on prob_22 across every mechanism tried remains the
raw, unpolished 911,901** (settled: 885,235, still short of both the 5% and
796,024 gates). No further prob_22-specific mechanism is recommended without
fundamentally different evidence; per the task's instruction, research effort
should move to another cell.
