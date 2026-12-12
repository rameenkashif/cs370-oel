"""Task 4: the control tower, a daily simulation loop.

For each simulated day:
  1. orders arrive (parcels), the weather is known in the morning;
  2. the scheduler assigns parcels to (vehicle, slot):  C0 greedy (no CSP),  C1/C2 our CSP
     (backtracking + MRV + forward checking, min-conflicts as a fallback);
  3. each trip is routed by the OEL planner: plain costs (C0, C1) or risk-aware costs
     c * (1 + lambda * P(delay)) from the Bayesian network (C2);
  4. vehicles move on a common clock: each step takes terrain cost x the hidden true delay
     multiplier; moves slip with the instance's slip probability (then the vehicle replans);
  5. the rival (blocker) heads for the address a vehicle is about to serve, steals undelivered
     parcels there (then lies low for half a slot) and blocks vehicles; it opens the dam once when a vehicle is about to cross a
     ford (fords closed for flood_duration time units);
  6. the three disruption events of the instance fire at their slots; after each one the system
     schedules again (unstarted trips only).
Metrics: on-time delivery rate, total route cost, rival interceptions (thefts + blocks).
"""
from __future__ import annotations
import dataclasses
from dataclasses import dataclass, field

import numpy as np

from src.stats import seed_for
from src.game import steps_to_target
from src.project.api import Planner, risk_cost_map
from src.project.config import zone_of
from src.project.csp import FleetCSP, Schedule
from src.project.parcels import generate_parcels, ford_dependent_addresses, Parcel
from src.project.risk import sample_day, step_multiplier, WEATHER
from src.project.tours import TourCost

MOVES = {(-1, 0): "N", (1, 0): "S", (0, -1): "W", (0, 1): "E"}
PERP = {(-1, 0): [(0, -1), (0, 1)], (1, 0): [(0, -1), (0, 1)],
        (0, -1): [(-1, 0), (1, 0)], (0, 1): [(-1, 0), (1, 0)]}


def road_segments(w) -> list:
    """Four closable road segments (disruption road_closure: target = index).
    0 north (row 4), 1 south (row 18), 2 east (col 17), 3 west (col 5); middle stretch only."""
    n = w.n
    lo, hi = n // 4, 3 * n // 4
    raw = [[(4, c) for c in range(lo, hi)], [(18, c) for c in range(lo, hi)],
           [(r, 17) for r in range(lo, hi)], [(r, 5) for r in range(lo, hi)]]
    names = ["north (row 4)", "south (row 18)", "east (col 17)", "west (col 5)"]
    return [{"name": nm, "cells": {c for c in seg if w.grid[c] >= 0 and c != w.start}}
            for nm, seg in zip(names, raw)]


@dataclass
class Vehicle:
    vid: int
    pos: tuple
    trips: list = field(default_factory=list)      # [(slot, [pids])] not started
    route: list = field(default_factory=list)      # remaining cells of the current trip
    goals: list = field(default_factory=list)      # remaining address cells of the current trip
    trip: tuple | None = None                      # (slot, [pids]) in progress
    step_left: int = 0                             # time units until the current step finishes
    blocked: int = 0
    trail: list = field(default_factory=list)


