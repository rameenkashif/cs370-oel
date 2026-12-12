# Project report handoff — "Smart City Delivery Control Tower" (instance 6a18af32)

For: a Claude session (or a group member) writing the **semester-project** report. Read this file,
then `docs/Project_handout.pdf` and `docs/project_models.md` (formal models, ready to adapt).
Every number must come from `results/*.json` (regenerate with `python run_all.py project`); the
numbers below are from the last run. Ready-made tables: `docs/report/project_tables.md` / `.tex`.

> The rival / Minimax / slip work that used to be in the OEL is **Task 1** here. Content from an
> earlier OEL draft about the rival, the evaluation function and the LLM dispatcher belongs in
> this report (updated to the 4-tool control-tower dispatcher).

## 1. Deliverables (handout §6–7)
- **Report 8–10 pages, IEEE format**: formal models, implementation, results, limitations, and a
  **half-page ethics** discussion (who is affected if the risk model delays some neighbourhoods or
  the dispatcher gives a confident but wrong answer; safeguards).
- **Source code** with README, requirements, one command: `python run_all.py` (both reports) or
  `python run_all.py project`.
- **Dashboard** `streamlit run app.py`: map, routes, schedule, risk values, rival, dispatcher.
- **Demo (5–7 min)**: a normal day, a day with a disruption, one dispatcher request (§8 below);
  technical walkthrough 3–5 min; questions 3–5 min.
- **Stamp** `Rameen Kashif (456834) | Manal Aslam (465734) | Zainab Ali Bangash (486688)` on every
  table, plot, console output, dashboard screen and report figure.
- Rubric: Conceptual 20 (viva, PEAS/CSP/network models, demo) · Implementation 30 (from-scratch
  algorithms, OEL reuse, twist integration) · Model selection 20 (heuristic + evaluation, CSP solver
  choices, probability tables, risk-aware costs) · Deployment/UI 15 (dashboard, one command, stamp)
  · Documentation 15 (report, configuration comparison with CIs, ethics).

## 2. Suggested structure (≈ 9 pages)
| § | Content | Pages | Sources |
|---|---|---|---|
| I | Introduction, instance + project extension, OEL reuse (`plan`, `cost`) | 0.7 | §3, `project_models.md` §0–1 |
| II | Task 1 rival: reduced game, Minimax/AB + ordering, evaluation + tuning, slip, 30 games | 1.8 | `project_t1_eval.md`, `proj_t1_rival.json` |
| III | Task 2 CSP: variables, constraint table, BT+MRV+FC, min-conflicts, results | 1.6 | `project_models.md` §3, `proj_t2_csp.json` |
| IV | Task 3 network: graph, CPTs, queries, explaining away, sampling vs exact, risk route | 1.6 | `project_models.md` §4, `proj_t3_risk.json` |
| V | Task 4 control tower: loop, disruptions, C0/C1/C2 table, dispatcher + failures | 1.8 | `project_models.md` §5, `proj_t4_*.json` |
| VI | Dashboard (screenshots) | 0.4 | §7 |
| VII | Limitations + ethics (½ page) | 0.8 | `project_models.md` §6, `docs/ethics_reflection.md` |
| VIII | Conclusion, reproducibility | 0.3 | — |

Figures (≤ 8): `proj_t1_nodes.png`, `proj_t2_schedule.png` (or `proj_t2_budget.png`),
`proj_t3_network.png`, `proj_t3_route_change.png`, `proj_t3_riskmap.png`, `proj_t4_configs.png`,
`proj_t4_day.png`, one dashboard screenshot.

## 3. Handout §3 "Your instance"
1. `python oel_instance.py --project 456834 465734 486688`: same OEL city (6a18af32) plus
   **fleet 3, capacity 8; capabilities v0 = cold_chain + hazmat, v1 = hazmat, v2 = standard only;
   57 parcels/day; stress test 149; 8 slots; windows 4 slots; 1 charging bay; extra risk causes
   vehicle_condition and driver_fatigue; λ = 1.35; disruptions road_closure (slot 3, east segment),
   rush_parcel (slot 5, 4 parcels), depot_outage (slot 6, 1 slot)**. Rival blocker depth 5, slip 0.12.
2. **Own models**: OEL heuristic `h_tunnel_mst` (reused by the planner), our 5-feature evaluation
   function (Task 1), our Bayesian network structure and counted CPTs (Task 3) — justify each.
3. **Stamp** everywhere. 4. **Viva change**: `load_project(fleet_size=4, risk_lambda=2.0, ...)`
   or the dashboard sidebar (λ, trip budget, slip, flood, twist flags, a stop).
Our modelling constants (state them): 16 customer addresses (S1–S4 = OEL stops), slot = 130 time
units, trip budget 94 (constraint d), rival speed 1 cell / 5 time units, 12 simulated days.

## 4. Task 1 — Rival agent (handout Task 1, steps 1–3 + report items)
- **Step 1 reduced game, Minimax → Alpha-Beta**: 7×7 window around the vehicle, alternate agent /
  blocker plies, blocker actions 4 moves + WAIT + OPEN_DAM (once). Code `src/game.py`, `src/rival.py`.
