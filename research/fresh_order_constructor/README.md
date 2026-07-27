# Fresh ordering constructor

This experiment searches complete construction orderings and always decodes from
an empty yard. It does not consume, mutate, or repair a v110 incumbent.

The active population uses the proven EDD/release/slack/workload and perturbed-EDD
seeds. Historical and area-corrected schedule-first relaxations are evaluated and
then used as rank guides for bounded mutations. This preserves the strong EDD basin
while injecting schedule-first information incrementally. All candidates remain
complete construction orderings decoded from an empty yard.

`prob_26` is hard-disabled by default because it is the hidden-P2/access proxy and
the ordering decoder is a measured loss there. Diagnostic runs require an explicit
`FRESH_ALLOW_P26=1` override.

```bash
PYTHONHASHSEED=0 python3 research/fresh_order_constructor/search.py prob_31 120 1
```

Set `FRESH_GUIDE_RATE=0` for the unguided control. The measured default is `0.10`.
