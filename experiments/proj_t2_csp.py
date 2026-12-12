"""Project Task 2: fleet scheduling CSP.

  T2-1  the daily instance (parcels_per_day) and the stress test (stress_test_parcels), each solved
        by backtracking (MRV + forward checking) and by min-conflicts: assignments tried, run time,
        success, constraint violations. Min-conflicts is repeated with 5 seeds (mean +- 95 % CI).
  T2-2  sensitivity to the trip budget of constraint (d): where each method works better
  T2-3  the constraint table and the daily schedule (Gantt figure)
Outputs results/proj_t2_csp.json, proj_t2_schedule.png, proj_t2_budget.png
"""
from __future__ import annotations
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.world import STAMP  # noqa: E402
from src.project.config import load_project  # noqa: E402
from src.project.api import Planner  # noqa: E402
from src.project.parcels import generate_parcels  # noqa: E402
from src.project.tours import TourCost  # noqa: E402
from src.project.csp import FleetCSP  # noqa: E402
from src.stats import mean_ci  # noqa: E402
from experiments.common import save_json, save_fig, print_table, plt  # noqa: E402

CONSTRAINTS = [
    {"id": "a", "name": "time window", "scope": "parcel", "rule": "slot(p) in window(p)", "type": "unary"},
    {"id": "b", "name": "special class", "scope": "parcel", "rule": "class(p) in capabilities(vehicle(p))", "type": "unary"},
    {"id": "c", "name": "capacity", "scope": "all parcels of one (vehicle, slot)", "rule": "count <= vehicle_capacity", "type": "global"},
    {"id": "d", "name": "travel time", "scope": "all parcels of one (vehicle, slot)",
     "rule": "cost(depot -> addresses -> depot) <= trip_budget, cost(a, b) from the OEL planner", "type": "global"},
    {"id": "e", "name": "depot / charging", "scope": "charge[v] and parcels of v; all charge vars",
     "rule": "no deliveries in v's charging slot; <= charging_bays vehicles charging per slot; no use of the depot while it is out of service", "type": "binary + global"},
    {"id": "f", "name": "flooding twist", "scope": "all parcels of one (vehicle, slot)",
     "rule": "at most one ford-dependent address per trip", "type": "global"},
]
SEEDS = 5


def solve_both(w, cfg, n, tag, budget=None, mc_steps=20_000, bt_limit=100_000, seeds=SEEDS):
    if budget is not None:
        cfg.trip_budget = budget
    pl = Planner(w)
    tc = TourCost(w, cfg, lambda s: pl)
    parcels = generate_parcels(w, cfg, n, tag)
    csp = FleetCSP(cfg, parcels, tc)
    bt = csp.backtracking(node_limit=bt_limit)
    mcs = [csp.min_conflicts(max_steps=mc_steps, seed=k) for k in range(seeds)]
    return csp, parcels, bt, mcs


def row(instance, n, sched, csp):
    v = csp.violations(sched) if sched.assign else {}
    return {"instance": instance, "parcels": n, "method": sched.method, "solved": sched.success,
            "assignments tried": sched.tried, "time s": round(sched.time_s, 3),
            "violations": sum(v.values()) if v else "-", "note": sched.note}


def mc_row(instance, n, mcs):
    ok = sum(m.success for m in mcs)
    tr, ti = mean_ci([m.tried for m in mcs]), mean_ci([m.time_s for m in mcs])
    return {"instance": instance, "parcels": n, "method": f"min-conflicts ({SEEDS} seeds)",
            "solved": f"{ok}/{SEEDS}", "assignments tried": f"{tr['mean']:.0f} ± {tr['half']:.0f}",
            "time s": f"{ti['mean']:.2f} ± {ti['half']:.2f}",
            "violations": f"{min(m.conflicts for m in mcs)} (best)", "note": ""}


