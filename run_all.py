"""Reproduces every table and figure of both reports.

Usage:  python run_all.py                 # OEL + project (about 15 minutes)
        python run_all.py oel             # OEL only (Parts A, B, C)
        python run_all.py project         # project only (Tasks 1-4)
        python run_all.py b t2 tables     # single steps: a b c t1 t1x t2 t3 t4 t4d tables
        python run_all.py legacyd         # legacy OEL-era LLM dispatcher (20 requests, cached)
"""
import importlib, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from src.world import STAMP

STEPS = [  # (tag, group, module)
    ("a", "oel", "experiments.part_a_benchmark"),        # OEL Part A: vectorised cost map
    ("b", "oel", "experiments.part_b_search"),           # OEL Part B: search + heuristics
    ("c", "oel", "experiments.oel_c_experiments"),       # OEL Part C: 25 scenarios, routes, ablation
    ("t1", "project", "experiments.proj_t1_rival"),      # Task 1: Minimax/Alpha-Beta, 30 games, slip
    ("t1x", "project", "experiments.proj_t1_scenarios"), # Task 1 extra: twist configurations, failures
    ("t2", "project", "experiments.proj_t2_csp"),        # Task 2: fleet scheduling CSP
    ("t3", "project", "experiments.proj_t3_risk"),       # Task 3: Bayesian network risk
    ("t4", "project", "experiments.proj_t4_tower"),      # Task 4: C0 / C1 / C2 over simulated days
    ("t4d", "project", "experiments.proj_t4_dispatcher"),  # Task 4: LLM dispatcher (cache / API key)
    ("tables", "both", "experiments.make_report_tables"),  # LaTeX tables + instance map
    # legacy: the earlier OEL-handout LLM dispatcher (20 requests, real Claude results cached);
    # not required by the revised OEL, runs only when asked:  python run_all.py legacyd
    ("legacyd", "legacy", "experiments.part_d_llm"),
]

if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs("results", exist_ok=True)
    print(STAMP)
    want = [a.lower() for a in sys.argv[1:]]
    for tag, group, mod in STEPS:
        if not want and group == "legacy":
            continue
        if want and tag not in want and group not in want and not (group == "both" and
                                                                    ("oel" in want or "project" in want)):
            continue
        print(f"\n=== {mod} ===", flush=True)
        t0 = time.time()
        importlib.import_module(mod).main()
        print(f"--- {mod} done in {time.time() - t0:.0f}s", flush=True)
