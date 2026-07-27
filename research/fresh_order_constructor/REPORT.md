# Fresh ordering constructor report

## Mechanism

This is a from-empty construction-order search. It does not read or repair a v110
incumbent. Every state is a complete block permutation decoded by the exact compiled
decoder and checked by the authoritative feasibility checker.

The active population retains the proven six generic seeds. Two schedule-first
relaxations provide rank guides: 10% of mutations move one block halfway toward a
guide rank. The schedule-first solutions do not replace active population members,
because controlled testing showed their cheaper initial scores converge to worse
attractors when mutated directly.

`prob_26` is hard-disabled unless `FRESH_ALLOW_P26=1` is explicitly set.

## Results

All reported objectives are authoritative-checker feasible.

| instance | budget | result | previous decoder record | verdict |
|---|---:|---:|---:|---|
| prob_31 | 52s | **9,667,766** | 10,757,327 | **10.1% better** |
| prob_35 | 45s | **2,810,312** | 2,824,934 | **0.5% better** |
| prob_33 | 52s | >13,042,487 | 10,701,959 | reject for this instance |

The unguided prob_31 control reached 9,876,036 at its 44-second checkpoint before
the command wrapper terminated it. The 10% schedule-guided run completed and improved
that checkpoint by another 208,270.

## Verdict

The mechanism is validated as a selective new basin generator on prob_31 and prob_35,
not as a universal replacement. It should remain isolated until a runtime-observable
gate or keep-best portfolio can cover its known negative case without taking budget
from the existing arms. In particular, it must not run on prob_26.

## v116 integration

The neighborhood is wired into v110's existing decoder arm in
`archive/workspaces/submission_v116_freshorder_work/`. It is enabled only when the decoded legacy
schedule-first ordering is distinct from the six active seeds and costs less than
99% of the best seed. Otherwise the original v110 mutation function is called with
the original RNG stream.

| instance | check | result |
|---|---|---:|
| prob_31 | complete `algorithm(..., 300)` pipeline | **9,533,731** |
| prob_33 | selector smoke | inactive (`seed ratio=1.000`) |

The prob_31 result is checker-feasible and improves v110's recorded 10,845,757 by
1,312,026 (12.1%). The clean root-level artifact is
`archive/artifacts/submission_v116_freshorder.zip`.