def gantt(csp, sched, cfg, name):
    fig, ax = plt.subplots(figsize=(11, 3.2 + 0.5 * cfg.fleet_size))
    trips = sched.trips()
    for (v, s), g in trips.items():
        addrs = sorted({csp.parcels[p].addr + 1 for p in g})
        ax.barh(v, 0.92, left=s + 0.04, color="#6abe30", edgecolor="#1b1b1f")
        ax.text(s + 0.5, v, f"{len(g)} p\n" + ",".join(f"S{a}" for a in addrs[:4]) + ("…" if len(addrs) > 4 else ""),
                ha="center", va="center", fontsize=6.5)
    for v, s in sched.charge.items():
        ax.barh(v, 0.92, left=s + 0.04, color="#f7e26b", edgecolor="#1b1b1f")
        ax.text(s + 0.5, v, "charge", ha="center", va="center", fontsize=7)
    ax.set_yticks(range(cfg.fleet_size), [f"vehicle {v}\n{'+'.join(c[:4] for c in cfg.vehicle_capabilities[v][1:]) or 'std'}"
                                          for v in range(cfg.fleet_size)])
    ax.set_xticks([s + 0.5 for s in range(cfg.horizon_slots)], [f"slot {s}" + ("\nrush" if s in cfg.rush_slots else "")
                                                                for s in range(cfg.horizon_slots)])
    ax.set_xlim(0, cfg.horizon_slots); ax.invert_yaxis()
    ax.set_title(f"Daily schedule ({len(sched.assign)} parcels), {sched.method}")
    save_fig(fig, name)


def main():
    print(STAMP)
    w, cfg = load_project()
    base_budget = cfg.trip_budget
    out = {"constraints": CONSTRAINTS, "instance": {k: getattr(cfg, k) for k in (
        "fleet_size", "vehicle_capacity", "vehicle_capabilities", "special_parcel_classes", "parcels_per_day",
        "stress_test_parcels", "horizon_slots", "time_window_width_slots", "charging_bays", "trip_budget", "slot_len")}}
    print_table(CONSTRAINTS, ["id", "name", "type", "rule"], "Table T2-0: constraints")

    rows = []
    for n, tag, label in ((cfg.parcels_per_day, "day", "daily"), (cfg.stress_test_parcels, "stress", "stress test")):
        csp, parcels, bt, mcs = solve_both(w, cfg, n, tag, base_budget)
        rows += [row(label, n, bt, csp), mc_row(label, n, mcs)]
        if label == "daily":
            gantt(csp, bt if bt.success else mcs[0], cfg, "proj_t2_schedule.png")
            out["daily_schedule"] = {"assign": {f"P{k}": v for k, v in (bt if bt.success else mcs[0]).assign.items()},
                                     "charge": (bt if bt.success else mcs[0]).charge,
                                     "violations": csp.violations(bt if bt.success else mcs[0])}
            out["daily_parcels"] = [{"pid": p.pid, "stop": f"S{p.addr + 1}", "class": p.cls, "window": p.window,
                                     "ford_dependent": p.ford_dep} for p in parcels]
    print_table(rows, list(rows[0]), f"Table T2-1: solvers on both instances (trip budget {base_budget})")
    out["solvers"] = rows

    sweep = []
    for budget in (110, 100, 96, 94, 92, 90, 85):
        for n, tag, label in ((cfg.parcels_per_day, "day", "daily"), (cfg.stress_test_parcels, "stress", "stress")):
            csp, _, bt, mcs = solve_both(w, cfg, n, tag, budget, mc_steps=4_000, bt_limit=50_000, seeds=2)
            sweep.append({"trip budget": budget, "instance": label, "BT solved": bt.success, "BT tried": bt.tried,
                          "BT s": round(bt.time_s, 2), "MC solved": f"{sum(m.success for m in mcs)}/{len(mcs)}",
                          "MC tried (mean)": round(sum(m.tried for m in mcs) / len(mcs)),
                          "MC s (mean)": round(sum(m.time_s for m in mcs) / len(mcs), 2)})
    cfg.trip_budget = base_budget
    print_table(sweep, list(sweep[0]), "Table T2-2: sensitivity to the trip budget (constraint d)")
    out["budget_sweep"] = sweep
    save_json("proj_t2_csp.json", out)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, inst in zip(axes, ("daily", "stress")):
        sub = [r for r in sweep if r["instance"] == inst]
        b = [r["trip budget"] for r in sub]
        ax.plot(b, [r["BT tried"] for r in sub], "o-", label="backtracking (tried)")
        ax.plot(b, [r["MC tried (mean)"] for r in sub], "s--", label="min-conflicts (steps)")
        for r in sub:
            if not r["BT solved"]:
                ax.annotate("BT fail", (r["trip budget"], r["BT tried"]), fontsize=7, color="#c0504d")
        ax.set_yscale("log"); ax.set_xlabel("trip budget (constraint d)"); ax.set_title(f"{inst} instance")
        ax.invert_xaxis(); ax.legend(fontsize=8)
    save_fig(fig, "proj_t2_budget.png")


if __name__ == "__main__":
    main()
