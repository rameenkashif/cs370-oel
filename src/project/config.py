"""Semester project: instance extension + our modelling constants.

The project extension comes from the instructor's `make_project_extension` (a different slice of
the same CMS-ID hash, so the OEL city is unchanged). Everything is overridable for the viva:
    cfg = load_project(fleet_size=4, risk_lambda=2.0, slot_len=110)
"""
from __future__ import annotations
from dataclasses import dataclass, field, fields

import numpy as np

from oel_instance import make_project_extension
from src.world import CMS_IDS, World, load_world
from src.stats import seed_for

ZONES = ["NW", "NE", "SW", "SE"]
CLASS_PROBS = {"standard": 0.70, "cold_chain": 0.15, "hazmat": 0.15}


@dataclass
class ProjectConfig:
    # ---- from the instance (make_project_extension)
    fleet_size: int
    vehicle_capacity: int
    vehicle_capabilities: list
    special_parcel_classes: list
    parcels_per_day: int
    stress_test_parcels: int
    horizon_slots: int
    time_window_width_slots: int
    charging_bays: int
    bn_extra_causes: list
    risk_lambda: float
    disruptions: list
    # ---- our modelling choices (documented in docs/project_models.md)
    slot_len: int = 130             # time units in one slot (1 time unit = 1 cost unit at normal speed)
    trip_budget: int = 94           # constraint (d): planned trip cost must fit; 130 / 94 = 1.4 safety
                                    # margin for slips and delays (calibrated in proj_t2_csp)
    n_addresses: int = 16           # customer addresses: S1..S4 are the OEL stops, S5..S16 seeded
    rival_period: int = 5           # the rival moves one cell every rival_period time units
    days: int = 12                  # simulated days for the C0/C1/C2 comparison
    csp_node_limit: int = 200_000   # backtracking gives up after this many assignments
    mc_max_steps: int = 50_000      # min-conflicts step limit
    bn_samples: int = 5000          # simulator runs used to estimate the CPTs (>= 2000)
    addresses: list = field(default_factory=list)

    @property
    def rush_slots(self) -> set:
        """Morning and evening rush: slots 1-2 and the two before the last."""
        h = self.horizon_slots
        return {1, 2, h - 3, h - 2}


def zone_of(cell, n: int) -> str:
    """Quadrant of the city: NW / NE / SW / SE."""
    r, c = cell
    return ("N" if r < n // 2 else "S") + ("W" if c < n // 2 else "E")


def make_addresses(w: World, k: int) -> list:
    """Customer addresses: the four OEL stops first, then free cells seeded from the instance id
    (not the depot, not a tunnel mouth, spread out: at least 3 apart)."""
    addrs = list(w.stops)
    rng = np.random.default_rng(seed_for("addresses", w.inst["instance_id"]))
    free = [tuple(map(int, c)) for c in np.argwhere(w.grid >= 0)]
    order = rng.permutation(len(free))
    for i in order:
        c = free[i]
        if len(addrs) >= k:
            break
        if c == w.start or c in w.tunnels or c in addrs:
            continue
        if all(abs(c[0] - a[0]) + abs(c[1] - a[1]) >= 3 for a in addrs):
            addrs.append(c)
    return addrs


def load_project(w: World | None = None, **overrides) -> tuple:
    """Returns (world, project config). Overrides may target either the project config
    (fleet_size, risk_lambda, slot_len, ...) or the OEL world (slip_probability, ...)."""
    names = {f.name for f in fields(ProjectConfig)}
    world_over = {k: v for k, v in overrides.items() if k not in names}
    proj_over = {k: v for k, v in overrides.items() if k in names}
    w = w or load_world(**world_over)
    ext = make_project_extension(CMS_IDS)
    cfg = ProjectConfig(**ext)
    for k, v in proj_over.items():
        setattr(cfg, k, v)
    if len(cfg.vehicle_capabilities) != cfg.fleet_size:      # fleet size changed at the viva
        caps = list(cfg.vehicle_capabilities)
        while len(caps) < cfg.fleet_size:
            caps.append(["standard"])
        cfg.vehicle_capabilities = caps[:cfg.fleet_size]
    if not cfg.addresses:
        cfg.addresses = make_addresses(w, cfg.n_addresses)
    return w, cfg
