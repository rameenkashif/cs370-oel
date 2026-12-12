"""Dashboard (OEL + semester project).  Run:  streamlit run app.py

Tab "Route planner & rival": pixel-art city, any OEL search algorithm, the courier vs the
                             blocker (project Task 1); Plan / Step / Run episode / Reset.
Tab "Control tower":         one simulated day (Task 4): schedule, vehicle routes, rival,
                             disruptions, risk overlay, metrics; C0 / C1 / C2.
Tab "Risk network":          the Bayesian network (Task 3): CPTs, any query, risk map.
Tab "AI dispatcher":         Claude with plan_route / simulate / reschedule / query_risk (Task 4).
The sidebar changes the viva parameters for every tab.
"""
from __future__ import annotations
import json, os

import matplotlib
matplotlib.use("Agg")
import streamlit as st  # noqa: E402

from src.world import load_world, STAMP, ROOT  # noqa: E402
from src.problem import DeliveryProblem  # noqa: E402
from src.search import solve, ALGORITHMS  # noqa: E402
from src.heuristics import make_heuristic, HEURISTICS  # noqa: E402
from src.simulator import Simulator, scenario  # noqa: E402
from src.game import initial_state  # noqa: E402
from src.pixel_map import draw_map, sprite_image  # noqa: E402
from src.llm_agent import make_client, NoCachedResponse, DEFAULT_MODEL  # noqa: E402
from src.project.config import load_project, ZONES  # noqa: E402
from src.project.risk import RiskModel, WEATHER  # noqa: E402
from src.project.tower import ControlTower  # noqa: E402
from src.project.dispatcher import run_project_request  # noqa: E402

st.set_page_config(page_title="CS-370 OEL delivery agent", layout="wide", page_icon="🚚")

