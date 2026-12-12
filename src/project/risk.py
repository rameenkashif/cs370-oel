"""Task 3: delivery risk.

1. A hidden "true" delay process drives the simulator (weather, rush hour, zone congestion, the
   instance's two extra causes, noise). The Bayesian network never sees these formulas.
2. We run the trip simulator `cfg.bn_samples` (>= 2000) times and estimate every CPT by
   counting (with +1 Laplace smoothing).
3. Exact inference with pgmpy's VariableElimination; our own rejection sampling to compare.
4. Risk-aware costs: c' = c * (1 + lambda * P(delay | zone, rush hour, weather)).

Network (7 nodes):  Weather -> Congestion <- RushHour,  Zone -> Congestion,
                    Congestion -> Delay <- Weather,  extra causes -> Delay  (each with its own parent)
"""
from __future__ import annotations
import itertools, warnings

import numpy as np

from src.project.config import ZONES, zone_of

warnings.filterwarnings("ignore", category=FutureWarning)

WEATHER = ["clear", "rain", "storm"]
P_WEATHER = [0.6, 0.3, 0.1]
ZONE_BASE = {"NW": 0.15, "NE": 0.35, "SW": 0.10, "SE": 0.25}   # NE = downtown / east corridor
WEATHER_CONG = [0.0, 0.15, 0.30]
WEATHER_DELAY = [0.0, 0.08, 0.20]
CONG_EFFECT = 0.45
DELAY_THRESHOLD = 1.35        # a leg is "delayed" if it takes > 1.35x its planned time
NOISE_SD = 0.10

# The five possible extra causes (the instance picks two). Each: node name, states, parent in
# the network, true probability of the "bad" state given the context, and effect on travel time.
CAUSES = {
    "vehicle_condition": {"node": "VehicleCondition", "states": ["good", "poor"], "parent": None,
                          "effect": 0.25},
    "driver_fatigue": {"node": "DriverFatigue", "states": ["low", "high"], "parent": "RushHour",
                       "effect": 0.20},
    "roadworks": {"node": "Roadworks", "states": ["no", "yes"], "parent": "Zone", "effect": 0.30},
    "sensor_outage": {"node": "SensorOutage", "states": ["no", "yes"], "parent": "Weather", "effect": 0.20},
    "public_event": {"node": "PublicEvent", "states": ["no", "yes"], "parent": "RushHour", "effect": 0.40},
}


def true_cause_prob(cause: str, ctx: dict) -> float:
    """Hidden truth: P(bad state) for an extra cause in context ctx (slot, rush, zone, weather, vehicle)."""
    if cause == "vehicle_condition":
        return [0.15, 0.20, 0.35, 0.25, 0.25, 0.25][ctx["vehicle"] % 6]   # older vehicles break more
    if cause == "driver_fatigue":                                        # grows over the day
        return min(0.9, 0.10 + 0.04 * ctx["slot"] + 0.15 * ctx["rush"])
    if cause == "roadworks":
        return {"NW": 0.10, "NE": 0.20, "SW": 0.15, "SE": 0.10}[ctx["zone"]]
    if cause == "sensor_outage":
        return [0.05, 0.10, 0.25][ctx["weather"]]
    if cause == "public_event":
        return 0.08 + 0.12 * ctx["rush"]
    raise ValueError(cause)


def true_congestion_prob(zone: str, rush: bool, weather: int) -> float:
    return float(np.clip(ZONE_BASE[zone] + 0.30 * rush + WEATHER_CONG[weather], 0.0, 0.95))


def travel_multiplier(congested: bool, weather: int, bad_causes: dict, noise: float) -> float:
    """Actual time / planned time for a leg."""
    m = 1.0 + CONG_EFFECT * congested + WEATHER_DELAY[weather] + noise
    m += sum(CAUSES[c]["effect"] * bad for c, bad in bad_causes.items())
    return max(0.5, m)


