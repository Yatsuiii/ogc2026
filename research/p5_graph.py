"""
Part 5 -- conflict graph. Are tardy blocks graph hubs?

Conflict edge i~j: same PREFERRED bay AND their zero-tardiness cores
[due-proc, release+proc] (or earliest-presence windows) overlap -> they compete
for the same bay's space-time. Computes degree / betweenness / clustering /
core-number / communities, then correlates each with per-block construction
tardiness (free-EDD construction from pack.py).
"""
import os
import sys

import numpy as np
import pandas as pd
import networkx as nx

from ogc_lib import all_instance_names, load, block_features, mandatory_presence, earliest_presence
import pack, strategies as S  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "network_analysis")
os.makedirs(OUT, exist_ok=True)


def build_graph(prob, use_mand=False):
    n = len(prob["blocks"])
    pref = [int(np.argmax(b["bay_preferences"])) for b in prob["blocks"]]
    iv = []
    for b in prob["blocks"]:
        mp = mandatory_presence(b) if use_mand else earliest_presence(b)
        iv.append(mp if mp else earliest_presence(b))
    G = nx.Graph()
    G.add_nodes_from(range(n))
    for i in range(n):
        ai, bi = iv[i]
        for j in range(i + 1, n):
            if pref[i] != pref[j]:
                continue
            aj, bj = iv[j]
            if ai < bj and aj < bi:  # window overlap, same bay
                G.add_edge(i, j)
    return G


def tardiness_vector(prob):
    pack.set_slot_mode("asap")
    sol, asg = pack.pack(prob, S.order_edd(prob), assign=None)
    r = pack.evaluate(prob, sol)
    tard = {}
    for bid, a in asg.items():
        tard[bid] = max(0, a["exit_time"] - prob["blocks"][bid]["due_date"])
    return tard, r["feasible"]


def main():
    names = sys.argv[1:] or all_instance_names()
    rows = []
    corr_rows = []
    for name in names:
        prob = load(name)
        G = build_graph(prob, use_mand=True)
        deg = dict(G.degree())
        core = nx.core_number(G)
        clust = nx.clustering(G)
        # betweenness can be slow; approximate with k sampling on big graphs
        k = min(len(G), 120)
        btw = nx.betweenness_centrality(G, k=k, seed=1) if len(G) > 0 else {}
        comms = list(nx.algorithms.community.greedy_modularity_communities(G)) if G.number_of_edges() else []
        comm_of = {}
        for ci, cset in enumerate(comms):
            for v in cset:
                comm_of[v] = ci
        tard, feas = tardiness_vector(prob)
        f = [block_features(b, len(prob["bays"])) for b in prob["blocks"]]
        for bid in range(len(prob["blocks"])):
            rows.append({
                "instance": name, "block_id": bid,
                "degree": deg.get(bid, 0), "core": core.get(bid, 0),
                "clustering": clust.get(bid, 0.0), "betweenness": btw.get(bid, 0.0),
                "comm": comm_of.get(bid, -1),
                "slack": f[bid]["slack"], "foot": f[bid]["foot_area0"],
                "proc": f[bid]["proc"], "tard": tard.get(bid, 0),
                "is_tardy": int(tard.get(bid, 0) > 0),
            })
        # per-instance correlation of degree/betweenness with tardiness
        di = pd.DataFrame([r for r in rows if r["instance"] == name])
        if di["tard"].std() > 0:
            corr_rows.append({
                "instance": name, "feasible": feas,
                "n_nodes": G.number_of_nodes(), "n_edges": G.number_of_edges(),
                "mean_degree": np.mean(list(deg.values())) if deg else 0,
                "max_core": max(core.values()) if core else 0,
                "n_comms": len(comms),
                "corr_degree_tard": di["degree"].corr(di["tard"]),
                "corr_btw_tard": di["betweenness"].corr(di["tard"]),
                "corr_core_tard": di["core"].corr(di["tard"]),
                "corr_slack_tard": di["slack"].corr(di["tard"]),
            })
        print(f"done {name}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "conflict_nodes.csv"), index=False)
    cdf = pd.DataFrame(corr_rows)
    cdf["k"] = cdf["instance"].str.split("_").str[1].astype(int)
    cdf = cdf.sort_values("k")
    cdf.to_csv(os.path.join(OUT, "conflict_correlations.csv"), index=False)
    with pd.option_context("display.width", 200, "display.float_format", lambda x: f"{x:.3f}"):
        print(cdf.drop(columns=["k"]).to_string(index=False))
    print("\nMEANS of correlations (tardiness vs metric):")
    for c in ["corr_degree_tard", "corr_btw_tard", "corr_core_tard", "corr_slack_tard"]:
        print(f"  {c}: {cdf[c].mean():.3f}")


if __name__ == "__main__":
    main()
