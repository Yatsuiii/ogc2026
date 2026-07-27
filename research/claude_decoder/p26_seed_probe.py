"""Test whether the fast decoder can inherit prob_26's proven access basin.

The access solution is used only to derive insertion orders. The decoder still
rebuilds every placement from empty, so a good result demonstrates that the
ordering representation can reach the basin rather than merely replaying it.
"""

from __future__ import annotations

import json
import os

from decoder import OrderDecoder, load_instance


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ACCESS_SOL = os.path.join(ROOT, "research", "claude_v107", "arm_prob_26.json")
DECODER_SOL = os.path.join(HERE, "best_settled_prob_26.json")


def _entry_order(sol: dict) -> list[int]:
    order: list[int] = []
    for _time, events in sorted(sol["operations"].items(), key=lambda item: int(item[0])):
        order.extend(event["block_id"] for event in events if event["type"] == "ENTRY")
    return order


def _assignment_rows(sol: dict) -> dict[int, dict]:
    rows: dict[int, dict] = {}
    for time_key, events in sol["operations"].items():
        for event in events:
            if event["type"] == "ENTRY":
                rows[event["block_id"]] = {**event, "entry": int(time_key)}
            elif event["type"] == "EXIT" and event["block_id"] in rows:
                rows[event["block_id"]]["exit"] = int(time_key)
    return rows


def _orders(prob: dict, sol: dict) -> dict[str, list[int]]:
    rows = _assignment_rows(sol)
    blocks = prob["blocks"]
    raw = _entry_order(sol)
    return {
        "event_order": raw,
        "entry_due": sorted(raw, key=lambda b: (
            rows[b]["entry"], blocks[b]["due_date"], b)),
        "entry_slack": sorted(raw, key=lambda b: (
            rows[b]["entry"],
            blocks[b]["due_date"] - blocks[b]["release_time"]
            - blocks[b]["processing_time"], b)),
        "exit_entry": sorted(raw, key=lambda b: (
            rows[b].get("exit", 10**9), rows[b]["entry"], b)),
        "bay_entry": sorted(raw, key=lambda b: (
            rows[b]["bay_id"], rows[b]["entry"], blocks[b]["due_date"], b)),
        "due_access_bay": sorted(raw, key=lambda b: (
            blocks[b]["due_date"], rows[b]["bay_id"], rows[b]["entry"], b)),
    }


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main() -> None:
    prob = load_instance("prob_26")
    decoder = OrderDecoder(prob)
    seen: set[tuple[int, ...]] = set()
    for source, path in (("access", ACCESS_SOL), ("decoder", DECODER_SOL)):
        sol = _load(path)
        for label, order in _orders(prob, sol).items():
            key = tuple(order)
            if key in seen:
                continue
            seen.add(key)
            state, _ckpts, cost, placed, _env = decoder.decode(order)
            _rebuilt, rc = decoder.check(state)
            print(f"{source}:{label:<14} placed={placed:>3}/{decoder.n} "
                  f"internal={cost:>14,.0f} checker={rc['objective']:>14,.0f} "
                  f"Z1={rc['obj1']:>5.0f} feasible={rc['feasible']}")


if __name__ == "__main__":
    main()
