# CS-370 — Autonomous Delivery Agent (OEL) + Smart City Delivery Control Tower (semester project)

Rameen Kashif (456834) | Manal Aslam (465734) | Zainab Ali Bangash (486688)

Instance 6a18af32: 23×23 grid city, depot (8,7), stops S1 (21,5), S2 (0,1), S3 (22,17), S4 (15,18);
twists **teleport tunnels**, **rival steals parcels**, approved third twist **rival-triggered
flooding**. The project extension (`python oel_instance.py --project 456834 465734 486688`) adds a
fleet of 3 vehicles, 57 parcels/day (149 in the stress test), 8 time slots, a Bayesian risk model and
three disruption events. The OEL code is the core of the project.

Handouts: `docs/OEL_handout.pdf`, `docs/Project_handout.pdf`. Report handoffs:
`docs/report/OEL_REPORT_HANDOFF.md`, `docs/report/PROJECT_REPORT_HANDOFF.md`.

## Setup (new Codespace or laptop, Python 3.11+)
```bash
pip install -r requirements.txt
pytest -q                            # 27 tests (OEL + project)
```

## Run
```bash
python run_all.py                    # every table and figure of both reports (~15 min)
python run_all.py oel                # OEL only: Parts A, B, C (~3 min)
python run_all.py project            # project only: Tasks 1-4
python run_all.py t2                 # one step: a b c | t1 t1x t2 t3 t4 t4d | tables
streamlit run app.py                 # dashboard
```
The LLM dispatcher (step `t4d`) needs `ANTHROPIC_API_KEY` once (a Codespaces secret works); its
answers are cached in `results/llm_cache.json`, after which every run replays them for free.

Legacy: `experiments/part_d_llm.py` (20-request route-planning dispatcher from the first OEL
handout, real Claude results cached in `results/llm_cache.json` and `results/llm_traces/`) runs
only with `python run_all.py legacyd`.

## Live parameter changes (viva)
```python
from src.world import load_world
from src.project.config import load_project
w = load_world(slip_probability=0.3, flood_duration=25, delivery_stops=[(21, 5), (0, 1), (22, 17), (10, 10)])
w, cfg = load_project(w, fleet_size=4, risk_lambda=2.0, trip_budget=100)
```
The dashboard sidebar exposes the same parameters (slip, flood duration, twist flags, rival depth,
a stop's position, λ, trip budget).

## Layout
```
oel_instance.py                 instructor generator (OEL + --project), unchanged
src/world.py                    OEL world: cost map, tunnels, flooding, overrides, STAMP
src/problem.py src/search.py    OEL Part B: search problem; BFS, UCS, DLS, IDS, Greedy, A* (from scratch)
src/heuristics.py               OEL Part B: tunnel_mst (ours) + baselines
src/game.py src/rival.py        Project Task 1: reduced game, Minimax, Alpha-Beta, evaluation, blocker
src/simulator.py                Project Task 1: slip, rival, replanning, seeded scenarios
src/project/api.py              plan(start, goals) and cost(a, b) on top of the OEL A*
src/project/csp.py              Task 2: backtracking + MRV + forward checking, min-conflicts
src/project/risk.py             Task 3: delay simulator, CPTs by counting, pgmpy exact, rejection sampling
src/project/tower.py            Task 4: daily simulation loop, disruptions, C0/C1/C2
src/project/dispatcher.py       Task 4: Claude dispatcher, 4 tools, validation layer
src/llm_agent.py                ReAct loop + response cache shared by the dispatchers
src/pixel_map.py                pixel-art renderer used by the dashboard and figures
experiments/part_a_*, part_b_*, oel_c_*      OEL experiments
experiments/proj_t1..t4_*                    project experiments
experiments/project_requests.json            10 dispatcher requests with success checks
app.py                          Streamlit dashboard (route planner & rival, control tower, risk network, dispatcher)
docs/                           PEAS + analysis (OEL), heuristic proof, project models, Task 1 evaluation, ethics, report tables
results/                        all generated tables (.json) and figures (.png), every one stamped
tests/                          pytest
```

## Status
OEL
- [x] Part A: vectorised cost map + benchmark, PEAS, environment classification, agent type
- [x] Part B: six algorithms, admissible + consistent heuristic, baselines, inadmissible variants, IDS memory limit
- [x] Part C: run_all, all algorithms on 25 random scenarios with 95 % CI, route visualisation, ablation

Project
- [x] Task 1: Minimax / Alpha-Beta with move ordering, evaluation + tuning, slip + replanning, 30 games
- [x] Task 2: CSP with constraints a–f, backtracking + MRV + FC, min-conflicts on the stress test
- [x] Task 3: 7-node Bayesian network, CPTs from 5,000 runs, exact + rejection sampling, risk-aware routes
- [x] Task 4: daily loop with disruptions, C0/C1/C2 over 12 days, LLM dispatcher (needs one keyed run)
- [x] Dashboard
- [ ] Reports (IEEE): see the two handoff files
