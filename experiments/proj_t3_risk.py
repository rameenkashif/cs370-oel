"""Project Task 3: delivery risk with a Bayesian network.

  T3-1  network graph + every CPT, estimated by counting over cfg.bn_samples simulator runs
  T3-2  exact inference (pgmpy variable elimination): >= 3 queries, one showing explaining away
  T3-3  our rejection sampling vs exact, with 1,000 and 100,000 samples
  T3-4  risk-aware costs c * (1 + lambda * P(delay)): risk map and one route that changes
Outputs results/proj_t3_risk.json, proj_t3_network.png, proj_t3_riskmap.png, proj_t3_route_change.png
"""
from __future__ import annotations
import itertools, os, random, sys, time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.world import STAMP  # noqa: E402
from src.project.config import load_project, ZONES, zone_of  # noqa: E402
from src.project.risk import RiskModel  # noqa: E402
from src.project.api import Planner, risk_cost_map  # noqa: E402
from src.game import initial_state  # noqa: E402
from src.pixel_map import draw_map  # noqa: E402
from src.stats import seed_for  # noqa: E402
from experiments.common import save_json, save_fig, print_table, plt  # noqa: E402


def queries(rm):
    """The questions we answer (>= 3, one explaining away)."""
    vc = next((n for n in rm.parents if n not in ("Weather", "RushHour", "Zone", "Congestion", "Delay")), None)
    bad = rm.states[vc][1] if vc else None
    q = [
        ("Q1 P(delay | rain, rush hour)", "Delay", "yes", {"Weather": "rain", "RushHour": "yes"}),
        ("Q2 P(delay | NE zone (east corridor), rush hour)", "Delay", "yes", {"Zone": "NE", "RushHour": "yes"}),
        ("Q3 P(congestion high | delay observed, NE zone)", "Congestion", "high", {"Delay": "yes", "Zone": "NE"}),
    ]
    if vc:
        q += [(f"Q4a P({vc}={bad})  (prior)", vc, bad, {}),
              (f"Q4b P({vc}={bad} | delay)", vc, bad, {"Delay": "yes"}),
              (f"Q4c P({vc}={bad} | delay, congestion high)  <- explaining away", vc, bad,
               {"Delay": "yes", "Congestion": "high"})]
    return q


