"""Task 4: the LLM dispatcher of the control tower. Claude calls four tools:

  plan_route(stops, order?, risk_aware?, slot?, weather?)  -> OEL planner (risk-aware costs optional)
  simulate(config, day?, disruptions?)                     -> one simulated day of the control tower
  reschedule(event, slot, target)                          -> apply a disruption, rerun the CSP
  query_risk(zone | stop, slot?, weather?)                 -> exact P(delay) from the Bayesian network

Every call goes through a validation layer first (names, ids, ranges, the instance's limits);
on failure the model receives the errors and can retry. Responses are cached like the OEL
dispatcher (results/llm_cache.json), so run_all.py replays them without an API key.
"""
from __future__ import annotations

from src.world import STAMP
from src.project.api import Planner, risk_cost_map
from src.project.config import ZONES, zone_of
from src.project.risk import WEATHER
from src.project.tower import ControlTower, road_segments
from src.llm_agent import run_loop

ZONE_ALIASES = {"north": ["NW", "NE"], "south": ["SW", "SE"], "east": ["NE", "SE"], "west": ["NW", "SW"]}
EVENTS = {"road_closure": (0, 3), "rush_parcel": (1, 10), "depot_outage": (1, 3),
          "vehicle_breakdown": (0, 9), "rival_swarm": (1, 9)}

TOOLS = [
    {"name": "plan_route",
     "description": ("Plan a delivery trip from the depot through the given stops and back with the "
                     "OEL A* planner. Stops are S1..S16 (S1-S4 are the original OEL stops). With "
                     "risk_aware=true the road costs are multiplied by (1 + lambda * P(delay)). "
                     "Returns the visiting order, plain cost, risk-weighted cost and the zones crossed."),
     "input_schema": {"type": "object", "properties": {
         "stops": {"type": "array", "items": {"type": "string"}, "description": "stop ids, e.g. [\"S3\",\"S5\"]"},
         "order": {"type": "string", "enum": ["optimize", "fixed"],
                   "description": "optimize = best order; fixed = visit in the given order"},
         "risk_aware": {"type": "boolean"},
         "slot": {"type": "integer", "description": "time slot 0..horizon-1 (sets rush hour)"},
         "weather": {"type": "string", "description": "clear, rain or storm"}},
         "required": ["stops"]}},
    {"name": "simulate",
     "description": ("Simulate one full day of the control tower: C0 = OEL planner only (greedy "
                     "loading, no CSP), C1 = CSP scheduling, C2 = CSP + risk-aware routing. Returns "
                     "on-time rate, route cost, rival interceptions, stolen and late parcels."),
     "input_schema": {"type": "object", "properties": {
         "config": {"type": "string", "enum": ["C0", "C1", "C2"]},
         "day": {"type": "integer", "description": "day index (seed), default 0"},
         "disruptions": {"type": "boolean", "description": "apply the instance's disruption events"}},
         "required": ["config"]}},
    {"name": "reschedule",
     "description": ("Apply a disruption to today's schedule at a slot and rerun the CSP scheduler on "
                     "the parcels not yet started. Events: road_closure (target = road segment 0-3: "
                     "north, south, east, west), rush_parcel (target = number of new urgent parcels), "
                     "depot_outage (target = number of slots), vehicle_breakdown (target = vehicle)."),
     "input_schema": {"type": "object", "properties": {
         "event": {"type": "string"}, "slot": {"type": "integer"}, "target": {"type": "integer"}},
         "required": ["event", "slot", "target"]}},
    {"name": "query_risk",
     "description": ("Exact probability of a delivery delay from our Bayesian network (pgmpy "
                     "variable elimination). Give a zone (NW, NE, SW, SE, or north/south/east/west) "
                     "or a stop id; optionally the slot (rush hour) and the weather."),
     "input_schema": {"type": "object", "properties": {
         "zone": {"type": "string"}, "stop": {"type": "string"},
         "slot": {"type": "integer"}, "weather": {"type": "string"}}}},
]


def system_prompt(w, cfg) -> str:
    stops = ", ".join(f"S{i + 1} {a}" for i, a in enumerate(cfg.addresses))
    segs = ", ".join(f"{i} = {s['name']}" for i, s in enumerate(road_segments(w)))
    return (
        "You are the dispatcher of a delivery company's control tower in a 23x23 grid city. "
        f"Depot {w.start}. Customer stops (row, col): {stops}. Zones are the four quadrants NW, NE, "
        f"SW, SE. Fleet: {cfg.fleet_size} vehicles, capacity {cfg.vehicle_capacity}, "
        f"{cfg.horizon_slots} time slots (0-{cfg.horizon_slots - 1}); rush hour in slots "
        f"{sorted(cfg.rush_slots)}. Road segments: {segs}. A blocker rival steals parcels and can "
        "flood the fords once. Use the tools to answer; never invent stops, slots or numbers. If a "
        "request is impossible or refers to something that does not exist, say so clearly. "
        "End with a short final answer.")