# ---------------------------------------------------------------- day conditions for the simulator
def sample_day(cfg, rng) -> dict:
    """One simulated day: weather, congestion per (zone, slot), extra-cause states per (vehicle, slot)."""
    weather = int(rng.choice(3, p=P_WEATHER))
    H = cfg.horizon_slots
    cong = {(z, s): bool(rng.random() < true_congestion_prob(z, s in cfg.rush_slots, weather))
            for z in ZONES for s in range(H)}
    causes = {}
    for v in range(cfg.fleet_size):
        day_poor = None
        for s in range(H):
            for z in ZONES:
                ctx = {"slot": s, "rush": s in cfg.rush_slots, "zone": z, "weather": weather, "vehicle": v}
                for c in cfg.bn_extra_causes:
                    if c == "vehicle_condition":          # condition is fixed for the whole day
                        if day_poor is None:
                            day_poor = bool(rng.random() < true_cause_prob(c, ctx))
                        causes[(v, s, z, c)] = day_poor
                    else:
                        causes[(v, s, z, c)] = bool(rng.random() < true_cause_prob(c, ctx))
    return {"weather": weather, "cong": cong, "causes": causes}


def step_multiplier(cfg, day: dict, v: int, slot: int, zone: str, noise: float = 0.0) -> float:
    s = min(slot, cfg.horizon_slots - 1)
    bad = {c: day["causes"][(v, s, zone, c)] for c in cfg.bn_extra_causes}
    return travel_multiplier(day["cong"][(zone, s)], day["weather"], bad, noise)


# ---------------------------------------------------------------- the trip simulator (data for the BN)
def simulate_trips(w, cfg, n: int, rng, planner=None) -> list:
    """Run n simulated delivery legs and record the discrete variables of the network."""
    from src.project.api import Planner
    planner = planner or Planner(w)
    recs = []
    for _ in range(n):
        weather = int(rng.choice(3, p=P_WEATHER))
        slot = int(rng.integers(cfg.horizon_slots))
        rush = slot in cfg.rush_slots
        v = int(rng.integers(cfg.fleet_size))
        a = cfg.addresses[int(rng.integers(len(cfg.addresses)))]
        zone = zone_of(a, w.n)
        planned = planner.cost(w.start, a)
        congested = bool(rng.random() < true_congestion_prob(zone, rush, weather))
        ctx = {"slot": slot, "rush": rush, "zone": zone, "weather": weather, "vehicle": v}
        bad = {c: bool(rng.random() < true_cause_prob(c, ctx)) for c in cfg.bn_extra_causes}
        actual = planned * travel_multiplier(congested, weather, bad, rng.normal(0, NOISE_SD))
        rec = {"Weather": WEATHER[weather], "RushHour": "yes" if rush else "no", "Zone": zone,
               "Congestion": "high" if congested else "low",
               "Delay": "yes" if actual > DELAY_THRESHOLD * planned else "no"}
        for c, b in bad.items():
            rec[CAUSES[c]["node"]] = CAUSES[c]["states"][int(b)]
        recs.append(rec)
    return recs


# ---------------------------------------------------------------- the network
def structure(cfg) -> tuple:
    """(states per node, parents per node) in topological order."""
    states = {"Weather": WEATHER, "RushHour": ["no", "yes"], "Zone": list(ZONES)}
    parents = {"Weather": [], "RushHour": [], "Zone": []}
    for c in cfg.bn_extra_causes:
        info = CAUSES[c]
        states[info["node"]] = info["states"]
        parents[info["node"]] = [info["parent"]] if info["parent"] else []
    states["Congestion"] = ["low", "high"]
    parents["Congestion"] = ["Weather", "RushHour", "Zone"]
    states["Delay"] = ["no", "yes"]
    parents["Delay"] = ["Congestion", "Weather"] + [CAUSES[c]["node"] for c in cfg.bn_extra_causes]
    return states, parents