def draw_network(rm):
    pos = {"Weather": (0.1, 0.85), "RushHour": (0.45, 0.85), "Zone": (0.8, 0.85),
           "Congestion": (0.45, 0.5), "Delay": (0.45, 0.12)}
    extras = [n for n in rm.parents if n not in pos]
    for i, n in enumerate(extras):
        pos[n] = (0.08 + 0.74 * i, 0.42) if len(extras) <= 2 else (0.1 + 0.25 * i, 0.4)
    fig, ax = plt.subplots(figsize=(7.5, 5))
    for node, pa in rm.parents.items():
        for p in pa:
            (x1, y1), (x2, y2) = pos[p], pos[node]
            ax.annotate("", xy=(x2, y2 + 0.05), xytext=(x1, y1 - 0.05),
                        arrowprops=dict(arrowstyle="-|>", color="#333", lw=1.4, shrinkA=8, shrinkB=8))
    for node, (x, y) in pos.items():
        col = "#f7e26b" if node == "Delay" else "#b7dd9a" if node in extras else "#cfe3f7"
        ax.text(x, y, node + "\n" + "/".join(rm.states[node]), ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.5", fc=col, ec="#333"))
    ax.set_xlim(-0.1, 1.0); ax.set_ylim(0, 1); ax.axis("off")
    ax.set_title("Bayesian network (green = the instance's two extra causes)")
    save_fig(fig, "proj_t3_network.png")


def cpt_tables(rm):
    out = {}
    for node, pa in rm.parents.items():
        rows = []
        for combo, dist in rm.cpts[node].items():
            r = {p: v for p, v in zip(pa, combo)}
            r.update({f"P({node}={x})": round(px, 3) for x, px in dist.items()})
            rows.append(r)
        out[node] = rows
    return out


def route_change(w, cfg, rm):
    """Among all legs between the depot and the addresses, the one where risk-aware costs change
    the route the most (largest drop in risk-weighted cost), at rush hour in the rain."""
    pmap = rm.risk_map(True, "rain")
    plain, risky = Planner(w), Planner(w, risk_cost_map(w, pmap, cfg.risk_lambda))
    names = {w.start: "depot", **{a: f"S{i + 1}" for i, a in enumerate(cfg.addresses)}}
    best = None
    for a, b in itertools.permutations(names, 2):
        p1, p2 = plain.plan(a, [b]), risky.plan(a, [b])
        if not (p1["ok"] and p2["ok"]) or p1["cells"] == p2["cells"]:
            continue
        saving = risky.path_cost(p1["cells"]) - risky.path_cost(p2["cells"])
        if best is None or saving > best[0]:
            best = (saving, a, b, p1, p2)
    if best is None:
        return None
    saving, a, b, p1, p2 = best
    fig = draw_map(w, initial_state(w), route=p1["cells"], plan=p2["cells"], rival=False, stamp=False,
                   title=f"{names[a]} -> {names[b]}, rush hour + rain: plain (yellow) vs risk-aware (red)")
    save_fig(fig, "proj_t3_route_change.png")
    zones = lambda cells: sorted({zone_of(c, w.n) for c in cells})
    info = lambda cells: {"plain_cost": plain.path_cost(cells), "risk_cost": round(risky.path_cost(cells), 1),
                          "zones": zones(cells), "steps": len(cells) - 1}
    return {"from": names[a], "to": names[b], "condition": "rush hour, rain",
            "plain_route": info(p1["cells"]), "risk_aware_route": info(p2["cells"]),
            "risk_cost_saved": round(saving, 1)}


def main():
    print(STAMP)
    w, cfg = load_project()
    t0 = time.perf_counter()
    rm = RiskModel(w, cfg)
    fit_s = time.perf_counter() - t0
    print(f"{len(rm.records)} simulator runs, CPTs estimated by counting in {fit_s:.1f}s")
    out = {"samples": len(rm.records), "lambda": cfg.risk_lambda, "extra_causes": cfg.bn_extra_causes,
           "structure": rm.parents, "states": rm.states}
    draw_network(rm)
    out["cpts"] = cpt_tables(rm)
    for node, rows in out["cpts"].items():
        if len(rows) <= 12:
            print_table(rows, list(rows[0]), f"CPT {node}")
        else:
            print(f"\nCPT {node}: {len(rows)} rows (see JSON)")

    qrows = []
    rng = np.random.default_rng(seed_for("rejection", w.inst["instance_id"]))
    for label, var, val, ev in queries(rm):
        exact = rm.exact(var, val, ev)
        row = {"query": label, "exact": round(exact, 4)}
        for n in (1_000, 100_000):
            t = time.perf_counter()
            est, acc = rm.rejection(var, val, ev, n, rng)
            row[f"RS {n:,} est"] = round(est, 4)
            row[f"RS {n:,} accepted"] = acc
            row[f"RS {n:,} |err|"] = round(abs(est - exact), 4)
            row[f"RS {n:,} s"] = round(time.perf_counter() - t, 2)
        qrows.append(row)
    print_table(qrows, ["query", "exact", "RS 1,000 est", "RS 1,000 accepted", "RS 1,000 |err|",
                        "RS 100,000 est", "RS 100,000 accepted", "RS 100,000 |err|"],
                "Table T3-2/3: exact inference vs our rejection sampling")
    out["queries"] = qrows

    zrows = []
    for rush, weather in itertools.product((False, True), ("clear", "rain", "storm")):
        r = {"rush hour": rush, "weather": weather}
        r.update({z: round(rm.p_delay_zone(z, rush, weather), 3) for z in ZONES})
        zrows.append(r)
    print_table(zrows, list(zrows[0]), "Table T3-4: P(delay) per zone (used for risk-aware costs)")
    out["zone_risk"] = zrows

    fig, axes = plt.subplots(1, 2, figsize=(11, 5))
    for ax, (rush, weather) in zip(axes, ((False, "clear"), (True, "rain"))):
        im = ax.imshow(np.where(w.grid >= 0, rm.risk_map(rush, weather), np.nan), cmap="YlOrRd", vmin=0, vmax=1)
        ax.set_title(f"P(delay): {'rush hour' if rush else 'off-peak'}, {weather}")
        for i, a in enumerate(cfg.addresses):
            ax.text(a[1], a[0], f"S{i + 1}", fontsize=6, ha="center", va="center")
    fig.colorbar(im, ax=axes, shrink=0.8, label="P(delay)")
    save_fig(fig, "proj_t3_riskmap.png")

    out["route_change"] = route_change(w, cfg, rm)
    print("\nRoute change example:", out["route_change"])
    save_json("proj_t3_risk.json", out)


if __name__ == "__main__":
    main()
