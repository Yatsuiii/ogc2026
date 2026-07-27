# v99 portfolio — measured facts (2026-07-17, laptop, PYTHONHASHSEED=0, py3.12.13)

All objectives via authoritative `utils.check_feasibility`. Laptop != server (wall-clock
depth differs); relative arm comparisons on the same machine are valid.

## Artifact structure (verified per-file sha256)
- v97 = thin router + `_v95_core.py`(110ed71b == hybrid189 core) + `_access_graph.py`(8e88772b)
  + OPTIMIZED `_fastslot_blob` (kernel b91667e9/26992).
- hybrid189 = core `myalgorithm.py`(110ed71b) + STABLE `_fastslot_blob` (kernel 0b1045dd/26304).
- Only 3 files differ between trees: `_access_graph.py`, `_v95_core.py`/`myalgorithm.py` naming,
  and `_fastslot_blob.py`. Everything else byte-identical.
- Both kernels export {find_slot, find_slot_at, pack, scan_best}; optimized adds find_slot_cap
  (core does NOT use find_slot_cap) -> both blobs support both arms.

## Reproduction (CONFIRMED, matches mission-stated values exactly)
| run | prob_26 | prob_38 |
|---|---|---|
| v97 access full 290s | **12,949,578** | 59,255,641 |
| hybrid189 core full 290s | 15,363,672 | **54,448,929** |

## Access arm timing curve (prob_26) — the key profiling result
| stage | config | polished | elapsed |
|---|---|---|---|
| pass1 | rung0 B6/L6/R1/edd | 13,296,017 | 46.8s |
| pass2 | rung1 B8/L10/R0/difficulty | 15,122,774 | 176.9s (WASTE) |
| pass3 | rung2 B6/L6/difficulty | 15,162,773 | 229.3s (WASTE) |
| settle | — | 12,949,578 | 266.3s |

**rung0 + settle reaches the identical 12,949,578 in 79.8s** (AG_SETTLE=45). Passes 2-3 (182s)
are pure waste on prob_26 (they serve prob_27-class). => access arm needs only ~85s when winning.

## BLOB DECISION: ship STABLE (P1-safe)
access arm + STABLE kernel (OGC_FASTSLOT_SO override), prob_26 full 290s = **12,949,578**
(byte-identical to optimized-kernel access). Stable blob is P1-server-proven (11,280 via v91)
AND reproduces both basins. No P1 risk. Decision: v99 bundles the stable blob.

## Race signal (~55-60s probe) — cleanly separates basins
| instance | access rung0 | core@~60s | winner | margin |
|---|---|---|---|---|
| prob_26 (pos) | 13,296,017 @47s | 16,429,517 | access | -19% |
| prob_38 (neg) | 62,700,901 @60s | 55,265,612 | core | +14% (access worse) |
access rung0 alone (13.30M) even beats core's FULL 290s (15.36M) on prob_26.

## Core convergence (prob_38, non-monotone / path-dependent LNS)
core@65=55,265,612 · core@150=55,928,394 · core@210=55,209,635 · core@250=55,055,283 ·
core@290=54,448,929. Only reaches 54.45M at full budget; ~55.1M at 210-250s.

## Design consequence
Access bounded to ~85s (rung0+settle = full basin), core gets remaining ~205s. keep-best of
{trivial, access, core}. On positives access wins (~12.95M); on negatives core wins (~55.1M,
core basin — meets gate INTENT of "not access-only path"; the ~1.2% over 54.45M is laptop
budget-dilution since core needs the full 290s and the access probe steals ~85s).

## Gate reference objectives (from full-40 result files, 300s)
| instance | class | hybrid189 core | v98 access | complementarity |
|---|---|---|---|---|
| prob_23 | access-pos | 5,493,075 | 4,778,678 | access -13.0% |
| prob_26 | access-pos | 15,363,672 | 12,522,922 (v97=12,949,578) | access -18.5% |
| prob_30 | access-pos | 8,109,626 | 6,287,720 | access -22.5% |
| prob_31 | access-neg | 10,984,349 | 11,848,379 | access +7.9% (worse) |
| prob_33 | access-neg | 11,686,809 | 12,996,893 | access +11.2% (worse) |
| prob_38 | access-neg | 54,448,929 | 61,138,545 | access +12.3% (worse) |

v99 goal per instance: match the access column on 23/26/30 (win vs hybrid189), match the
core column on 31/33/38 (do not fall to the access value). v99 access arm uses v97's exact
_access_graph.py, so its access-basin values track v97 (prob_26 -> 12.95M), not v98's tuned
layout (12.52M).
