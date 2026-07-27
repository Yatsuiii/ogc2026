# prob_38 winning lineage causal audit

Reference values:

- canonical v110: `55,028,617`
- greedy control after canonical settlement stack: `58,779,518`
- winning discrepancy lineage `{35: 2, 146: 3}` after canonical settlement stack: `54,687,531`
- gain vs v110: `-341,086`
- gain vs settled greedy control: `-4,091,987`

Nearby comparison lineages:

- `{35: 2, 146: 2}` -> `56,721,244` (`+1,692,627` vs v110)
- `{35: 2, 166: 2}` -> `58,182,268` (`+3,153,651` vs v110)
- `{35: 2, 103: 2}` -> `56,601,690` (`+1,573,073` vs v110)

## Decisive actions

Point `35`, block `201`:

- greedy action `0`: bay `1`, `(x=81,y=18)`, orient `6`, entry `7`, exit `30`
- chosen action `2`: bay `1`, `(x=81,y=19)`, orient `6`, entry `7`, exit `30`

Point `146`, block `179`:

- greedy action `0`: bay `2`, `(x=97,y=9)`, orient `1`, entry `47`, exit `74`
- losing action `2`: bay `0`, `(x=55,y=7)`, orient `5`, entry `50`, exit `77`
- winning action `3`: bay `0`, `(x=65,y=9)`, orient `1`, entry `54`, exit `81`

The first discrepancy is a one-cell same-bay perturbation. The second discrepancy is the branch that determines whether the opened basin survives settlement well enough to beat v110.

## Basin-change scale

Versus greedy raw construction, the winning lineage changes:

- `196 / 250` block assignments
- `97` bay assignments
- bay loads from `[47, 98, 105]` to `[43, 101, 106]`

Therefore this is not a local patch. It is a full construction-basin change.

## Why the nearby loser matters

The nearby loser `{35: 2, 146: 2}` is the correct control for causal interpretation because it shares the same first discrepancy and the same broad branch away from greedy.

Facts:

- it also differs from greedy on `196 / 250` blocks
- it also uses bay loads `[43, 101, 106]`
- it still loses to v110 by `1,692,627`

Direct comparison of winner `{35: 2, 146: 3}` vs nearby loser `{35: 2, 146: 2}`:

- only `25 / 250` blocks differ
- only `12` of those `25` differ by bay assignment

So the decisive effect is not whether a new basin is opened. Both lineages already opened one. The decisive effect is which sub-basin is selected by the second coordinated action.

## Separating 25-block cohort

The winner/nearby-loser separating set is:

- `1, 6, 24, 33, 41, 64, 65, 66, 75, 90, 113, 122, 123, 124, 127, 139, 143, 179, 205, 207, 217, 231, 239, 247, 248`

These blocks are not random. Aggregate properties:

- due dates: `55 .. 84`, average `72.28`
- release times: `17 .. 47`, average `39.2`
- processing times: `22 .. 30`, average `26.56`
- average workload: `188.92`
- `19 / 25` have due date `<= 75`
- `17 / 25` have release time `>= 40`
- `12 / 25` have workload `>= 200`

Interpretation:

- this is a medium-late congested cohort
- many members are relatively heavy
- the winner changes how this cohort is distributed across bays and timed through the late-middle schedule window

## Individual separating blocks

Only the fields that differ are shown.

- block `1`: `x 27 vs 11`, `entry 111 vs 112`, `exit 138 vs 139`
- block `6`: `bay 1 vs 2`, `x 55 vs 56`, `y 0 vs 16`, `entry 105 vs 110`, `exit 133 vs 138`
- block `24`: `y 16 vs 14`
- block `33`: `orient 0 vs 3`, `x 58 vs 74`, `y 0 vs 9`
- block `41`: `bay 1 vs 0`, `x 14 vs 17`, `y 0 vs 14`, `orient 2 vs 4`, `entry 99 vs 98`, `exit 127 vs 126`
- block `64`: `x 57 vs 56`
- block `65`: `bay 1 vs 2`, `x 35 vs 107`, `y 9 vs 15`, `orient 4 vs 1`, `entry 86 vs 52`, `exit 111 vs 77`
- block `66`: `bay 2 vs 0`, `x 36 vs 51`, `y 20 vs 7`, `orient 0 vs 4`, `entry 87 vs 109`, `exit 111 vs 133`
- block `75`: `bay 0 vs 2`, `x 28 vs 33`, `y 11 vs 16`, `orient 0 vs 6`, `entry 113 vs 110`, `exit 141 vs 138`
- block `90`: `bay 2 vs 0`, `x 21 vs 27`, `y 1 vs 4`, `orient 3 vs 1`, `entry 104 vs 102`, `exit 127 vs 125`
- block `113`: `bay 0 vs 2`, `x 15 vs 56`, `y 16 vs 0`, `orient 3 vs 5`, `entry 87 vs 110`, `exit 113 vs 136`
- block `122`: `bay 2 vs 1`, `x 33 vs 41`, `y 23 vs 0`, `orient 5 vs 6`, `entry 111 vs 110`, `exit 138 vs 137`
- block `123`: `x 76 vs 74`
- block `124`: `bay 0 vs 2`, `x 13 vs 85`, `y 10 vs 22`, `orient 4 vs 3`, `entry 102 vs 103`, `exit 129 vs 130`
- block `127`: `x 51 vs 61`, `y 11 vs 26`, `orient 4 vs 6`, `entry 107 vs 123`, `exit 134 vs 150`
- block `139`: `x 15 vs 97`, `y 7 vs 0`, `entry 112 vs 115`, `exit 139 vs 142`
- block `143`: `x 58 vs 26`, `entry 109 vs 102`, `exit 136 vs 129`
- block `179`: `x 107 vs 106`
- block `205`: `bay 0 vs 1`, `x 1 vs 20`, `y 7 vs 22`, `orient 4 vs 2`, `entry 98 vs 112`, `exit 126 vs 140`
- block `207`: `bay 2 vs 0`, `x 32 vs 55`, `y 1 vs 7`, `orient 0 vs 6`, `entry 106 vs 108`, `exit 129 vs 131`
- block `217`: `x 42 vs 54`
- block `231`: `x 102 vs 17`, `y 14 vs 16`, `orient 6 vs 7`, `entry 107 vs 104`, `exit 130 vs 127`
- block `239`: `x 97 vs 31`, `y 24 vs 0`, `orient 3 vs 2`, `entry 91 vs 104`, `exit 120 vs 133`
- block `247`: `x 28 vs 108`, `y 0 vs 25`, `orient 1 vs 4`, `entry 104 vs 107`, `exit 134 vs 137`
- block `248`: `bay 2 vs 1`, `x 51 vs 41`, `y 0 vs 10`, `orient 0 vs 3`, `entry 93 vs 86`, `exit 120 vs 113`

## Minimal defensible conclusion

This result does **not** support a broad “placement discrepancy works” claim.

What it supports is narrower:

1. a tiny early perturbation at point `35` can open a different global construction basin;
2. a later non-greedy action at point `146` decides between nearby sub-basins inside that branch;
3. only one observed sub-basin survived canonical settlement well enough to beat v110;
4. the observed win acts through a specific 25-block congested cohort, not through a general global pattern already shown to repeat.

Operational reading:

- this is a narrow lineage artifact on `prob_38`
- not a general mechanism
- not evidence that generic discrepancy branching should continue
- only worth revisiting if a future runtime-cheap trigger can target the same kind of late-middle congested cohort decision without reopening the full failed research line
