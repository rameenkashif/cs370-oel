# OEL report handoff — "Autonomous Delivery Agent: Modelling and Route Planning" (instance 6a18af32)

For: a Claude session (or a group member) writing the **OEL** report. Read this file, then the
handout `docs/OEL_handout.pdf`. Every number must come from `results/*.json` (regenerate with
`python run_all.py oel`); the numbers below are from the last run and timings vary by machine.
Ready-made tables: `docs/report/oel_tables.md` (Markdown) and `docs/report/oel_tables.tex` (LaTeX).

> **The OEL handout was revised.** The new OEL covers only Parts A (modelling), B (search) and
> C (experiments). The rival, Minimax/Alpha-Beta, slip/replanning and the LLM dispatcher now belong
> to the **semester project** report (see `PROJECT_REPORT_HANDOFF.md`). If an earlier OEL draft
> (Word) contains rival / LLM sections, **move them to the project report**. (The earlier
> 20-request LLM run is kept as legacy evidence: `results/part_d_llm.json`, `docs/part_d_llm.md`.)

## 1. Deliverable (handout §6–7)
- **4–6 pages, IEEE format** (Word or LaTeX IEEEtran): PEAS and environment analysis, search
  formulation, heuristic and its proof, results.
- **Stamp** `Rameen Kashif (456834) | Manal Aslam (465734) | Zainab Ali Bangash (486688)` on every
  table, plot and figure (all PNGs already carry it in the footer) and under the title.
- Rubric: Conceptual 20 (PEAS, environment, agent type, heuristic proof) · Implementation 30
  (from-scratch algorithms, twist integration, own heuristic) · Model selection 20 (heuristic
  design, baselines, justification) · Deployment/UI 15 (one command, route visualisation, stamp) ·
  Documentation 15 (report quality, CIs, ablation).

## 2. Suggested structure and page budget (≈ 5 pages)
| § | Content | Pages | Sources |
|---|---|---|---|
| I | Introduction + instance (map figure) | 0.5 | §3 below, `results/instance_map.png` or `oel_c_routes.png` |
| II | Part A: cost map + speed-up, PEAS, environment, agent type + reflex example | 1.0 | `docs/part_a_analysis.md`, `part_a_benchmark.json` |
| III | Part B: formulation, algorithms, heuristic + proof, baselines, inadmissible, IDS memory | 2.0 | `docs/part_b_heuristic.md`, `part_b_search.json` |
| IV | Part C: 25-scenario comparison with CIs, route visualisation, ablation | 1.2 | `oel_c_experiments.json`, `oel_c_*.png` |
| V | Conclusion + reproducibility (`python run_all.py oel`) | 0.3 | — |

Figures (≤ 5): `oel_c_routes.png` (map + 3 routes — also serves as the instance figure),
`part_b_heuristics.png`, `part_b_memory.png`, `oel_c_tierF.png` (or `oel_c_tierS.png`),
`oel_c_ablation.png`.

## 3. Handout §3 "Your instance" — what to state
1. **Generated city:** `python oel_instance.py 456834 465734 486688` → id 6a18af32, 23×23, density
   0.24 (111 blocked), terrain road 1 / grass 2 / mud 3 / ford 8 (36 fords), depot (8,7), stops
   S1 (21,5), S2 (0,1), S3 (22,17), S4 (15,18) — S3 is itself a ford. Rival (blocker, depth 5) and
   slip (0.12) exist in the instance but are used in the project.
2. **Two assigned twists:** teleport tunnels — we place 3 pairs seeded from the instance hash,
   (0,5)↔(9,2), (12,0)↔(13,10), (12,4)↔(12,17), cost 1 per jump (changes the **transition model**:
   new TUNNEL action). Rival steals parcels — a stolen stop is removed from the goal (**state**:
   `done_mask` = delivered *or stolen*).
3. **Third twist (approved):** rival-triggered flooding — one dam opening closes all fords for
   F = 15 steps. In the search problem it changes the **state** (`flood_left` countdown) and the
   **successor function** (fords closed, WAIT allowed while flooded, tunnel (0,5) closed).
4. **Own heuristic:** `h_tunnel_mst` (§5) — not a textbook heuristic.
5. **Stamp:** on every output.
6. **Viva live change:** `load_world(**overrides)` and the dashboard sidebar change slip, a stop,
   terrain costs, twist flags, flood duration; `python run_all.py oel` reruns in ~2 minutes.

## 4. Part A — Problem modelling (handout §4 Part A, items 1–4)
- **A1 vectorised cost map vs loop** (`part_a_benchmark.json`): lookup-table indexing with NumPy.
  Last run: **6.1× at 23×23**, 15× at 46×46, 29× at 92×92 (larger grids vary with cache effects —
  quote the JSON). Figure `part_a_benchmark.png`.
- **A2 PEAS with both twists** and **A3 environment classification**: `docs/part_a_analysis.md`
  (tables ready). Note: in the OEL search, the environment is treated as deterministic and the
  rival as passive; slip and the active rival are the project's job — say so in one sentence.
- **A4 agent type + reflex example**: utility/goal-based; the doc now has a computed example:
  a reflex agent ("step toward the nearest stop") delivers **1 of 4** parcels and then **oscillates
  forever between (1,2) and (2,2)** (200 steps, cost 968), while A\* delivers all 4 for **111**
  and starts by moving *away* from the nearest stop. Also mentions all four agent types the
  handout lists (simple reflex, model-based, goal-based, utility-based).

