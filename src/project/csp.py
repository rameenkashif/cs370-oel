"""Task 2: fleet scheduling as a CSP, solved with our own backtracking (MRV + forward checking)
and our own min-conflicts local search. No constraint library is used.

Variables
  parcel p      value (v, s): vehicle v delivers p in time slot s
  charge[v]     value s: the slot in which vehicle v recharges at the depot (no deliveries)
Constraints
  (a) window      s lies inside p's time window                                (unary)
  (b) class       a fragile / cold-chain / hazmat parcel only goes to a vehicle that can carry it (unary)
  (c) capacity    at most vehicle_capacity parcels in one (v, s) trip
  (d) travel time the trip depot -> addresses of (v, s) -> depot fits in one slot; the tour cost uses
                  the OEL planner's cost(a, b) (risk-aware costs in configuration C2)
  (e) depot       every vehicle charges once a day in a slot with no deliveries; at most
                  charging_bays vehicles use the depot to charge in the same slot; no trips and no
                  charging while the depot is out of service (disruption)
  (f) twist       flooding twist: a trip visits at most one ford-dependent address (S3 is a ford;
                  others need a > 25 % detour without fords), so one dam opening can cut a trip
                  off from at most one area
"""
from __future__ import annotations
import random, time
from dataclasses import dataclass, field


@dataclass
class Schedule:
    assign: dict = field(default_factory=dict)     # pid -> (v, s)
    charge: dict = field(default_factory=dict)     # v -> s
    method: str = ""
    success: bool = False
    tried: int = 0                                 # assignments tried
    time_s: float = 0.0
    conflicts: int = 0
    note: str = ""

    def trips(self) -> dict:
        out = {}
        for pid, vs in self.assign.items():
            out.setdefault(vs, []).append(pid)
        return out


