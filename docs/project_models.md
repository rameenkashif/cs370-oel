# Semester project — formal models (Smart City Delivery Control Tower)

Rameen Kashif (456834) | Manal Aslam (465734) | Zainab Ali Bangash (486688)

Instance: `python oel_instance.py --project 456834 465734 486688` → same OEL city (6a18af32) plus:
fleet 3 (capacity 8; capabilities v0 = cold_chain + hazmat, v1 = hazmat, v2 = standard only),
special classes cold_chain and hazmat, 57 parcels/day, stress test 149 parcels, 8 time slots,
windows 4 slots wide, 1 charging bay, extra risk causes vehicle_condition and driver_fatigue,
λ = 1.35, disruptions: road_closure (slot 3, segment 2), rush_parcel (slot 5, 4 parcels),
depot_outage (slot 6, 1 slot). Everything is overridable: `load_project(fleet_size=4, risk_lambda=2.0, ...)`.

## 0. Reusing the OEL (`src/project/api.py`)
The handout asks for two functions:
* `Planner.cost(a, b)` — cheapest travel cost, our own backward Dijkstra on the (possibly
  risk-aware) cost map, tunnels included, closed cells excluded.
* `Planner.plan(start, goals, end=None)` — visiting order (exact over all orders for ≤ 7 goals,
  nearest neighbour + 2-opt above), each leg planned with the **OEL A\*** and the **OEL
  tunnel-aware heuristic** (still admissible with risk-aware costs, because they only raise costs).
Same costs as the OEL (depot → S1..S4 = 26, 22, 42, 26; tested).

Customer addresses: 16 cells, S1–S4 = the OEL stops, S5–S16 seeded from the instance hash.
Zones: the four quadrants NW, NE, SW, SE. Time: 8 slots × 130 time units; one time unit = one cost
unit at normal speed.

## 1. PEAS of the control tower
| | |
|---|---|
| Performance | on-time delivery rate, total route cost, rival interceptions (thefts + blocks), parcels stolen/late |
| Environment | the OEL city with tunnels, flooding and the blocker; 3 vehicles; daily orders with time windows and classes; weather, rush hour, congestion, vehicle condition, driver fatigue; disruptions |
| Actuators | assign parcels to (vehicle, slot); route vehicles; reschedule; answer users through the dispatcher |
| Sensors | orders, vehicle positions, rival position, dam/flood state, weather forecast, disruption alerts, delivery confirmations |

Environment: partially observable (congestion, fatigue and condition are hidden → Bayesian network),
stochastic (slip, delays, rival), sequential, dynamic, discrete, multi-agent (fleet + rival). A
utility-based agent: it trades lateness, cost and theft risk.

## 2. Task 1 — rival (see `docs/project_t1_eval.md`)
Reduced 7×7 game, Minimax and Alpha-Beta with our move ordering, our 5-feature evaluation tuned by
grid search, slip with replanning, 30 games with Wilson CIs. Code: `src/game.py`, `src/rival.py`,
`src/simulator.py`; results `results/proj_t1_rival.json`, extra twist study `proj_t1_scenarios.json`.

## 3. Task 2 — fleet scheduling CSP (`src/project/csp.py`)
**Variables.** One per parcel p: value (vehicle v, slot s). One per vehicle: `charge[v]` = slot.
**Domains.** (v, s) with s ∈ window(p) and class(p) ∈ capabilities(v) (unary constraints applied
up front); `charge[v]` ∈ usable slots.

| id | constraint | scope | rule |
|---|---|---|---|
| a | time window | parcel | slot(p) ∈ window(p) |
| b | special class | parcel | cold_chain / hazmat only on capable vehicles |
| c | capacity | each (v, s) trip | ≤ 8 parcels |
| d | travel time | each (v, s) trip | planned cost depot → addresses → depot ≤ trip budget 94, using the OEL `cost(a, b)`; slot = 130 time units, so 130 / 94 ≈ 1.4 safety margin for slips and delays |
| e | depot / charging | charge vars + trips | each vehicle charges once in a slot with no deliveries; ≤ charging_bays (1) vehicles charge per slot; nothing uses the depot while it is out of service |
| f | flooding twist | each trip | at most one ford-dependent address per trip (S3 is a ford; S10, S16 need a > 25 % detour without fords) so one dam opening can cut a trip off from at most one area |