## 5. Part B — Search (handout §4 Part B, items 1–5)
- **B1** BFS, UCS, DLS, IDS, Greedy, A\* (+ weighted A\*) from scratch: `src/search.py`.
- **B2 formulation** (`docs/part_b_heuristic.md` §1): state `(pos, done_mask, flood_left)`;
  actions N/S/E/W (cost of the cell entered), TUNNEL (1), WAIT (1, only while flooded); goal
  mask = 1111₂. State space ≤ 529 × 16 × (F+1).
- **B3 heuristic + proof + consistency + baselines** (`docs/part_b_heuristic.md`):
  h = min d\*(pos, R) + MST_d\*(R), d\* = relaxed distance on stops + tunnel mouths (Manhattan×c_min
  edges + cost-1 tunnel edges). Admissible (relaxation + spanning-path argument) and **consistent:
  0 violations on every edge of the whole state space** (418 cells × 16 masks). Our first design
  (MST over {pos} ∪ R) had **674 violations** — good viva point.
  Results, full tour (Table B3): ours A\* = **111** (optimal) with **3436** expanded vs UCS 5187;
  baselines `nearest` and `farthest` return **116** (inadmissible: a tunnel jump costs 1 but covers
  11–13 Manhattan units); sampled check (150 states): ours never exceeds h\*, baselines do (max
  h/h\* = 1.061). Report nodes, runtime, memory and cost for each (Table B3).
- **B4 faster but inadmissible** (Table B5): **WA\* w=3 → 119 (+7.2 %) with 95 expanded (36×
  fewer)**; Greedy → 132 (+18.9 %) with 64 expanded; sum-of-d\* → 113 (+1.8 %).
- **B5 IDS under a memory limit** (Table B6, `part_b_memory.png`): with a cap of 100 stored nodes
  on depot→S4, **A\* fails and IDS succeeds** (stores ≤ 60 nodes: only the current path and its
  successor lists; revisits avoided by checking each child against the set of states on the
  current path). IDS is exponential in depth (1.47 M expansions for the 17-move S1 leg) and cannot
  finish the 61-move full tour (Table B2).

## 6. Part C — Experiments (handout §4 Part C, items 1–5)
- **C1 one command:** `python run_all.py oel` (or `python run_all.py` for everything).
- **C2 all algorithms on the instance + ≥ 20 random scenarios, mean ± 95 % CI**
  (`oel_c_experiments.json`, Tables C2a/C2b, figures `oel_c_tierS.png`, `oel_c_tierF.png`).
  Scenarios are seeded from the CMS-ID hash. Two tiers, **say why**: IDS/DLS are exponential in
  depth, so all six algorithms run on 25 *short* scenarios (random start, one stop 8–12 moves away);
  25 *full* scenarios (depot + 4 random reachable stops) run BFS, UCS, Greedy, A\*, WA\*.
  Last run (cost / nodes expanded):
  | tier | BFS | UCS | DLS | IDS | Greedy | A\* | WA\* |
  |---|---|---|---|---|---|---|---|
  | short (25) | 22.1 / 114 | **17.2** / 137 | 22.1 / 2283 | 22.1 / 7197 | 22.4 / **11** | **17.2** / 45 | — |
  | full (25) | 84.4 / 3606 | **68.4** / 3762 | — | — | 89.6 / **65** | **68.4** / 1443 | 69.7 / 260 |
  Message: UCS and A\* are always optimal; A\* expands ~60 % fewer nodes than UCS; BFS/IDS/DLS
  minimise steps not cost (~+28 %); Greedy is fastest but ~+30 % cost; IDS uses the least memory
  (≈ 3.5 KB) but the most time. Runtime and peak memory columns are in the table.
- **C3 route visualisation (≥ 2 algorithms):** `oel_c_routes.png` — A\* (111, 61 steps), BFS
  (132, 51 steps) and Greedy (132) drawn on the pixel map; A\* uses two tunnels.
- **C4 ablation** (Table C4, `oel_c_ablation.png`, 30 random stop sets): removing the tunnel edges
  from our heuristic (`mst_plain`) expands fewer nodes (1360 vs 1639) but returns a **suboptimal
  tour in 6/30 sets** (mean gap 0.63) → the tunnel component is what keeps it admissible; Manhattan
  `nearest` expands 2861 and is also suboptimal 6/30; UCS 3854.
- **C5 report**: this file.

## 7. Files
`src/world.py`, `src/problem.py`, `src/search.py`, `src/heuristics.py`; experiments
`part_a_benchmark.py`, `part_b_search.py`, `oel_c_experiments.py`; docs `part_a_analysis.md`,
`part_b_heuristic.md`; tests `tests/test_core.py` (A\* = UCS, admissible, consistent, tunnels, flood).

## 8. Checklist
- [ ] 4–6 pages IEEE, stamp under the title and on every figure/table.
- [ ] PEAS (both twists), environment classification, agent type with the city example.
- [ ] Formulation, six algorithms, heuristic proof (admissible + consistency check, 0 violations).
- [ ] Baselines compared on nodes, runtime, memory, cost; inadmissible case with gap; IDS memory limit.
- [ ] ≥ 20 random scenarios with mean ± 95 % CI; route visualisation of ≥ 2 algorithms; ablation.
- [ ] Every number matches `results/*.json` after the final `python run_all.py oel`.
- [ ] No rival / LLM sections (they are in the project report).