class ProjectSession:
    def __init__(self, w, cfg, rm):
        self.w, self.cfg, self.rm = w, cfg, rm
        self.calls = []
        self.last_route = None
        self.last_day = None
        self.tower = None                       # today's tower for reschedule()

    # ---- helpers
    def stop_cell(self, sid):
        i = int(str(sid).upper().lstrip("S")) - 1
        return i, self.cfg.addresses[i]

    def valid_stop(self, sid) -> bool:
        s = str(sid).upper()
        return s.startswith("S") and s[1:].isdigit() and 1 <= int(s[1:]) <= len(self.cfg.addresses)

    def zones_for(self, z) -> list:
        z = str(z)
        if z.upper() in ZONES:
            return [z.upper()]
        return ZONE_ALIASES.get(z.lower(), [])

    # ---- validation layer
    def validate(self, name: str, a: dict) -> list:
        errs, H = [], self.cfg.horizon_slots
        if "slot" in a and a["slot"] is not None and (not isinstance(a["slot"], int) or not 0 <= a["slot"] < H):
            errs.append(f"slot {a['slot']!r} is not a valid slot (0..{H - 1})")
        if a.get("weather") is not None and a["weather"] not in WEATHER:
            errs.append(f"unknown weather {a['weather']!r}; use {WEATHER}")
        if name == "plan_route":
            stops = a.get("stops") or []
            if not stops:
                errs.append("stops must list at least one stop")
            for sid in stops:
                if not self.valid_stop(sid):
                    errs.append(f"stop {sid!r} does not exist (S1..S{len(self.cfg.addresses)})")
            if a.get("order", "optimize") not in ("optimize", "fixed"):
                errs.append("order must be 'optimize' or 'fixed'")
        elif name == "simulate":
            if a.get("config") not in ("C0", "C1", "C2"):
                errs.append(f"unknown configuration {a.get('config')!r}; use C0, C1 or C2")
            if "day" in a and (not isinstance(a["day"], int) or not 0 <= a["day"] < 1000):
                errs.append("day must be an integer 0..999")
        elif name == "reschedule":
            ev = a.get("event")
            if ev not in EVENTS:
                errs.append(f"unknown event {ev!r}; use {sorted(EVENTS)}")
            else:
                lo, hi = EVENTS[ev]
                if ev == "vehicle_breakdown":
                    hi = self.cfg.fleet_size - 1
                if not isinstance(a.get("target"), int) or not lo <= a["target"] <= hi:
                    errs.append(f"target for {ev} must be an integer {lo}..{hi}")
            if not isinstance(a.get("slot"), int):
                errs.append("slot is required")
        elif name == "query_risk":
            if a.get("zone") is None and a.get("stop") is None:
                errs.append("give a zone or a stop")
            if a.get("zone") is not None and not self.zones_for(a["zone"]):
                errs.append(f"unknown zone {a['zone']!r}; use NW, NE, SW, SE or north/south/east/west")
            if a.get("stop") is not None and not self.valid_stop(a["stop"]):
                errs.append(f"stop {a['stop']!r} does not exist")
        else:
            errs.append(f"unknown tool {name!r}")
        known = {"plan_route": {"stops", "order", "risk_aware", "slot", "weather"},
                 "simulate": {"config", "day", "disruptions"},
                 "reschedule": {"event", "slot", "target"},
                 "query_risk": {"zone", "stop", "slot", "weather"}}.get(name, set())
        extra = set(a) - known
        if extra:
            errs.append(f"unknown argument(s) {sorted(extra)}")
        return errs

    # ---- tools
    def plan_route(self, stops, order="optimize", risk_aware=True, slot=0, weather="clear", **_):
        cells = []
        for sid in stops:
            if self.valid_stop(sid):
                cells.append(self.stop_cell(sid)[1])
        slot = slot if isinstance(slot, int) and 0 <= slot < self.cfg.horizon_slots else 0
        weather = weather if weather in WEATHER else "clear"
        rush = slot in self.cfg.rush_slots
        pmap = self.rm.risk_map(rush, weather)
        risk_pl = Planner(self.w, risk_cost_map(self.w, pmap, self.cfg.risk_lambda))
        pl = risk_pl if risk_aware else Planner(self.w)
        if order == "fixed":
            route, cur = [self.w.start], self.w.start
            for g in cells + [self.w.start]:
                leg = pl.leg(cur, g)
                if not leg:
                    return {"ok": False, "error": f"no path to {g}"}
                route += leg[1:]; cur = g
            res = {"ok": True, "order": cells, "cells": route}
        else:
            res = pl.plan(self.w.start, cells, end=self.w.start)
        if not res["ok"]:
            return {"ok": False, "error": "no route found"}
        names = {c: f"S{i + 1}" for i, c in enumerate(self.cfg.addresses)}
        zones = sorted({zone_of(c, self.w.n) for c in res["cells"]})
        self.last_route = res["cells"]
        return {"ok": True, "order": [names.get(c, str(c)) for c in res["order"]],
                "plain_cost": Planner(self.w).path_cost(res["cells"]),
                "risk_weighted_cost": round(risk_pl.path_cost(res["cells"]), 1),
                "risk_aware": bool(risk_aware), "slot": slot, "rush_hour": rush, "weather": weather,
                "zones_crossed": zones, "steps": len(res["cells"]) - 1}

    def simulate(self, config, day=0, disruptions=True, **_):
        ct = ControlTower(self.w, self.cfg, self.rm, config, day=day, disruptions=disruptions)
        m = ct.run()
        self.last_day = ct
        return {"ok": True, **{k: (round(v, 3) if isinstance(v, float) else v)
                               for k, v in m.items() if k != "schedules"},
                "schedules": [{k: s[k] for k in ("reason", "method", "success", "tried")} for s in m["schedules"]],
                "events": [f"t={t}: {e}" for t, e in ct.events if "DISRUPTION" in e or "dam" in e][:10]}

    def reschedule(self, event, slot, target, **_):
        if self.tower is None:
            self.tower = ControlTower(self.w, self.cfg, self.rm, "C1", day=0, disruptions=False)
            self.tower.schedule(sorted(self.tower.parcels), 0, "start of day")
            for veh in self.tower.vehicles:             # trips before the event slot already ran
                done = [g for s, g in veh.trips if s < slot]
                for g in done:
                    for pid in g:
                        self.tower.delivered[pid] = slot * self.tower.L - 1
                veh.trips = [(s, g) for s, g in veh.trips if s >= slot]
        self.tower.t = slot * self.tower.L
        info = self.tower.apply_event(event, slot, target)
        table = self.tower.schedule_table()
        return {"ok": True, "result": info,
                "trips": [{"vehicle": r["vehicle"], "slot": r["slot"], "n_parcels": len(r["parcels"]),
                           "addresses": r["addresses"]} for r in table][:24],
                "charging": dict(self.tower.charge), "depot_out_slots": sorted(self.tower.depot_out)}

    def query_risk(self, zone=None, stop=None, slot=None, weather=None, **_):
        if stop is not None and self.valid_stop(stop):
            zones = [zone_of(self.stop_cell(stop)[1], self.w.n)]
        else:
            zones = self.zones_for(zone) if zone is not None else []
        ev = {}
        if isinstance(slot, int) and 0 <= slot < self.cfg.horizon_slots:
            ev["RushHour"] = "yes" if slot in self.cfg.rush_slots else "no"
        if weather in WEATHER:
            ev["Weather"] = weather
        out = {}
        for z in zones:
            e = {**ev, "Zone": z}
            out[z] = {"P(delay)": round(self.rm.exact("Delay", "yes", e), 3),
                      "P(congestion high)": round(self.rm.exact("Congestion", "high", e), 3)}
        return {"ok": True, "evidence": ev, "zones": out,
                "baseline_P(delay)": round(self.rm.exact("Delay", "yes"), 3)}

    def execute(self, name: str, args: dict, validate: bool) -> tuple:
        errs = self.validate(name, args)
        rec = {"tool": name, "args": args, "validation_errors": errs}
        if validate and errs:
            rec["blocked"] = True
            self.calls.append(rec)
            return {"ok": False, "validation_errors": errs}, errs
        try:
            fn = {"plan_route": self.plan_route, "simulate": self.simulate,
                  "reschedule": self.reschedule, "query_risk": self.query_risk}.get(name)
            obs = fn(**args) if fn else {"ok": False, "error": f"no tool {name}"}
        except Exception as e:                       # noqa: BLE001 - shown to the model
            obs = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        rec["ok"] = obs.get("ok", True)
        rec["result"] = {k: obs[k] for k in ("order", "plain_cost", "on_time_rate", "config", "result")
                         if k in obs}
        self.calls.append(rec)
        return obs, errs


def run_project_request(text: str, w, cfg, rm, validate: bool = True, client=None, model=None) -> dict:
    sess = ProjectSession(w, cfg, rm)
    out = run_loop(text, sess, system_prompt(w, cfg), TOOLS, validate, client, model)
    out["route"] = sess.last_route
    out["stamp"] = STAMP
    return out