# ---------------------------------------------------------------- game styling
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Press+Start+2P&display=swap');
.pixel-title {font-family:'Press Start 2P', monospace; font-size:34px; line-height:1.4;
  text-shadow: 4px 4px 0 #1b1b1f; letter-spacing:2px; margin:0.2rem 0 0.4rem 0;}
.pixel-sub {font-family:'Press Start 2P', monospace; font-size:11px; color:#2f7d32;}
.stamp {font-family:'Press Start 2P', monospace; font-size:10px; background:#1b1b1f;
  color:#f7e26b; padding:8px 10px; border:3px solid #6abe30; display:inline-block;}
.panel {font-family:'Press Start 2P', monospace; font-size:10px; line-height:2;
  background:#e9e5dc; border:4px solid #8d8d8d; box-shadow:4px 4px 0 #1b1b1f;
  padding:12px 14px; margin-bottom:12px; color:#1b1b1f;}
.panel b {color:#c62828;}
div.stButton > button {font-family:'Press Start 2P', monospace; font-size:10px;
  background:#6abe30; color:white; border:3px solid #1b1b1f; border-radius:0;
  box-shadow:3px 3px 0 #1b1b1f;}
div.stButton > button:hover {background:#4e9a22; color:#f7e26b; border-color:#1b1b1f;}
</style>""", unsafe_allow_html=True)

COLS = ["#e23b3b", "#c8b88a", "#f2c94c", "#5fa8a0"]
title = "DELIVERY QUEST"
letters = "".join(f'<span style="color:{COLS[i % 4]}">{ch}</span>' for i, ch in enumerate(title))
st.markdown(f'<div class="stamp">{STAMP}</div>', unsafe_allow_html=True)
st.markdown(f'<div class="pixel-title">{letters}</div>'
            '<div class="pixel-sub">CS-370 OEL · instance 6a18af32 · courier vs. blocker</div>',
            unsafe_allow_html=True)

base = load_world()

# ---------------------------------------------------------------- sidebar
sb = st.sidebar
sb.header("Planner")
algorithm = sb.selectbox("Algorithm", ALGORITHMS, index=ALGORITHMS.index("astar"))
heuristic = sb.selectbox("Heuristic", list(HEURISTICS), index=0)
agent = sb.selectbox("Agent policy", ["planner", "alphabeta"], index=1)
agent_depth = sb.slider("Agent search depth (alphabeta)", 1, 5, 3)
flood_aware = sb.checkbox("Flood-aware planner (avoid fords while dam unused)", False)

sb.header("World / twists")
slip = sb.slider("Slip probability", 0.0, 0.6, float(base.slip_probability), 0.01)
flood_duration = sb.slider("Flood duration F", 0, 40, base.flood_duration)
flood_enabled = sb.checkbox("Flooding twist", True)
dam_enabled = sb.checkbox("Rival may open the dam", True)
steal_enabled = sb.checkbox("Rival steals parcels", True)
rival_on = sb.checkbox("Rival active", True)
rival_depth = sb.slider("Rival search depth", 1, 6, base.rival_depth)
scen = sb.number_input("Scenario (rival start + slip seed); -1 = default", -1, 999, -1)

sb.header("Edit a stop")
stops = list(base.stops)
which = sb.selectbox("Stop", [f"S{i + 1}" for i in range(len(stops))])
k = int(which[1:]) - 1
r_ = sb.number_input("row", 0, base.n - 1, stops[k][0], key=f"r{k}")
c_ = sb.number_input("col", 0, base.n - 1, stops[k][1], key=f"c{k}")
stops[k] = (int(r_), int(c_))

params = dict(slip_probability=slip, flood_duration=flood_duration, flood_enabled=flood_enabled,
              dam_enabled=dam_enabled, steal_enabled=steal_enabled, rival_depth=rival_depth,
              delivery_stops=stops)
key = (tuple(sorted((k2, str(v)) for k2, v in params.items())), algorithm, heuristic, agent,
       agent_depth, flood_aware, rival_on, scen)


def build():
    try:
        w = load_world(**params)
    except ValueError as e:
        st.error(f"Invalid stop: {e}")
        st.stop()
    seed = 7
    if scen >= 0:
        sc = scenario(w, int(scen))
        w.rival_start, seed = sc["rival_start"], sc["sim_seed"]
    sim = Simulator(w, agent=agent, seed=seed, rival=rival_on, agent_depth=agent_depth,
                    heuristic=heuristic, flood_aware=flood_aware)
    return w, sim


if st.session_state.get("key") != key:
    st.session_state.key = key
    st.session_state.w, st.session_state.sim = build()
    st.session_state.route = None
    st.session_state.search = None
    st.session_state.llm = None
w, sim = st.session_state.w, st.session_state.sim


def legend():
    items = [("Courier (agent)", sprite_image("agent")), ("Raccoon (rival)", sprite_image("rival")),
             ("Stop to deliver", sprite_image("pin")),
             ("Delivered", sprite_image("pin", {"r": "E", "R": "g"})),
             ("Stolen", sprite_image("pin", {"r": "Q", "R": "l"})), ("Depot", sprite_image("house")),
             ("Wall (tree / rock)", sprite_image("tree"))]
    cols = st.columns(len(items))
    for col, (label, img) in zip(cols, items):
        col.image(img, width=36)
        col.caption(label)
    st.caption("Tiles: dark asphalt = road (cost 1) · green = grass (2) · brown = mud (3) · "
               "light blue = ford (8), dark blue with foam = flooded · purple portals = tunnels (1 per jump). "
               "Yellow dashed line = route from 'Plan route'; red line = the agent's current plan.")


tab_game, tab_tower, tab_risk, tab_llm = st.tabs(
    ["🗺️  Route planner & rival", "🏙️  Control tower", "🎲  Risk network", "🤖  AI dispatcher (Claude)"])

sb.header("Project")
lam = sb.slider("Risk factor lambda", 0.0, 3.0, 1.35, 0.05)
trip_budget = sb.slider("Trip budget (CSP constraint d)", 60, 140, 94)


@st.cache_resource(show_spinner="Fitting the Bayesian network from 5,000 simulator runs...")
def project_env(param_key: str, lam: float, trip_budget: int):
    w_p, cfg_p = load_project(load_world(**params), risk_lambda=lam, trip_budget=trip_budget)
    return w_p, cfg_p, RiskModel(w_p, cfg_p)


w_p, cfg_p, rm = project_env(str(key), lam, trip_budget)
addr_pins = [(a, f"S{i + 1}") for i, a in enumerate(cfg_p.addresses)]

# ================================================================= tab 1: game
with tab_game:
    b1, b2, b3, b4 = st.columns(4)
    if b1.button("PLAN ROUTE"):
        s = sim.s
        p = DeliveryProblem(w, s.agent, w.stops, done_mask=s.delivered | s.stolen, flood_left=s.flood_left)
        res = solve(p, algorithm, make_heuristic(heuristic, p), measure_memory=True)
        st.session_state.search = res
        st.session_state.route = [x[0] for x in res.path] if res.success else None
    if b2.button("STEP"):
        if not sim.plan:
            sim.make_plan()
        sim.step()
    if b3.button("RUN EPISODE"):
        if not sim.plan:
            sim.make_plan()
        while sim.step():
            pass
    if b4.button("RESET"):
        st.session_state.w, st.session_state.sim = build()
        st.session_state.route = None
        w, sim = st.session_state.w, st.session_state.sim

    s = sim.s
    left, right = st.columns([3, 2])
    plan_cells = sim.log.plans[-1][1] if sim.log.plans else None
    left.pyplot(draw_map(w, s, route=st.session_state.route, plan=plan_cells,
                         trail=[x.agent for x in sim.log.states], rival=bool(sim.rival)))
    with right:
        names = lambda m: ", ".join(f"S{i + 1}" for i in range(len(w.stops)) if m >> i & 1) or "—"
        flood_txt = f"<b>FLOODED</b> {s.flood_left} steps left" if s.flood_left else (
            "dam used, water gone" if s.dam_used else "dam ready (unused)")
        st.markdown(f"""<div class="panel">
            TIME&nbsp;&nbsp;&nbsp; {s.t}<br>COST&nbsp;&nbsp;&nbsp; {s.cost:g}<br>
            DELIVERED {names(s.delivered)}<br>STOLEN&nbsp;&nbsp;&nbsp; {names(s.stolen)}<br>
            DAM&nbsp;&nbsp;&nbsp;&nbsp; {flood_txt}<br>
            COURIER {s.agent}<br>RACCOON {s.rival}</div>""", unsafe_allow_html=True)
        if sim.done():
            r = sim.result()
            msg = {"win": "🏆 YOU WIN", "draw": "🤝 DRAW", "loss": "💀 RIVAL WINS"}[r["outcome"]]
            st.success(f"{msg} — delivered {r['delivered']}, stolen {r['stolen']}, cost {r['cost']:g}, "
                       f"slips {r['slips']}, replans {r['replans']}")
        res = st.session_state.search
        if res is not None:
            st.markdown("**Last search**")
            st.json(res.summary())
        st.markdown("**Event log**")
        st.text("\n".join(f"t={t}: {e}" for t, e in sim.log.events[-20:]) or "—")
    legend()

# ================================================================= tab 2: control tower
with tab_tower:
    st.markdown("""<div class="panel">One simulated <b>day</b>: the scheduler assigns parcels to
        (vehicle, slot), the OEL planner routes every trip, vehicles slip, the raccoon steals and blocks,
        and the instance's <b>disruptions</b> trigger rescheduling. <b>C0</b> planner only · <b>C1</b> + CSP ·
        <b>C2</b> + risk-aware costs.</div>""", unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    day = c1.number_input("Day (seed)", 0, 999, 1)
    conf = c2.selectbox("Configuration", ["C2", "C1", "C0"])
    disrupt = c3.checkbox("Disruptions", True)
    show_risk = c4.checkbox("Risk overlay", False)
    if st.button("RUN DAY"):
        with st.spinner("Simulating the day..."):
            ct = ControlTower(w_p, cfg_p, rm, conf, day=int(day), disruptions=disrupt)
            ct.run()
            st.session_state.tower = ct
    ct = st.session_state.get("tower")
    if ct is not None:
        m = ct.metrics()
        left, right = st.columns([3, 2])
        with left:
            s0 = initial_state(w_p)._replace(rival=ct.rival)
            fig = draw_map(w_p, s0, rival=True, addresses=addr_pins, closed=sorted(ct.closed),
                           overlay=rm.risk_map(True, ct.weather) if show_risk else None,
                           title=f"Day {ct.day_idx}, {ct.config}, weather {ct.weather}")
            ax = fig.axes[0]
            for veh, col in zip(ct.vehicles, ["#ffd60a", "#4cc9f0", "#f72585", "#80ed99", "#ff9f1c"]):
                cells = [c for _, c in veh.trail]
                if cells:
                    ax.plot([c for _, c in cells], [r for r, _ in cells], "-", c=col, lw=1.5, alpha=.85,
                            label=f"vehicle {veh.vid}")
            rt = ct.rival_trail
            ax.plot([c for _, c in rt], [r for r, _ in rt], ":", c="#c62828", lw=1.4, label="raccoon")
            ax.legend(loc="lower left", fontsize=7)
            st.pyplot(fig)
        with right:
            st.markdown(f"""<div class="panel">ON TIME&nbsp; {m['on_time']}/{m['parcels']} ({m['on_time_rate']:.0%})<br>
                DELIVERED {m['delivered']}<br>STOLEN&nbsp;&nbsp;&nbsp; {m['stolen']}<br>
                LATE/LEFT {m['undelivered']}<br>ROUTE COST {m['route_cost']:g}<br>
                INTERCEPTIONS {m['interceptions']} ({m['thefts']} thefts, {m['blocks']} blocks)<br>
                RESCHEDULES {m['reschedules']} · DAM {'used' if m['dam_used'] else 'unused'}</div>""",
                        unsafe_allow_html=True)
            st.markdown("**Scheduling runs**")
            st.dataframe([{k: s_[k] for k in ("t", "reason", "method", "success", "tried", "time_s")}
                          for s_ in m["schedules"]], hide_index=True)
            st.markdown("**Event log**")
            st.text("\n".join(f"t={t}: {e}" for t, e in ct.events if "DISRUPTION" in e or "dam" in e
                              or "intercept" in e)[:3000] or "—")
        st.markdown("**Schedule as driven** (bars = trips; colour = slot; label = parcels delivered on that trip)")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(11, 1.2 + 0.6 * cfg_p.fleet_size))
        cmap = plt.get_cmap("tab10")
        for ex in ct.executed:
            end = ex["end"] if ex["end"] is not None else ct.t
            done = sum(1 for p in ex["pids"] if p in ct.delivered)
            ax.barh(ex["vehicle"], end - ex["start"], left=ex["start"], color=cmap(ex["slot"] % 10),
                    edgecolor="#1b1b1f")
            ax.text(ex["start"] + (end - ex["start"]) / 2, ex["vehicle"], f"s{ex['slot']}:{done}/{len(ex['pids'])}",
                    ha="center", va="center", fontsize=7)
        for s_ in range(cfg_p.horizon_slots + 1):
            ax.axvline(s_ * cfg_p.slot_len, c="#999", lw=0.6)
        ax.set_yticks(range(cfg_p.fleet_size), [f"vehicle {v}" for v in range(cfg_p.fleet_size)])
        ax.invert_yaxis(); ax.set_xlabel("time (slot boundaries in grey)")
        fig.text(0.5, 0.01, STAMP, ha="center", fontsize=7)
        st.pyplot(fig)

# ================================================================= tab 3: risk network
with tab_risk:
    st.markdown(f"""<div class="panel">Bayesian network learned by counting over {len(rm.records):,}
        simulator runs. Exact answers come from pgmpy variable elimination; you can compare them with our
        own <b>rejection sampling</b>. Risk-aware cost = c × (1 + {cfg_p.risk_lambda} × P(delay)).</div>""",
                unsafe_allow_html=True)
    import os as _os
    left, right = st.columns([1, 1])
    with left:
        net = _os.path.join(ROOT, "results", "proj_t3_network.png")
        if _os.path.exists(net):
            st.image(net)
        node = st.selectbox("Show the CPT of", list(rm.parents))
        rows = []
        for combo, dist in rm.cpts[node].items():
            r = {p: v for p, v in zip(rm.parents[node], combo)}
            r.update({f"P({x})": round(px, 3) for x, px in dist.items()})
            rows.append(r)
        st.dataframe(rows, hide_index=True)
    with right:
        st.markdown("**Ask the network**")
        qvar = st.selectbox("Query variable", list(rm.parents), index=list(rm.parents).index("Delay"))
        qval = st.selectbox("Value", rm.states[qvar], index=len(rm.states[qvar]) - 1)
        ev = {}
        for n_ in rm.parents:
            if n_ == qvar:
                continue
            v_ = st.selectbox(f"Evidence: {n_}", ["(unknown)"] + rm.states[n_], key=f"ev_{n_}")
            if v_ != "(unknown)":
                ev[n_] = v_
        exact = rm.exact(qvar, qval, ev)
        st.success(f"Exact P({qvar}={qval} | {ev or 'no evidence'}) = {exact:.4f}")
        n_s = st.select_slider("Rejection samples", [1_000, 10_000, 100_000], 10_000)
        if st.button("RUN REJECTION SAMPLING"):
            import numpy as _np
            est, acc = rm.rejection(qvar, qval, ev, n_s, _np.random.default_rng(0))
            st.info(f"Rejection sampling: {est:.4f} from {acc:,} accepted samples (|error| = {abs(est - exact):.4f})")
        rush_q = st.checkbox("Risk map: rush hour", True)
        wx_q = st.selectbox("Risk map: weather", WEATHER, index=1)
        st.pyplot(draw_map(w_p, initial_state(w_p), rival=False, addresses=addr_pins,
                           overlay=rm.risk_map(rush_q, wx_q), title="P(delay) overlay"))

# ================================================================= tab 4: LLM dispatcher
with tab_llm:
    st.markdown("""<div class="panel">Type a request in plain English. Claude calls the control tower's
        tools (<b>plan_route</b>, <b>simulate</b>, <b>reschedule</b>, <b>query_risk</b>). The <b>validation
        layer</b> checks every call against the instance before it runs.</div>""", unsafe_allow_html=True)
    client = make_client()
    model = os.environ.get("OEL_MODEL", DEFAULT_MODEL)
    if client is None:
        st.warning("No ANTHROPIC_API_KEY found, so only answers already saved in results/llm_cache.json can "
                   "be shown. Add the key as a Codespaces secret (or export it) and restart the app.")
    else:
        st.caption(f"Model: {model}")
    reqs = json.load(open(os.path.join(ROOT, "experiments", "project_requests.json")))["requests"]
    choice = st.selectbox("Example requests (the 10 used in Task 4)",
                          ["— write my own —"] + [f"{r['id']}. {r['text']}" for r in reqs])
    default = "" if choice.startswith("—") else choice.split(". ", 1)[1]
    text = st.text_area("Request", value=default, height=80,
                        placeholder="e.g. Is the east corridor risky during the evening rush?")
    validate = st.checkbox("Use the validation layer", True)
    if st.button("ASK CLAUDE") and text.strip():
        with st.spinner("Claude is working..."):
            try:
                st.session_state.llm = run_project_request(text.strip(), w_p, cfg_p, rm, validate=validate,
                                                           client=client, model=model)
            except NoCachedResponse:
                st.session_state.llm = None
                st.error("No saved answer for this request and no API key set (see above).")
            except RuntimeError as e:
                st.session_state.llm = None
                st.error(str(e))
    run = st.session_state.get("llm")
    if run:
        left, right = st.columns([3, 2])
        with right:
            st.markdown("**Claude's answer**")
            st.info(run["final"] or "(no final answer)")
            blocked = [c for c in run["calls"] if c.get("validation_errors")]
            if blocked:
                st.markdown("**Caught by validation**" if validate else "**Invalid arguments (not blocked)**")
                for c in blocked:
                    st.code(f"{c['tool']}({json.dumps(c['args'])})\n→ " + "\n→ ".join(c["validation_errors"]))
        with left:
            st.pyplot(draw_map(w_p, initial_state(w_p), plan=run.get("route"), rival=False,
                               addresses=addr_pins, title="Route from plan_route (if any)"))
        st.markdown("### ReAct trace (Thought → Action → Observation)")
        for step in run["trace"]:
            if step["type"] == "Thought":
                with st.chat_message("assistant"):
                    st.markdown(f"**Thought (Reason):** {step['text']}")
            elif step["type"] == "Action":
                with st.chat_message("user", avatar="🛠️"):
                    st.markdown(f"**Action (Act):** `{step['tool']}({json.dumps(step['args'])})`")
            else:
                with st.chat_message("user", avatar="👁️"):
                    st.markdown("**Observation (Sense):**")
                    st.json(step["result"], expanded=False)

st.markdown(f'<div class="stamp">{STAMP}</div>', unsafe_allow_html=True)
