"""Daily parcel orders (Task 2 input), seeded from the CMS-ID instance hash."""
from __future__ import annotations
from dataclasses import dataclass

import numpy as np

from src.stats import seed_for
from src.project.config import CLASS_PROBS, zone_of


@dataclass
class Parcel:
    pid: int
    addr: int                 # index into cfg.addresses (S{addr+1})
    cell: tuple
    cls: str                  # standard / cold_chain / hazmat
    window: tuple             # (first slot, last slot), inclusive
    ford_dep: bool            # destination cannot be reached as cheaply without crossing a ford
    zone: str
    rush: bool = False        # added by a rush_parcel disruption

    @property
    def name(self) -> str:
        return f"P{self.pid}"


FORD_DETOUR = 1.25   # an address is ford-dependent if avoiding fords costs > 25 % more


def ford_dependent_addresses(w, cfg) -> set:
    """Addresses that are fords, or whose cheapest route from the depot without fords costs more
    than FORD_DETOUR x the normal cost (or is impossible)."""
    from src.project.api import Planner
    no_ford = Planner(w, blocked={tuple(map(int, c)) for c in np.argwhere(w.grid == 3)})
    plain = Planner(w)
    out = set()
    for i, a in enumerate(cfg.addresses):
        if w.grid[a] == 3 or no_ford.cost(w.start, a) > FORD_DETOUR * plain.cost(w.start, a):
            out.add(i)
    return out


def generate_parcels(w, cfg, n: int, tag: str = "day", day: int = 0, start_id: int = 0,
                     ford_dep: set | None = None) -> list:
    """n parcels: uniform address, class drawn from CLASS_PROBS restricted to the instance's
    special classes, window of width time_window_width_slots at a uniform start slot."""
    rng = np.random.default_rng(seed_for(f"parcels|{tag}", w.inst["instance_id"], day))
    ford_dep = ford_dependent_addresses(w, cfg) if ford_dep is None else ford_dep
    classes = ["standard"] + list(cfg.special_parcel_classes)
    probs = np.array([CLASS_PROBS.get(c, 0.15) for c in classes])
    probs = probs / probs.sum()
    width = cfg.time_window_width_slots
    out = []
    for k in range(n):
        a = int(rng.integers(len(cfg.addresses)))
        start = int(rng.integers(0, cfg.horizon_slots - width + 1))
        cell = cfg.addresses[a]
        out.append(Parcel(start_id + k, a, cell, str(rng.choice(classes, p=probs)),
                          (start, start + width - 1), a in ford_dep, zone_of(cell, w.n)))
    return out
