#!/bin/bash
# Receives one space-delimited line "name budget [rebuild_min]" as $1; splits and runs.
set -- $1
name=$1; budget=$2; rmin=${3:-0}
OGC_REBUILD_MIN="$rmin" python \
  /home/Yatsuiii/ogc2026/research/run_one.py "$name" "$budget"