**Backtracking** with MRV (smallest domain; ties: special-class / ford parcels first), value ordering
"least extra driving" (marginal tour cost, then earliest slot), **forward checking** after every
assignment (removes values that would break c, d, e, f for unassigned variables; wipe-out →
backtrack). **Min-conflicts**: random complete assignment, repeatedly pick a conflicted variable and
move it to the value with the fewest conflicts (random ties). Both written from scratch.

Trip budget calibration (`proj_t2_csp`, Table T2-2): at 100+ both methods solve both instances
instantly; around 94 the stress instance becomes hard (phase transition) — backtracking can exhaust
its node limit while min-conflicts still finds a solution; below ~90 the stress test is infeasible.

## 4. Task 3 — Bayesian network (`src/project/risk.py`)
**Structure (7 nodes).**
`Weather → Congestion ← RushHour`, `Zone → Congestion`, `RushHour → DriverFatigue`,
`Congestion → Delay ← Weather`, `VehicleCondition → Delay`, `DriverFatigue → Delay`.
Justification: congestion is caused by weather, rush hour and the district (downtown NE is busiest);
fatigue builds up in rush-hour shifts; a delay is caused by congestion, bad weather directly
(visibility, flooding), a vehicle in poor condition and a tired driver. VehicleCondition has no
parent (it is a property of the vehicle that day).

**Data.** The simulator has a hidden "true" process (documented in `risk.py`: zone base congestion
NW .15 / NE .35 / SW .10 / SE .25, +.30 at rush hour, +.15 rain / +.30 storm; travel-time multiplier
1 + .45·congestion + weather + .25·poor vehicle + .20·fatigue + noise; delay = > 1.35× planned).
The network never sees these formulas. We run the trip simulator 5,000 times (≥ 2,000 required)
and estimate **every CPT by counting** with +1 Laplace smoothing.

**Inference.** Exact: pgmpy VariableElimination (allowed). Ours: rejection sampling (prior sampling
top-down, discard samples that disagree with the evidence), compared at 1,000 and 100,000 samples.
Explaining away: P(poor vehicle | delay) rises above the prior, then falls back when congestion is
also observed (congestion "explains" the delay).

**Risk-aware cost.** c' = c · (1 + λ · P(delay | zone(cell), rush hour, weather)), λ = 1.35. The
planner (and C2) uses c'. Example route change: `results/proj_t3_route_change.png`.

## 5. Task 4 — control tower (`src/project/tower.py`) and dispatcher (`src/project/dispatcher.py`)
**Daily loop.** Orders + weather → scheduler (C0 greedy / C1, C2 CSP) → trips start at their slot
(or when the vehicle is back) → each trip routed by the planner (risk-aware in C2) → on a common
clock each step takes terrain cost × the hidden multiplier; slips (p = 0.12) trigger replanning;
the rival moves one cell every 5 time units toward the address a vehicle is about to serve, steals
undelivered parcels there (then lies low for half a slot), blocks vehicles, and opens the dam once
when a vehicle is about to cross a ford. At each disruption slot the event is applied and the
**unstarted** parcels are scheduled again (parcels that can no longer meet their window are scheduled
late; their real window still decides on-time).
**Configurations.** C0 OEL planner only (greedy loading in release order, ignores window ends, trip
time, charging and the twist rule) · C1 = C0 + CSP · C2 = C1 + risk-aware costs. Same days for all.
**Dispatcher.** Claude (`claude-haiku-5-5`, env `OEL_MODEL`) with `plan_route`, `simulate`,
`reschedule`, `query_risk`. Validation layer: stop ids S1–S16, zones (NW/NE/SW/SE or
north/south/east/west), slot 0–7, weather, configuration C0–C2, event type and target ranges,
unknown arguments. Errors go back to the model as observations. Responses cached in
`results/llm_cache.json`; traces in `results/proj_llm_traces/`.

## 6. Modelling choices to state honestly
* The rival in the daily loop is a fast greedy blocker (one step per 5 time units, toward the next
  target address); the full Alpha-Beta rival (depth 5) is used in Task 1, where the game is studied.
* The delay "truth" is synthetic; the network learns it from data, so its CPTs differ slightly
  from the truth (e.g. fatigue really grows with the slot, but the network only sees rush hour).
* Rival thefts are frequent (≈ 11–14 parcels/day) — the stealing twist is strong; all three
  configurations face the same rival on the same days.