class ControlTower:
    def __init__(self, w, cfg, risk_model, config: str = "C2", day: int = 0,
                 disruptions: bool = True, log: bool = False):
        assert config in ("C0", "C1", "C2")
        self.w, self.cfg, self.rm = w, cfg, risk_model
        self.config, self.day_idx, self.disruptions_on, self.keep_log = config, day, disruptions, log
        self.rng = np.random.default_rng(seed_for(f"tower|{config}", w.inst["instance_id"], day))
        # the world (weather, congestion, causes) and the orders are the same for every config
        world_rng = np.random.default_rng(seed_for("towerday", w.inst["instance_id"], day))
        self.daycond = sample_day(cfg, world_rng)
        self.weather = WEATHER[self.daycond["weather"]]
        self.ford_dep = ford_dependent_addresses(w, cfg)
        self.parcels = {p.pid: p for p in generate_parcels(w, cfg, cfg.parcels_per_day, "day", day,
                                                           ford_dep=self.ford_dep)}
        self.closed: set = set()
        self.fords = {tuple(map(int, c)) for c in np.argwhere(w.grid == 3)}
        self.flood_until = -1
        self.dam_used = False
        self.depot_out: set = set()
        self.broken: set = set()
        self.swarm_until = -1
        self.rival_hidden_until = -1
        self.segments = road_segments(w)
        self._planners = {}
        self.L, self.H = cfg.slot_len, cfg.horizon_slots
        self.t = 0
        self.vehicles = [Vehicle(v, w.start) for v in range(cfg.fleet_size)]
        self.charge: dict = {}
        self.rival = tuple(w.rival_start)
        self.rival_trail = [self.rival]
        self.rival_steps = {a: steps_to_target(w, a, tunnels=False) for a in cfg.addresses}
        self.delivered: dict = {}      # pid -> time
        self.stolen: set = set()
        self.route_cost = 0.0
        self.thefts = self.blocks = self.reschedules = self.replans = self.slips = 0
        self.events: list = []
        self.schedules: list = []
        self.executed: list = []       # trips as driven: vehicle, slot, start, end, parcels

    # ------------------------------------------------------------ planners
    def slot(self, t=None) -> int:
        return min((self.t if t is None else t) // self.L, self.H - 1)

    def flooded(self) -> bool:
        return self.t < self.flood_until

    def planner(self, slot: int | None = None) -> Planner:
        """Planner for the current situation (risk-aware in C2, closures, flood)."""
        slot = self.slot() if slot is None else slot
        rush = slot in self.cfg.rush_slots
        blocked = set(self.closed) | (self.fords if self.flooded() else set())
        key = (self.config == "C2" and rush, frozenset(blocked))
        if key not in self._planners:
            cost = None
            if self.config == "C2":
                cost = risk_cost_map(self.w, self.rm.risk_map(rush, self.weather), self.cfg.risk_lambda)
            self._planners[key] = Planner(self.w, cost, blocked)
        return self._planners[key]

    def plain_planner(self) -> Planner:
        key = ("plain", frozenset(self.closed))
        if key not in self._planners:
            self._planners[key] = Planner(self.w, None, self.closed)
        return self._planners[key]

    # ------------------------------------------------------------ scheduling
    def schedule(self, pids: list, first_slot: int, reason: str) -> None:
        """(Re)schedule the given parcels into slots >= first_slot."""
        parcels = [self.parcels[p] for p in pids]
        slots = [s for s in range(first_slot, self.H) if s not in self.depot_out]
        fleet = [v for v in range(self.cfg.fleet_size) if v not in self.broken]
        need = [v for v in fleet if self.charge.get(v) is None or self.charge[v] >= first_slot]
        if self.config == "C0":
            sched = self.greedy(parcels, slots)
        else:
            pl = self.plain_planner()
            tc = TourCost(self.w, self.cfg, lambda s: pl)
            relaxed = []
            for i, p in enumerate(parcels):              # window entirely in the past / closed:
                if not any(p.window[0] <= s <= p.window[1] for s in slots):   # schedule it late
                    last = slots[-1] if slots else self.H - 1
                    parcels[i] = dataclasses.replace(p, window=(min(p.window[0], last), last))
                    relaxed.append(p.pid)       # (a copy: the real window still decides on-time)
            if relaxed:
                self.log(f"{len(relaxed)} parcel(s) cannot meet their window any more: scheduled late")
            csp = FleetCSP(self.cfg, parcels, tc, slots=slots, need_charge=need, vehicles=fleet)
            sched = csp.backtracking()
            if not sched.success:                       # fall back to local search
                mc = csp.min_conflicts(max_steps=3000, seed=self.day_idx)
                mc.note = f"backtracking: {sched.note}; " + mc.note
                sched = mc
            for v in need:
                if v in sched.charge:
                    self.charge[v] = sched.charge[v]
        self.schedules.append({"t": self.t, "reason": reason, "method": sched.method,
                               "success": sched.success, "tried": sched.tried,
                               "time_s": round(sched.time_s, 3), "n": len(parcels), "note": sched.note})
        for veh in self.vehicles:                       # replace the unstarted trips
            veh.trips = []
        for (v, s), g in sorted(sched.trips().items(), key=lambda x: x[0][1]):
            self.vehicles[v].trips.append((s, list(g)))
        for veh in self.vehicles:
            veh.trips.sort(key=lambda x: x[0])

    def greedy(self, parcels: list, slots: list, relax: bool = False) -> Schedule:
        """C0 (no CSP): fill each vehicle's trip in slot order with released parcels it can
        carry, up to capacity. Ignores window ends, trip duration, depot and twist rules."""
        caps = self.cfg.vehicle_capabilities
        left = sorted(parcels, key=lambda p: (p.window[0], p.pid))
        assign = {}
        fleet = [v for v in range(self.cfg.fleet_size) if v not in self.broken]
        for s in slots:
            for v in fleet:
                load = 0
                for p in list(left):
                    if load >= self.cfg.vehicle_capacity:
                        break
                    if (relax or p.window[0] <= s) and (p.cls == "standard" or p.cls in caps[v]):
                        assign[p.pid] = (v, s); left.remove(p); load += 1
        for p in left:                                  # whatever is left goes in the last slot
            v = next((v for v in fleet if p.cls == "standard" or p.cls in caps[v]), fleet[0])
            assign[p.pid] = (v, slots[-1])
        return Schedule(assign=assign, method="greedy (no CSP)", success=True, tried=len(assign))

    # ------------------------------------------------------------ disruptions
    def fire_disruptions(self) -> None:
        if not self.disruptions_on:
            return
        for ev in self.cfg.disruptions:
            if self.t == ev["slot"] * self.L:
                self.apply_event(ev["type"], ev["slot"], ev["target"])

    def apply_event(self, kind: str, s: int, tgt: int) -> dict:
        """Apply one disruption at slot s, then schedule the unstarted parcels again."""
        if kind == "road_closure":
            seg = self.segments[tgt % len(self.segments)]
            self.closed |= seg["cells"]
            self.log(f"DISRUPTION road closure: {seg['name']} closed")
            for veh in self.vehicles:
                if veh.trip:
                    self.replan(veh, "closure")
        elif kind == "rush_parcel":
            new = generate_parcels(self.w, self.cfg, tgt, "rush", self.day_idx,
                                   start_id=10_000 + 100 * self.reschedules, ford_dep=self.ford_dep)
            for p in new:
                p.window, p.rush = (s, min(s + 1, self.H - 1)), True
                self.parcels[p.pid] = p
            self.log(f"DISRUPTION {tgt} rush parcels must be delivered in slots {s}-{min(s + 1, self.H - 1)}")
        elif kind == "depot_outage":
            self.depot_out |= set(range(s, min(self.H, s + tgt)))
            self.log(f"DISRUPTION depot out of service in slot(s) {sorted(self.depot_out)}")
        elif kind == "vehicle_breakdown":
            self.broken.add(tgt % self.cfg.fleet_size)
            self.log(f"DISRUPTION vehicle {tgt % self.cfg.fleet_size} broke down for the day")
        elif kind == "rival_swarm":
            self.swarm_until = self.t + self.L
            self.log("DISRUPTION rival swarm: the rival moves every time unit for one slot")
        else:
            raise ValueError(f"unknown disruption {kind!r}")
        on_board = {pid for veh in self.vehicles if veh.trip for pid in veh.trip[1]}
        unstarted = [pid for pid in self.parcels if pid not in self.delivered and pid not in self.stolen
                     and pid not in on_board]
        self.reschedules += 1
        self.schedule(sorted(unstarted), s, f"{kind} at slot {s}")
        return self.schedules[-1]

    def schedule_table(self) -> list:
        """Rows (vehicle, slot, parcels) of the unstarted trips, plus charging slots."""
        rows = []
        for veh in self.vehicles:
            for s, g in veh.trips:
                rows.append({"vehicle": veh.vid, "slot": s, "parcels": [f"P{p}" for p in g],
                             "addresses": sorted({f"S{self.parcels[p].addr + 1}" for p in g})})
        for v, s in sorted(self.charge.items()):
            rows.append({"vehicle": v, "slot": s, "parcels": ["(charging)"], "addresses": []})
        return sorted(rows, key=lambda r: (r["vehicle"], r["slot"]))

    # ------------------------------------------------------------ movement
    def log(self, msg: str) -> None:
        self.events.append((self.t, msg))

    def replan(self, veh: Vehicle, why: str) -> None:
        self.replans += 1
        pl = self.planner()
        reachable = [g for g in veh.goals if pl.cost(veh.pos, g) < float("inf")]
        res = pl.plan(veh.pos, reachable, end=self.w.start)
        veh.route = res["cells"][1:] if res["ok"] else []
        if not res["ok"]:
            veh.route = []

    def start_trip(self, veh: Vehicle) -> None:
        s, pids = veh.trips.pop(0)
        pids = [p for p in pids if p not in self.stolen]
        veh.trip = (s, pids)
        self.executed.append({"vehicle": veh.vid, "slot": s, "start": self.t, "end": None, "pids": pids})
        veh.goals = list(dict.fromkeys(self.parcels[p].cell for p in pids))
        self.replan(veh, "trip start")
        self.replans -= 1                                # the first plan is not a replan

    def deliver(self, veh: Vehicle) -> None:
        if not veh.trip:
            return
        for pid in veh.trip[1]:
            if self.parcels[pid].cell == veh.pos and pid not in self.delivered and pid not in self.stolen:
                self.delivered[pid] = self.t
        if veh.pos in veh.goals:
            veh.goals.remove(veh.pos)

    def move_vehicle(self, veh: Vehicle) -> None:
        if veh.step_left > 0:
            veh.step_left -= 1
            if veh.step_left == 0:
                self.deliver(veh)
            return
        if not veh.trip:
            if veh.trips and self.t >= veh.trips[0][0] * self.L and veh.pos == self.w.start:
                self.start_trip(veh)
            else:
                return
        if not veh.route:
            if veh.goals and self.flooded():
                return                                   # wait for the water to recede
            if veh.goals:
                self.replan(veh, "stuck")
                if not veh.route:
                    return
            else:
                veh.trip = None                          # back at the depot
                for ex in reversed(self.executed):
                    if ex["vehicle"] == veh.vid and ex["end"] is None:
                        ex["end"] = self.t
                        break
                return
        nxt = veh.route[0]
        if nxt == self.rival:                            # vehicles may share cells; only the rival blocks
            if veh.blocked == 0:
                self.blocks += 1
                self.log(f"rival blocks vehicle {veh.vid} at {veh.pos}")
            veh.blocked += 1
            if veh.blocked % 3 == 0:                     # after 3 time units: go around the rival
                pl = self.planner()
                res = Planner(self.w, pl.cost_map, pl.blocked | {self.rival}).plan(
                    veh.pos, veh.goals, end=self.w.start)
                if res["ok"]:
                    veh.route = res["cells"][1:]
                    self.replans += 1
            return
        veh.blocked = 0
        if self.flooded() and nxt in self.fords and nxt != veh.pos:
            self.replan(veh, "flood")
            return
        tunnel = self.w.tunnels.get(veh.pos) == nxt
        dest, d = nxt, (nxt[0] - veh.pos[0], nxt[1] - veh.pos[1])
        if not tunnel and d in PERP and self.rng.random() < self.w.slip_probability:
            dr, dc = PERP[d][int(self.rng.integers(2))]
            cand = (veh.pos[0] + dr, veh.pos[1] + dc)
            ok = (0 <= cand[0] < self.w.n and 0 <= cand[1] < self.w.n and self.w.grid[cand] >= 0
                  and cand not in self.closed and cand != self.rival
                  and not (self.flooded() and cand in self.fords))
            dest = cand if ok else veh.pos
            self.slips += 1
        if not tunnel and dest == nxt and not self.dam_used and self.w.flood_enabled \
                and self.w.dam_enabled and nxt in self.fords:
            self.dam_used = True                         # blocker opens the dam
            self.flood_until = self.t + self.w.flood_duration
            self.log(f"rival opens the dam: fords closed until t={self.flood_until}")
            self.replan(veh, "dam")
            return
        if dest == veh.pos:
            veh.step_left = 1
        elif tunnel:
            veh.step_left = int(self.w.tunnel_cost)
            self.route_cost += self.w.tunnel_cost
        else:
            base = float(self.w.cost[dest])
            mult = step_multiplier(self.cfg, self.daycond, veh.vid, self.slot(), zone_of(dest, self.w.n))
            veh.step_left = max(1, int(round(base * mult)))
            self.route_cost += base
        veh.pos = dest
        veh.trail.append((self.t, dest))
        if dest == nxt:
            veh.route.pop(0)
        else:
            self.replan(veh, "slip")

    def move_rival(self) -> None:
        if self.t % self.cfg.rival_period and self.t >= self.swarm_until:
            return
        if self.t < self.rival_hidden_until:              # lies low after a theft
            return
        targets = []
        for veh in self.vehicles:
            if veh.trip:
                for pid in veh.trip[1]:
                    if pid not in self.delivered and pid not in self.stolen:
                        targets.append(self.parcels[pid].cell)
        if not targets:
            return
        targets = [a for a in targets if a != self.rival] or targets   # never camps on an address
        tgt = min(targets, key=lambda a: self.rival_steps[a].get(self.rival, 999))
        dmap = self.rival_steps[tgt]
        best = self.rival
        for dr, dc in MOVES:
            c = (self.rival[0] + dr, self.rival[1] + dc)
            if c in dmap and dmap[c] < dmap.get(best, 999) and c not in self.closed \
                    and all(v.pos != c for v in self.vehicles):
                best = c
        self.rival = best
        self.rival_trail.append(best)
        if self.w.steal_enabled:
            hit = [pid for veh in self.vehicles if veh.trip for pid in veh.trip[1]
                   if self.parcels[pid].cell == best and pid not in self.delivered and pid not in self.stolen]
            if hit:
                self.stolen |= set(hit)
                self.thefts += 1
                self.rival_hidden_until = self.t + self.L // 2
                self.log(f"rival intercepts {len(hit)} parcel(s) at {best}")

    # ------------------------------------------------------------ run
    def run(self) -> dict:
        self.schedule(sorted(self.parcels), 0, "start of day")
        t_end = (self.H + 3) * self.L
        while self.t < t_end:
            self.fire_disruptions()
            for veh in self.vehicles:
                self.move_vehicle(veh)
            self.move_rival()
            self.t += 1
            if all(not v.trip and not v.trips for v in self.vehicles) and self.t > self.H * self.L:
                break
        return self.metrics()

    def metrics(self) -> dict:
        total = len(self.parcels)
        on_time = sum(1 for pid, t in self.delivered.items()
                      if self.parcels[pid].window[0] <= t // self.L <= self.parcels[pid].window[1])
        return {"config": self.config, "day": self.day_idx, "weather": self.weather,
                "disruptions": self.disruptions_on, "parcels": total,
                "delivered": len(self.delivered), "on_time": on_time, "on_time_rate": on_time / total,
                "stolen": len(self.stolen), "undelivered": total - len(self.delivered) - len(self.stolen),
                "route_cost": self.route_cost, "interceptions": self.thefts + self.blocks,
                "thefts": self.thefts, "blocks": self.blocks, "replans": self.replans,
                "slips": self.slips, "reschedules": self.reschedules, "dam_used": self.dam_used,
                "schedules": self.schedules}
