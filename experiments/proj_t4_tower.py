"""Project Task 4: integrated control tower, configurations C0 / C1 / C2 over cfg.days days.

  C0 = OEL planner only (greedy loading, no CSP)
  C1 = C0 + CSP scheduling (backtracking + MRV + FC, min-conflicts fallback)
  C2 = C1 + risk-aware costs from the Bayesian network
Days with odd index apply the instance's three disruption events; every configuration sees the
same days (weather, congestion, orders, rival start). Metrics: on-time delivery rate, total route
cost, rival interceptions; mean +- 95 % CI.
Outputs results/proj_t4_tower.json, proj_t4_configs.png, proj_t4_day.png
"""
from __future__ import annotations
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.world import STAMP  # noqa: E402
from src.project.config import load_project  # noqa: E402
from src.project.risk import RiskModel  # noqa: E402
from src.project.tower import ControlTower  # noqa: E402
from src.game import initial_state  # noqa: E402
from src.pixel_map import draw_map  # noqa: E402
from src.stats import mean_ci  # noqa: E402
from experiments.common import save_json, save_fig, print_table, plt  # noqa: E402

CONFIGS = ["C0", "C1", "C2"]
METRICS = [("on_time_rate", "on-time rate", 3), ("route_cost", "route cost", 1),
           ("interceptions", "rival interceptions", 1), ("stolen", "parcels stolen", 1),
           ("undelivered", "undelivered", 1), ("replans", "replans", 1)]


def summarise(rows, label):
    out = {"config": label, "days": len(rows)}
    for key, lab, dg in METRICS:
        ci = mean_ci([r[key] for r in rows])
        out[lab] = f"{ci['mean']:.{dg}f} ± {ci['half']:.{dg}f}"
    return out


def main():
    print(STAMP)
    w, cfg = load_project()
    rm = RiskModel(w, cfg)
    raw = {c: [] for c in CONFIGS}
    example = None
    for d in range(cfg.days):
        for c in CONFIGS:
            ct = ControlTower(w, cfg, rm, c, day=d, disruptions=bool(d % 2))
            m = ct.run()
            raw[c].append(m)
            if c == "C2" and d == 1:
                example = ct
        print(f"day {d}: " + "  ".join(f"{c} on-time {raw[c][-1]['on_time_rate']:.2f}" for c in CONFIGS), flush=True)
    t1 = [summarise(raw[c], c) for c in CONFIGS]
    print_table(t1, list(t1[0]), f"Table T4-1: {cfg.days} simulated days per configuration (mean ± 95% CI)")
    t2 = []
    for flag, name in ((False, "normal days"), (True, "disruption days")):
        for c in CONFIGS:
            t2.append(summarise([r for r in raw[c] if r["disruptions"] == flag], f"{c}, {name}"))
    print_table(t2, ["config", "days", "on-time rate", "route cost", "rival interceptions"],
                "Table T4-2: normal vs disruption days")
    strip = {c: [{k: v for k, v in r.items() if k != "schedules"} for r in rows] for c, rows in raw.items()}
    resched = [s for s in raw["C1"][1]["schedules"]] if len(raw["C1"]) > 1 else []
    save_json("proj_t4_tower.json", {"days": cfg.days, "summary": t1, "by_day_type": t2, "raw": strip,
                                     "example_reschedules_C1_day1": resched,
                                     "example_events_C2_day1": [f"t={t}: {e}" for t, e in example.events][:60]
                                     if example else []})

    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for ax, (key, lab, _) in zip(axes, METRICS[:3]):
        cis = [mean_ci([r[key] for r in raw[c]]) for c in CONFIGS]
        ax.bar(CONFIGS, [ci["mean"] for ci in cis], yerr=[ci["half"] for ci in cis], capsize=4,
               color=["#9e9e9e", "#4a7ab8", "#5a9e6f"])
        ax.set_title(f"{lab} (mean ± 95% CI)")
    fig.suptitle(f"Control tower over {cfg.days} days: C0 planner only, C1 + CSP, C2 + risk-aware costs")
    save_fig(fig, "proj_t4_configs.png")

    if example:                                       # map of one disruption day
        s = initial_state(w)._replace(rival=example.rival)
        fig = draw_map(w, s, rival=True, stamp=False,
                       title="Day 1 (disruptions), C2: vehicle trails and the rival")
        ax = fig.axes[0]
        for veh, col in zip(example.vehicles, ["#ffd60a", "#4cc9f0", "#f72585", "#80ed99"]):
            cells = [c for _, c in veh.trail]
            if cells:
                ax.plot([c for _, c in cells], [r for r, _ in cells], "-", c=col, lw=1.6, alpha=.8,
                        label=f"vehicle {veh.vid}")
        rt = example.rival_trail
        ax.plot([c for _, c in rt], [r for r, _ in rt], ":", c="#c62828", lw=1.5, label="rival")
        for c in example.closed:
            ax.scatter(c[1], c[0], marker="x", c="black", s=25)
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.04), ncol=5, fontsize=7.5)
        save_fig(fig, "proj_t4_day.png")


if __name__ == "__main__":
    main()
