"""OEL Part C: experiments.

  C2  all algorithms on our instance and on 25 random scenarios seeded from the CMS IDs,
      mean with 95 % CI of path cost, nodes expanded, runtime and peak memory
        tier S (short): random start, one stop 8-12 moves away -> all six algorithms (IDS included)
        tier F (full):  depot and 4 random stops -> BFS, UCS, Greedy, A*, weighted A*
                        (DLS/IDS are exponential in depth on 50-60-move tours; see Table B2)
  C3  route visualisation of BFS, Greedy and A* on our instance (pixel map)
  C4  ablation: our heuristic with and without its tunnel component (and two baselines)

Outputs results/oel_c_experiments.json, oel_c_tierS.png, oel_c_tierF.png, oel_c_routes.png,
oel_c_ablation.png.
"""
from __future__ import annotations
import os, sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.world import load_world, STAMP  # noqa: E402
from src.problem import DeliveryProblem, full_problem  # noqa: E402
from src.search import run, bfs, ucs, dls, ids, greedy, astar  # noqa: E402
from src.heuristics import make_heuristic  # noqa: E402
from src.stats import mean_ci, seed_for  # noqa: E402
from src.game import initial_state  # noqa: E402
from src.pixel_map import draw_map  # noqa: E402
from experiments.common import save_json, save_fig, print_table, plt  # noqa: E402

N = 25
METRICS = [("cost", "cost"), ("expanded", "nodes expanded"), ("time_ms", "runtime ms"),
           ("peak_mem_kb", "peak memory KB")]


def short_scenarios(w):
    """Random start and one stop whose BFS depth is 8..12 (so IDS finishes)."""
    rng = np.random.default_rng(seed_for("oel-short", w.inst["instance_id"]))
    free = reachable_pool(w) + [w.start]
    out = []
    while len(out) < N:
        a, b = (free[int(i)] for i in rng.choice(len(free), 2, replace=False))
        d = len(run(bfs, DeliveryProblem(w, a, [b]), measure_memory=False).actions)
        if 8 <= d <= 12:
            out.append((a, [b]))
    return out


def reachable_pool(w):
    """Free cells reachable from the depot (some free cells sit in walled-off pockets),
    excluding the depot and tunnel mouths."""
    seen, stack = {w.start}, [w.start]
    while stack:
        r, c = stack.pop()
        nxt = [(r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)] + ([w.tunnels[(r, c)]] if (r, c) in w.tunnels else [])
        for q in nxt:
            if 0 <= q[0] < w.n and 0 <= q[1] < w.n and w.grid[q] >= 0 and q not in seen:
                seen.add(q); stack.append(q)
    return sorted(c for c in seen if c != w.start and c not in w.tunnels)


def full_scenarios(w):
    """Depot and 4 random reachable stops."""
    rng = np.random.default_rng(seed_for("oel-full", w.inst["instance_id"]))
    pool = reachable_pool(w)
    return [(w.start, [pool[int(i)] for i in rng.choice(len(pool), 4, replace=False)]) for _ in range(N)]


def run_algorithms(p, names):
    h = make_heuristic("tunnel_mst", p)
    out = {}
    for name in names:
        if name == "BFS":
            r = run(bfs, p)
        elif name == "UCS":
            r = run(ucs, p)
        elif name == "DLS":
            depth = len(run(bfs, p, measure_memory=False).actions)
            r = run(dls, p, depth)
        elif name == "IDS":
            r = run(ids, p, max_expansions=2_000_000)
        elif name == "Greedy":
            r = run(greedy, p, h)
        elif name == "A*":
            r = run(astar, p, h)
        elif name == "WA* (w=2)":
            r = run(astar, p, h, 2.0)
        out[name] = r.summary()
    return out


def tier(w, scen, names, label):
    raw = {n: [] for n in names}
    for start, stops in scen:
        res = run_algorithms(DeliveryProblem(w, start, stops), names)
        for n in names:
            raw[n].append(res[n])
    rows = []
    for n in names:
        row = {"tier": label, "algorithm": n, "solved": sum(r["success"] for r in raw[n])}
        for key, lab in METRICS:
            ci = mean_ci([r[key] for r in raw[n] if r["success"]])
            row[lab] = f"{ci['mean']:.1f} ± {ci.get('half', 0):.1f}"
        rows.append(row)
    return rows, raw