- **Report: nodes per depth** (Table T1-1, `proj_t1_nodes.png`), mean over 8 positions:
  | depth | Minimax | AB | AB + our ordering | saved |
  |---|---|---|---|---|
  | 2 (rival root) | 32 | 21 | 20 | 37 % |
  | 3 | 165 | 79 | 59 | 64 % |
  | 4 | 746 | 208 | 134 | 82 % |
  | 5 | 3655 | 662 | 319 | **91 %** |
  Values identical to Minimax at every depth (tested). Why ordering saves less than ideal: many
  tied children (`project_t1_eval.md` §2).
- **Step 2 evaluation function (≥ 4 features) + tuning**: tour, score, race, ford, mobility —
  definitions and the stall lessons in `project_t1_eval.md` §3; grid search over 18 weight vectors
  (Table T1-2). **Report honestly**: the top four tied; chosen race 0, ford 0, mobility 0.25 —
  tuning had little effect because the hybrid agent follows its A\* plan unless the rival is near.
- **Step 3 slip + replanning** (Table T1-4, `proj_t1_slip.png`): planner replans after every slip;
  at p = 0.12: **9.3 replans / episode, +24.4 cost (+22 %)** vs the deterministic 111; p = 0.3: +74 %;
  p = 0.5: +183 % and 3/30 episodes hit the step cap. "What determinism gets wrong": `project_t1_eval.md` §5.
- **Report: 30 games with 95 % CI** (Table T1-3, Wilson): all agents win **13 % [5, 30]**, draw
  ~60 %, lose 23–27 %; A\* planner delivers 1.9 ± 0.2 vs Alpha-Beta 1.7 ± 0.3. Draws (2 delivered /
  2 stolen) dominate: the blocker starts near the contested stops.
- **Extra (twists, `proj_t1_scenarios.json`)**: flood-aware planning did not help (loss 33 % vs 27 %);
  no dam → loss 47 %; no stealing → the blocker guards stops (episodes hit the cap); flood sweep
  F = 0/10/15/25 within CIs; failure analysis: 7 of 8 losses = rival starts next to a stop.

## 5. Task 2 — Fleet scheduling (handout Task 2, steps 1–3 + report items)
- **Step 1 model + constraint table**: `project_models.md` §3 and Table T2-0 (variables = (vehicle,
  slot) per parcel + one charging slot per vehicle; constraints a window, b class, c capacity, d
  travel time with the OEL `cost(a, b)`, e depot/charging bays, **f twist: at most one ford-dependent
  address per trip**).
- **Step 2 daily instance, backtracking + MRV + forward checking**: solved with **60 assignments,
  0.03 s**, 0 violations (Table T2-1); Gantt `proj_t2_schedule.png`.
- **Step 3 stress test (149 parcels), min-conflicts**: **5/5 seeds solved, 9,778 ± 6,977 steps,
  13 ± 8 s**; backtracking **gave up after 100,000 assignments** at the same budget.
- **Report: table of assignments and run time, both methods × both instances** (Table T2-1) and
  **when each works better** (Table T2-2, `proj_t2_budget.png`): with slack (budget ≥ 100) both
  solve instantly (BT is deterministic and faster); near the phase transition (≈ 94–96) BT exhausts
  its node limit on the stress test while min-conflicts still converges; below ~92 min-conflicts
  stalls (likely infeasible or very tight) while BT sometimes finds a solution quickly because
  forward checking prunes hard. Daily instance: both trivial at every budget.
- Calibration story worth one sentence: the first twist rule (one ford-dependent *parcel* per trip)
  made the stress test infeasible (48 ford parcels > 21 trips); refining "ford-dependent" (> 25 %
  detour) and counting *addresses* fixed it.

## 6. Task 3 — Delivery risk (handout Task 3, steps 1–3 + report items)
- **Step 1 network (7 nodes)**: Weather, RushHour, Zone → Congestion; RushHour → DriverFatigue;
  Congestion, Weather, VehicleCondition, DriverFatigue → Delay (graph `proj_t3_network.png`).
  The two extra causes are the instance's (vehicle_condition, driver_fatigue). **CPTs estimated by
  counting over 5,000 simulator runs** (≥ 2,000), +1 Laplace smoothing; all CPTs in
  `proj_t3_risk.json` and `project_tables.md` (Congestion and Delay have 24 rows each — show the
  small ones in full and an excerpt of the big ones).
- **Step 2 exact inference (pgmpy) + explaining away + our rejection sampling** (Table T3-2/3):
  Q1 P(delay | rain, rush) = **0.725**; Q2 P(delay | NE "east corridor", rush) = **0.695**;
  Q3 P(congestion high | delay, NE) = **0.896**; **explaining away**: P(poor vehicle) = 0.235 →
  **0.328** given a delay → **0.244** given delay **and** high congestion. Rejection sampling
  |error|: ≤ 0.03 with 1,000 samples, ≤ 0.007 with 100,000 (rare evidence → few accepted samples,
  e.g. 57 of 1,000 for Q3 — explain why error is larger there).
