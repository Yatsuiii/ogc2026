"""
Part 7 + 8 -- ordering x assignment construction grid.

For each instance, construct with each ordering rule (under the strong free-search
bay choice) and with each assignment rule (under EDD order). Records Z1/Z2/Z3.
Reference cell: EDD x free  (== baseline construction). Everything is measured
relative to that. Writes an incremental CSV so progress is visible.
"""
import csv
import os
import time

from ogc_lib import all_instance_names, load
import pack
import strategies as S

OUT = os.path.join(os.path.dirname(__file__), "experiments")
os.makedirs(OUT, exist_ok=True)


def run():
    path = os.path.join(OUT, "construction_grid.csv")
    f = open(path, "w", newline="")
    wr = csv.writer(f)
    wr.writerow(["instance", "kind", "rule", "feasible", "Z1", "Z2", "Z3", "secs"])

    for name in all_instance_names():
        prob = load(name)
        # orderings under free-search assignment
        for oname, ofn in S.ORDERINGS.items():
            t = time.time()
            sol, _ = pack.pack(prob, ofn(prob), assign=None)
            r = pack.evaluate(prob, sol)
            wr.writerow([name, "order", oname, r["feasible"], r.get("obj1"),
                         r.get("obj2"), r.get("obj3"), round(time.time() - t, 2)])
            f.flush()
        # assignments under EDD order
        edd = S.order_edd(prob)
        for aname, afn in S.ASSIGNMENTS.items():
            t = time.time()
            sol, _ = pack.pack(prob, edd, assign=afn(prob))
            r = pack.evaluate(prob, sol)
            wr.writerow([name, "assign", aname, r["feasible"], r.get("obj1"),
                         r.get("obj2"), r.get("obj3"), round(time.time() - t, 2)])
            f.flush()
        print(f"done {name}", flush=True)
    f.close()
    print("WROTE", path)


if __name__ == "__main__":
    run()
