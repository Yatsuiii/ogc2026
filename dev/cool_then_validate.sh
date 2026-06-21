#!/usr/bin/env bash
# Wait for the CPU to cool (heat-soaked from back-to-back benches), THEN run the
# full best-seen validation. Idle sleeps let the laptop dissipate heat; we probe
# periodically and only launch once throughput recovers, so the validation numbers
# are throttle-clean. Self-sequencing + detached: survives task kills.
set -u
cd "$(dirname "$0")"

python3 - <<'PY'
import time
def probe():
    t = time.monotonic(); x = 0
    for _ in range(30_000_000): x += _
    return time.monotonic() - t
print("[cool-wait] starting; current probe:", f"{probe():.3f}s", flush=True)
deadline = time.monotonic() + 2700   # 45 min cap, then launch anyway
while time.monotonic() < deadline:
    time.sleep(150)                  # idle -> cool (no CPU load)
    p = probe()
    print(f"[cool-wait] probe={p:.3f}s", flush=True)
    if p < 1.05:
        print("[cool-wait] COOL -- launching validation", flush=True)
        break
else:
    print("[cool-wait] cap hit -- launching anyway", flush=True)
PY

exec python3 validate_evolved.py