- **Step 3 risk-aware costs** c·(1 + 1.35·P(delay)) (Table T3-4 per zone; heat map
  `proj_t3_riskmap.png`). **Route example** (`proj_t3_route_change.png`): S3 → S16 at rush hour in
  the rain — same plain cost (56) but the risk-aware route avoids the NE zone (risk-weighted cost
  111.6 → 108.9).

## 7. Task 4 — Integrated system and dispatcher (handout Task 4, steps 1–3 + report items)
- **Step 1 daily loop** (`project_models.md` §5): schedule → risk-aware routing → movement with
  slips and the rival → reschedule at each disruption (road closure at slot 3, 4 rush parcels at
  slot 5, depot outage at slot 6). Example (C1, day 1): backtracking at the start (60 assignments),
  after the closure (41) and the rush parcels (29); after the depot outage backtracking proved the
  remaining 17 parcels unsatisfiable → min-conflicts fallback (4 conflicts left = late parcels).
- **Step 2 LLM dispatcher**: 4 tools `plan_route`, `simulate`, `reschedule`, `query_risk`
  (`src/project/dispatcher.py`), **10 requests** (`experiments/project_requests.json`, incl. two
  impossible ones: slot 9 and stop S20), validation layer before every call.
  **STATUS: run `python run_all.py t4d` once with `ANTHROPIC_API_KEY` before writing this part**;
  until then `proj_t4_dispatcher.json` shows only the direct baseline (10/10) and "not run". **Never
  invent LLM results.** Then report success with / without validation (Wilson CI), tool calls, and
  every `error_log` entry (wrong tool, invented/invalid argument, ignored constraint). Traces for
  two requests: `results/proj_llm_traces/*.md` (Thought = Reason, Action = Act, Observation = Sense).
- **Extra evidence (legacy, real Claude runs already done):** the earlier 20-request route-planning
  dispatcher (`results/part_d_llm.json`, `results/llm_traces/`, `docs/part_d_llm.md`) —
  claude-haiku-5-5: direct planner 1.00 [0.84, 1.00], LLM with validation **0.80 [0.58, 0.92]**,
  without **0.75 [0.53, 0.89]**, 3.45 vs 3.75 tool calls; 9 logged failures, mostly *ignored
  constraints* (planning only some stops, ignoring a required order). Use it as supporting evidence
  for "the dispatcher gives confident but wrong answers" if the new 10-request run is small.
- **Step 3 C0 / C1 / C2 over ≥ 10 days** (Table T4-1, **12 days**, odd days with disruptions,
  `proj_t4_configs.png`):
  | config | on-time rate | route cost | rival interceptions |
  |---|---|---|---|
  | C0 OEL planner only | 0.396 ± 0.061 | 1278 ± 132 | 25.9 ± 4.0 |
  | C1 + CSP | 0.545 ± 0.077 | **1048 ± 217** | **18.1 ± 4.8** |
  | C2 + risk-aware costs | **0.631 ± 0.064** | 1145 ± 146 | 19.3 ± 3.1 |
  Findings: the CSP raises on-time delivery by ~15 points and cuts cost and interceptions (trips
  respect windows and are packed by address); risk-aware costs add ~9 more points at ~9 % higher
  cost (detours around congested zones); C0 vs C2 CIs do not overlap. Normal vs disruption days:
  Table T4-2 (similar ordering).

## 8. Dashboard and demo (handout §6)
`streamlit run app.py`, tabs: **Route planner & rival** (OEL algorithms + Task 1 game),
**Control tower** (RUN DAY: map with vehicle trails, rival, closed road ✕, risk overlay; metrics;
scheduling runs; driven-schedule chart; event log), **Risk network** (graph, CPT viewer, any query
exact vs rejection sampling, risk map), **AI dispatcher** (requests, validation toggle, answer,
blocked calls, ReAct trace). Demo script: Control tower, day 2, C2, disruptions off (normal day) →
day 1, disruptions on (closure/rush/outage visible in the log) → AI dispatcher request 7 ("east road
closed, reschedule") or 3 ("is the east corridor risky?"). Take report screenshots from these.

## 9. Limitations to state (see `project_models.md` §6)
Synthetic delay truth; greedy rival in the daily loop (full Alpha-Beta rival only in Task 1);
strong theft twist (~11–14 parcels stolen per day in every configuration); weight tuning had little
effect; 12 days → wide CIs for C1 vs C2; CSP fallback means some disruption days end with late parcels.

## 10. Checklist
- [ ] 8–10 pages IEEE, stamp under the title and on every figure/table/screenshot.
- [ ] Formal models: PEAS, CSP (variables, domains, constraint table), network graph + CPTs.
- [ ] Task 1: nodes per depth, 30 games with CI, replanning frequency, evaluation + tuning.
- [ ] Task 2: assignments + run time for both methods on both instances, when each works better.
- [ ] Task 3: graph, CPTs, ≥ 3 queries incl. explaining away, sampling (1k / 100k) vs exact, route change.
- [ ] Task 4: C0/C1/C2 mean ± 95 % CI over ≥ 10 days; dispatcher failures (after the keyed run).
- [ ] Ethics half page; limitations; dashboard screenshots; numbers match `results/*.json`.
