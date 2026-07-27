#!/usr/bin/env bash
# Forward (frac=0) construct + settle for one instance. Byproduct-characterization
# harness: isolates "from-empty forward seed + v102 settle engine" with NO reservation.
# usage: fwd_settle.sh <prob_name> <pos_cap> <settle_budget>
set -e
cd "$(dirname "$0")"
NAME="$1"; POS="${2:-12}"; BUD="${3:-180}"
INST="../../dev/instances2/${NAME}.json"
SEED="fwdseed_${NAME}.json"
python3 -u run.py "$INST" --frac 0.0 --pos-cap "$POS" --out "$SEED"
python3 -u settle_run.py "$INST" "$SEED" "$BUD"