def fit_cpts(records: list, states: dict, parents: dict, alpha: float = 1.0) -> dict:
    """Estimate every CPT by counting: P(x | pa) = (N(x, pa) + alpha) / (N(pa) + alpha * |X|)."""
    cpts = {}
    for node, pa in parents.items():
        table = {}
        for combo in itertools.product(*[states[p] for p in pa]):
            counts = {x: alpha for x in states[node]}
            for r in records:
                if all(r[p] == v for p, v in zip(pa, combo)):
                    counts[r[node]] += 1
            tot = sum(counts.values())
            table[combo] = {x: counts[x] / tot for x in states[node]}
        cpts[node] = table
    return cpts


def to_pgmpy(cpts: dict, states: dict, parents: dict):
    """Build the pgmpy model from our counted tables (pgmpy is only used for exact inference)."""
    from pgmpy.models import DiscreteBayesianNetwork
    from pgmpy.factors.discrete import TabularCPD
    model = DiscreteBayesianNetwork([(p, n) for n, pa in parents.items() for p in pa])
    for n in parents:                                   # also add nodes without edges
        model.add_node(n)
    for node, pa in parents.items():
        combos = list(itertools.product(*[states[p] for p in pa]))
        values = [[cpts[node][combo][x] for combo in combos] for x in states[node]]
        cpd = TabularCPD(node, len(states[node]), values,
                         evidence=pa or None, evidence_card=[len(states[p]) for p in pa] or None,
                         state_names={node: states[node], **{p: states[p] for p in pa}})
        model.add_cpds(cpd)
    model.check_model()
    return model


class RiskModel:
    """Fitted network + exact queries + our rejection sampling + risk maps."""

    def __init__(self, w, cfg, records: list | None = None, seed: int = 0):
        from pgmpy.inference import VariableElimination
        self.w, self.cfg = w, cfg
        self.states, self.parents = structure(cfg)
        if records is None:
            from src.stats import seed_for
            rng = np.random.default_rng(seed_for("bn", w.inst["instance_id"], seed))
            records = simulate_trips(w, cfg, cfg.bn_samples, rng)
        self.records = records
        self.cpts = fit_cpts(records, self.states, self.parents)
        self.model = to_pgmpy(self.cpts, self.states, self.parents)
        self.infer = VariableElimination(self.model)
        self._maps = {}

    def exact(self, var: str, value: str, evidence: dict | None = None) -> float:
        f = self.infer.query([var], evidence=evidence or {}, show_progress=False)
        return float(f.get_value(**{var: value}))

    def rejection(self, var: str, value: str, evidence: dict, n: int, rng) -> tuple:
        """Our rejection sampling: draw full samples top-down from the CPTs (prior sampling),
        keep the ones that agree with the evidence, return (estimate, number accepted)."""
        import random
        r = random.Random(int(rng.integers(2**31)))
        order = list(self.parents)                      # already topological
        cum = {}                                        # cumulative probabilities per CPT row
        for node in order:
            for combo, dist in self.cpts[node].items():
                acc_p, rows = 0.0, []
                for x, px in dist.items():
                    acc_p += px
                    rows.append((acc_p, x))
                cum[(node, combo)] = rows
        hit = acc = 0
        for _ in range(n):
            s = {}
            for node in order:
                u = r.random()
                rows = cum[(node, tuple(s[p] for p in self.parents[node]))]
                s[node] = next((x for c, x in rows if u <= c), rows[-1][1])
            if all(s[k] == v for k, v in evidence.items()):
                acc += 1
                hit += s[var] == value
        return (hit / acc if acc else float("nan")), acc

    def p_delay_zone(self, zone: str, rush: bool, weather: str) -> float:
        return self.exact("Delay", "yes", {"Zone": zone, "RushHour": "yes" if rush else "no",
                                           "Weather": weather})

    def risk_map(self, rush: bool, weather: str) -> np.ndarray:
        """P(delay) for every cell given rush hour and weather (zone from the cell's quadrant)."""
        key = (rush, weather)
        if key not in self._maps:
            n = self.w.n
            pz = {z: self.p_delay_zone(z, rush, weather) for z in ZONES}
            m = np.zeros((n, n))
            for r in range(n):
                for c in range(n):
                    m[r, c] = pz[zone_of((r, c), n)]
            self._maps[key] = m
        return self._maps[key]