def ablation(w):
    rng = np.random.default_rng(seed_for("oel-ablation", w.inst["instance_id"]))
    pool = reachable_pool(w)
    sets = [[pool[int(i)] for i in rng.choice(len(pool), 4, replace=False)] for _ in range(N + 5)]
    rows, raw = [], {}
    for name in ("tunnel_mst", "mst_plain", "nearest", "zero"):
        exp, gap, ms = [], [], []
        for stops in sets:
            p = DeliveryProblem(w, w.start, stops)
            r = run(astar, p, make_heuristic(name, p), measure_memory=False)
            opt = run(ucs, p, measure_memory=False).cost
            exp.append(r.expanded); gap.append(r.cost - opt); ms.append(r.time * 1e3)
        raw[name] = exp
        e, t = mean_ci(exp), mean_ci(ms)
        rows.append({"heuristic": name, "component": {"tunnel_mst": "full (ours)",
                                                      "mst_plain": "without tunnel edges",
                                                      "nearest": "baseline: Manhattan to nearest",
                                                      "zero": "no heuristic (UCS)"}[name],
                     "A* expanded": f"{e['mean']:.0f} ± {e['half']:.0f}", "time ms": f"{t['mean']:.1f} ± {t['half']:.1f}",
                     "suboptimal": f"{sum(g > 1e-9 for g in gap)}/{len(sets)}", "mean cost gap": round(sum(gap) / len(sets), 2)})
    return rows, raw


def routes_figure(w):
    p = full_problem(w)
    h = make_heuristic("tunnel_mst", p)
    res = {"A*": run(astar, p, h, measure_memory=False), "BFS": run(bfs, p, measure_memory=False),
           "Greedy": run(greedy, p, h, measure_memory=False)}
    fig = draw_map(w, initial_state(w), rival=False,
                   title="Routes on instance 6a18af32: A* (gold), BFS (cyan), Greedy (magenta)", stamp=False)
    ax = fig.axes[0]
    from matplotlib import patheffects
    out = [patheffects.withStroke(linewidth=4, foreground="#1b1b1f")]
    for (name, r), col, off in zip(res.items(), ["#ffd60a", "#4cc9f0", "#f72585"], [-0.15, 0, 0.15]):
        cells = [s[0] for s in r.path]
        ax.plot([c + off for _, c in cells], [rr + off for rr, _ in cells], "-", c=col, lw=2.2,
                path_effects=out, label=f"{name}: cost {r.cost:g}, {len(r.actions)} steps, {r.expanded} expanded")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.04), fontsize=7.5, ncol=1)
    save_fig(fig, "oel_c_routes.png")
    return {k: {"cost": r.cost, "steps": len(r.actions), "expanded": r.expanded} for k, r in res.items()}


def bars(rows, label, name):
    fig, axes = plt.subplots(1, 4, figsize=(15, 3.8))
    algs = [r["algorithm"] for r in rows]
    for ax, (_, lab) in zip(axes, METRICS):
        means = [float(r[lab].split(" ± ")[0]) for r in rows]
        halfs = [float(r[lab].split(" ± ")[1]) for r in rows]
        ax.bar(algs, means, yerr=halfs, capsize=3, color="#4a7ab8")
        ax.set_title(lab, fontsize=10); ax.tick_params(axis="x", rotation=40, labelsize=8)
        if lab != "cost":
            ax.set_yscale("log")
    fig.suptitle(f"{label}: mean ± 95% CI over {N} scenarios")
    save_fig(fig, name)


def main():
    print(STAMP)
    w = load_world()
    out = {"instance": w.inst["instance_id"], "n_scenarios": N}

    own = run_algorithms(full_problem(w), ["BFS", "UCS", "Greedy", "A*", "WA* (w=2)"])
    out["own_instance"] = own
    print_table([{"algorithm": k, **v} for k, v in own.items()],
                ["algorithm", "cost", "steps", "expanded", "peak_mem_kb", "time_ms"],
                "Our instance, full tour (DLS/IDS: see Table B2)")

    rows_s, raw_s = tier(w, short_scenarios(w), ["BFS", "UCS", "DLS", "IDS", "Greedy", "A*"], "S (1 stop, 8-12 moves)")
    print_table(rows_s, list(rows_s[0]), f"Table C-S: all algorithms, {N} short random scenarios")
    rows_f, raw_f = tier(w, full_scenarios(w), ["BFS", "UCS", "Greedy", "A*", "WA* (w=2)"], "F (depot + 4 stops)")
    print_table(rows_f, list(rows_f[0]), f"Table C-F: full tours, {N} random scenarios")
    out["tier_short"], out["tier_full"] = rows_s, rows_f
    out["raw_short"], out["raw_full"] = raw_s, raw_f

    out["routes"] = routes_figure(w)
    print("routes figure:", out["routes"])

    abl, raw_a = ablation(w)
    print_table(abl, list(abl[0]), f"Table C-A: ablation, A* on {N + 5} random stop sets")
    out["ablation"] = abl
    save_json("oel_c_experiments.json", out)

    bars(rows_s, "Short scenarios (all six algorithms)", "oel_c_tierS.png")
    bars(rows_f, "Full 4-stop tours", "oel_c_tierF.png")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.boxplot(list(raw_a.values()), tick_labels=list(raw_a))
    ax.set_ylabel("A* nodes expanded"); ax.set_title("Ablation: heuristic components")
    save_fig(fig, "oel_c_ablation.png")


if __name__ == "__main__":
    main()
