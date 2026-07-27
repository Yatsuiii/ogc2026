#!/bin/bash
# Breadth suite for the exact tardy-clearing mechanism (RICH_TARDY) over the
# P2-analog instances (small positive Z1 at 300s). Sequential to keep each
# CP-SAT solve uncontended. prob_14's incumbent is cached from the forensic run.
cd /home/Yatsuiii/ogc2026
for spec in instances/prob_14 instances/prob_9 instances/prob_20 \
            instances2/prob_22 instances2/prob_29; do
  name=$(basename "$spec")
  echo "=== $name $(date -u +%H:%M:%S) ===" >> dev/tardy_suite.log
  RICH_TARDY=1 RICH_CAP=8 python3 dev/rich_probe.py "dev/$spec.json" 300 600 \
    >> dev/tardy_suite.log 2>&1
done
echo "=== SUITE DONE $(date -u +%H:%M:%S) ===" >> dev/tardy_suite.log
