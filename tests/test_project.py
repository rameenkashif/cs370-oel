"""Tests for the semester-project code (Tasks 2-4 and the shared planner API)."""
import numpy as np
import pytest

from src.project.config import load_project
from src.project.api import Planner, risk_cost_map
from src.project.parcels import generate_parcels
from src.project.tours import TourCost
from src.project.csp import FleetCSP
from src.project.risk import RiskModel
from src.project.tower import ControlTower
from src.project.dispatcher import ProjectSession, run_project_request
import src.llm_agent as la


@pytest.fixture(scope="module")
def env():
    w, cfg = load_project()
    return w, cfg, RiskModel(w, cfg)


def test_instance_extension(env):
    w, cfg, _ = env
    assert cfg.fleet_size == 3 and cfg.vehicle_capacity == 8 and cfg.horizon_slots == 8
    assert cfg.addresses[:4] == w.stops                     # S1..S4 are the OEL stops
    assert len(set(cfg.addresses)) == cfg.n_addresses


def test_plan_and_cost_match_oel(env):
    w, cfg, _ = env
    pl = Planner(w)
    for stop, c in zip(w.stops, (26, 22, 42, 26)):          # same as the OEL UCS
        assert pl.cost(w.start, stop) == c
        assert pl.plan(w.start, [stop])["cost"] == c
    tour = pl.plan(w.start, w.stops)
    assert tour["ok"] and set(w.stops) <= set(tour["cells"])


def test_risk_costs_not_cheaper(env):
    w, cfg, rm = env
    rc = risk_cost_map(w, rm.risk_map(True, "rain"), cfg.risk_lambda)
    ok = np.isfinite(w.cost)
    assert np.all(rc[ok] >= w.cost[ok])


@pytest.mark.parametrize("method", ["backtracking", "min_conflicts"])
def test_csp_daily_solution_is_valid(env, method):
    w, cfg, _ = env
    pl = Planner(w)
    csp = FleetCSP(cfg, generate_parcels(w, cfg, cfg.parcels_per_day, "day"), TourCost(w, cfg, lambda s: pl))
    sched = getattr(csp, method)()
    assert sched.success
    assert sum(csp.violations(sched).values()) == 0
    assert len(sched.assign) == cfg.parcels_per_day


def test_cpts_are_distributions(env):
    _, _, rm = env
    for node, table in rm.cpts.items():
        for dist in table.values():
            assert abs(sum(dist.values()) - 1) < 1e-9


def test_explaining_away(env):
    _, _, rm = env
    poor = rm.exact("VehicleCondition", "poor", {"Delay": "yes"})
    poor_cong = rm.exact("VehicleCondition", "poor", {"Delay": "yes", "Congestion": "high"})
    assert poor_cong < poor


def test_rejection_sampling_close_to_exact(env):
    _, _, rm = env
    ev = {"Weather": "rain", "RushHour": "yes"}
    exact = rm.exact("Delay", "yes", ev)
    est, acc = rm.rejection("Delay", "yes", ev, 30_000, np.random.default_rng(1))
    assert acc > 1000 and abs(est - exact) < 0.03


def test_tower_day_runs(env):
    w, cfg, rm = env
    m = ControlTower(w, cfg, rm, "C1", day=0, disruptions=True).run()
    assert 0 <= m["on_time_rate"] <= 1
    assert m["delivered"] + m["stolen"] + m["undelivered"] == m["parcels"]
    assert m["reschedules"] == len(cfg.disruptions)


def test_dispatcher_validation(env):
    w, cfg, rm = env
    s = ProjectSession(w, cfg, rm)
    assert s.validate("plan_route", {"stops": ["S20"]})
    assert s.validate("reschedule", {"event": "depot_outage", "slot": 9, "target": 1})
    assert s.validate("simulate", {"config": "C9"})
    assert not s.validate("query_risk", {"zone": "east", "slot": 1, "weather": "rain"})


class _Resp:
    def __init__(self, d):
        self.d = d

    def model_dump(self, **_):
        return self.d


class FakeClient:
    """A bad call (stop S20), then a good query_risk call, then a final answer."""
    def __init__(self):
        self.n, self.messages = 0, self

    def create(self, **kw):
        self.n += 1
        if self.n == 1:
            return _Resp({"content": [{"type": "tool_use", "id": "a", "name": "plan_route",
                                       "input": {"stops": ["S20"]}}], "stop_reason": "tool_use", "usage": {}})
        if self.n == 2:
            return _Resp({"content": [{"type": "tool_use", "id": "b", "name": "query_risk",
                                       "input": {"zone": "NE"}}], "stop_reason": "tool_use", "usage": {}})
        return _Resp({"content": [{"type": "text", "text": "S20 does not exist; NE risk shown."}],
                      "stop_reason": "end_turn", "usage": {}})


def test_project_dispatcher_loop(env, tmp_path, monkeypatch):
    w, cfg, rm = env
    monkeypatch.setattr(la, "CACHE_PATH", str(tmp_path / "cache.json"))
    run = run_project_request("route to S20?", w, cfg, rm, validate=True, client=FakeClient())
    assert run["calls"][0]["blocked"] and run["calls"][1]["ok"]
    assert "does not exist" in run["final"]
