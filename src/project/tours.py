"""Trip cost used by constraint (d): depot -> addresses -> depot with the OEL planner's cost(a, b)."""
from __future__ import annotations


class TourCost:
    """Callable tour_cost(address_indices, slot). planners_for_slot(slot) returns the Planner
    whose cost map applies in that slot (plain map, or the risk-aware map for C2)."""

    def __init__(self, w, cfg, planner_for_slot):
        self.w, self.cfg = w, cfg
        self.planner_for_slot = planner_for_slot
        self._cache = {}

    def __call__(self, addrs: frozenset, slot: int) -> float:
        pl = self.planner_for_slot(slot)
        key = (id(pl), addrs)
        if key not in self._cache:
            cells = [self.cfg.addresses[a] for a in sorted(addrs)]
            self._cache[key] = pl.tour_order(self.w.start, cells, end=self.w.start)[1]
        return self._cache[key]