class FleetCSP:
    def __init__(self, cfg, parcels: list, tour_cost, slots=None, closed_slots=frozenset(),
                 need_charge=None, vehicles=None):
        """tour_cost(frozenset_of_address_indices, slot) -> cost of depot -> addresses -> depot.
        slots: usable slots (default all); need_charge: vehicles that still have to charge."""
        self.cfg = cfg
        self.parcels = {p.pid: p for p in parcels}
        self.tour = tour_cost
        H = cfg.horizon_slots
        self.slots = sorted(set(slots if slots is not None else range(H)) - set(closed_slots))
        self.vehicles = list(range(cfg.fleet_size)) if vehicles is None else list(vehicles)
        self.need_charge = list(self.vehicles if need_charge is None else need_charge)
        self.cap = cfg.vehicle_capacity
        self.bays = cfg.charging_bays
        self.L = cfg.trip_budget            # (d): planned trip cost budget

    # ------------------------------------------------------------ domains (unary a, b)
    def parcel_domain(self, p) -> list:
        caps = self.cfg.vehicle_capabilities
        return [(v, s) for s in self.slots if p.window[0] <= s <= p.window[1]
                for v in self.vehicles if p.cls == "standard" or p.cls in caps[v]]

    def initial_domains(self) -> dict:
        dom = {pid: self.parcel_domain(p) for pid, p in self.parcels.items()}
        for v in self.need_charge:
            dom[("charge", v)] = list(self.slots)
        return dom

    # ------------------------------------------------------------ binary / global checks
    def fits(self, pid, vs, groups, charge) -> bool:
        """Can parcel pid join trip vs given the current partial assignment? (c, d, e, f)"""
        v, s = vs
        g = groups.get(vs, ())
        if charge.get(v) == s:                                   # (e) vehicle is charging
            return False
        if len(g) + 1 > self.cap:                                # (c)
            return False
        p = self.parcels[pid]
        if p.ford_dep and any(self.parcels[q].ford_dep and self.parcels[q].addr != p.addr
                              for q in g):                       # (f)
            return False
        addrs = frozenset({self.parcels[q].addr for q in g} | {p.addr})
        return self.tour(addrs, s) <= self.L                     # (d)

    def charge_ok(self, v, s, groups, charge) -> bool:
        if groups.get((v, s)):                                   # (e) no deliveries while charging
            return False
        return sum(1 for u, t in charge.items() if t == s and u != v) < self.bays

    # ------------------------------------------------------------ backtracking + MRV + FC
    def backtracking(self, node_limit: int | None = None) -> Schedule:
        node_limit = node_limit or self.cfg.csp_node_limit
        t0 = time.perf_counter()
        dom = self.initial_domains()
        groups, charge, assign = {}, {}, {}
        sched = Schedule(method="backtracking (MRV + forward checking)")
        empty = [k for k, d in dom.items() if not d]
        if empty:
            sched.note = f"unsatisfiable: empty domain for {empty[:3]}"
            sched.time_s = time.perf_counter() - t0
            return sched

        def unassigned():
            return [k for k in dom if k not in assign and not (isinstance(k, tuple) and k[1] in charge)]

        def select():                                            # MRV, tie-break: special first
            def key(k):
                if isinstance(k, tuple):
                    return (len(dom[k]), 1, 0)
                p = self.parcels[k]
                return (len(dom[k]), 0, -(p.ford_dep + (p.cls != "standard")))
            return min(unassigned(), key=key)

        def extra_cost(pid, vs):
            """Marginal trip cost of adding pid to trip vs (0 if it already visits the address)."""
            g = groups.get(vs, ())
            addrs = frozenset(self.parcels[q].addr for q in g)
            new = addrs | {self.parcels[pid].addr}
            return self.tour(new, vs[1]) - (self.tour(addrs, vs[1]) if addrs else 0.0)

        def order_values(k):
            """Value ordering: parcels go where they add the least driving (packs trips that share
            addresses), then earliest slot; charging goes to the emptiest slot."""
            if isinstance(k, tuple):
                v = k[1]
                return sorted(dom[k], key=lambda s: (len(groups.get((v, s), ())), s))
            return sorted(dom[k], key=lambda vs: (extra_cost(k, vs), vs[1], vs[0]))

        def forward_check(k, val):
            """Remove values made inconsistent by k = val. Returns (removed, wiped_out)."""
            removed = []
            if isinstance(k, tuple):                             # charge[v] = s
                v, s = k[1], val
                full = sum(1 for t in charge.values() if t == s) >= self.bays
                for q in unassigned():
                    if isinstance(q, tuple):
                        if full and s in dom[q]:
                            dom[q].remove(s); removed.append((q, s))
                    elif (v, s) in dom[q]:
                        dom[q].remove((v, s)); removed.append((q, (v, s)))
                    if not dom[q]:
                        return removed, True
                return removed, False
            v, s = val
            for q in unassigned():
                if isinstance(q, tuple):
                    if q[1] == v and s in dom[q]:
                        dom[q].remove(s); removed.append((q, s))
                elif val in dom[q] and not self.fits(q, val, groups, charge):
                    dom[q].remove(val); removed.append((q, val))
                if not dom[q]:
                    return removed, True
            return removed, False

        def restore(removed):
            for q, x in removed:
                dom[q].append(x)

        def bt() -> bool:
            if not unassigned():
                return True
            k = select()
            for val in order_values(k):
                if sched.tried >= node_limit:
                    raise TimeoutError
                sched.tried += 1
                if isinstance(k, tuple):
                    if not self.charge_ok(k[1], val, groups, charge):
                        continue
                    charge[k[1]] = val
                else:
                    if not self.fits(k, val, groups, charge):
                        continue
                    assign[k] = val
                    groups.setdefault(val, []).append(k)
                removed, wiped = forward_check(k, val)
                if not wiped and bt():
                    return True
                restore(removed)
                if isinstance(k, tuple):
                    del charge[k[1]]
                else:
                    del assign[k]
                    groups[val].remove(k)
            return False

        try:
            ok = bt()
            sched.note = "" if ok else "unsatisfiable (search space exhausted)"
        except TimeoutError:
            ok = False
            sched.note = f"gave up after {node_limit} assignments"
        except RecursionError:
            ok = False
            sched.note = "recursion limit"
        sched.success = ok
        sched.assign, sched.charge = (dict(assign), dict(charge)) if ok else ({}, {})
        sched.time_s = time.perf_counter() - t0
        return sched

    # ------------------------------------------------------------ min-conflicts
    def min_conflicts(self, max_steps: int | None = None, seed: int = 0) -> Schedule:
        max_steps = max_steps or self.cfg.mc_max_steps
        rng = random.Random(seed)
        t0 = time.perf_counter()
        dom = self.initial_domains()
        sched = Schedule(method="min-conflicts")
        if any(not d for d in dom.values()):
            sched.note = "unsatisfiable: empty domain"
            sched.time_s = time.perf_counter() - t0
            return sched
        assign = {pid: rng.choice(dom[pid]) for pid in self.parcels}
        charge = {v: rng.choice(dom[("charge", v)]) for v in self.need_charge}
        groups = {}
        for pid, vs in assign.items():
            groups.setdefault(vs, set()).add(pid)

        def parcel_conf(pid, vs) -> int:
            v, s = vs
            g = groups.get(vs, set()) | {pid}
            c = 0
            c += len(g) > self.cap
            c += charge.get(v) == s
            p = self.parcels[pid]
            c += p.ford_dep and len({self.parcels[q].addr for q in g if self.parcels[q].ford_dep}) > 1
            c += self.tour(frozenset(self.parcels[q].addr for q in g), s) > self.L
            return c

        def charge_conf(v, s) -> int:
            c = bool(groups.get((v, s)))
            c += sum(1 for u, t in charge.items() if t == s and u != v) >= self.bays
            return c

        def conflicted():
            """Variables in conflict, evaluated trip by trip (one tour lookup per trip)."""
            out = []
            for (v, s), g in groups.items():
                if not g:
                    continue
                bad_all = (len(g) > self.cap or charge.get(v) == s or
                           self.tour(frozenset(self.parcels[q].addr for q in g), s) > self.L)
                fords = {self.parcels[q].addr for q in g if self.parcels[q].ford_dep}
                for q in g:
                    if bad_all or (self.parcels[q].ford_dep and len(fords) > 1):
                        out.append(q)
            out += [("charge", v) for v, s in charge.items() if charge_conf(v, s)]
            return out

        for step in range(max_steps):
            bad = conflicted()
            if not bad:
                sched.success = True
                break
            k = rng.choice(bad)
            sched.tried += 1
            if isinstance(k, tuple):
                v = k[1]
                scores = [(charge_conf(v, s), rng.random(), s) for s in dom[k]]
                charge[v] = min(scores)[2]
            else:
                old = assign[k]
                groups[old].discard(k)
                scores = [(parcel_conf(k, vs), rng.random(), vs) for vs in dom[k]]
                new = min(scores)[2]
                assign[k] = new
                groups.setdefault(new, set()).add(k)
        sched.conflicts = len(conflicted())
        sched.assign, sched.charge = dict(assign), dict(charge)
        sched.time_s = time.perf_counter() - t0
        if not sched.success:
            sched.note = f"{sched.conflicts} variables still in conflict after {max_steps} steps"
        return sched

    # ------------------------------------------------------------ independent checker
    def violations(self, sched: Schedule) -> dict:
        """Count violations of each constraint (used by tests and reports)."""
        out = {k: 0 for k in "abcdef"}
        caps = self.cfg.vehicle_capabilities
        for pid, (v, s) in sched.assign.items():
            p = self.parcels[pid]
            out["a"] += not (p.window[0] <= s <= p.window[1])
            out["b"] += not (p.cls == "standard" or p.cls in caps[v])
        for (v, s), g in sched.trips().items():
            out["c"] += len(g) > self.cap
            out["d"] += self.tour(frozenset(self.parcels[q].addr for q in g), s) > self.L
            out["f"] += len({self.parcels[q].addr for q in g if self.parcels[q].ford_dep}) > 1
            out["e"] += sched.charge.get(v) == s
        for v in self.need_charge:
            out["e"] += v not in sched.charge
        for s in set(sched.charge.values()):
            out["e"] += sum(1 for t in sched.charge.values() if t == s) > self.bays
        return out
