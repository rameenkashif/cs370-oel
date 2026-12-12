"""The OEL planner wrapped behind the two functions the project handout asks for:

    planner.cost(a, b)          cheapest travel cost from cell a to cell b
    planner.plan(start, goals)  route that visits every goal cell (and optionally returns)

A Planner holds one cost map: plain terrain costs, or risk-aware costs
c' = c * (1 + lambda * P(delay)) from the Bayesian network (Task 3), plus closed cells
(road closures, the rival). Legs are planned with our OEL A* (src/search.py) and the OEL
tunnel-aware heuristic; costs come from our own Dijkstra (no library search).
"""
from __future__ import annotations
import dataclasses, heapq, itertools

import numpy as np

from src.world import World
from src.problem import DeliveryProblem
from src.search import astar
from src.heuristics import make_heuristic

MOVES = ((1, 0), (-1, 0), (0, 1), (0, -1))
INF = float("inf")


class Planner:
    def __init__(self, w: World, cost: np.ndarray | None = None, blocked=frozenset()):
        self.w = w
        self.cost_map = w.cost if cost is None else cost
        self.blocked = frozenset(blocked)
        # a World copy whose cost array is the (possibly risk-aware) map, for the OEL A*
        self.world = dataclasses.replace(w, cost=self.cost_map)
        self._maps = {}

    # ------------------------------------------------------------ cost(a, b)
    def _to_target(self, target) -> dict:
        """Backward Dijkstra from target: d[cell] = cheapest cost cell -> target."""
        if target in self._maps:
            return self._maps[target]
        w, cm = self.w, self.cost_map
        rev_tunnel = {b: a for a, b in w.tunnels.items()}
        d = {target: 0.0}
        pq = [(0.0, target)]
        while pq:
            du, u = heapq.heappop(pq)
            if du > d[u]:
                continue
            steps = [((u[0] + dr, u[1] + dc), float(cm[u])) for dr, dc in MOVES]
            if u in rev_tunnel:
                steps.append((rev_tunnel[u], w.tunnel_cost))
            for v, c in steps:
                if not (0 <= v[0] < w.n and 0 <= v[1] < w.n) or w.grid[v] < 0 or v in self.blocked:
                    continue
                if du + c < d.get(v, INF):
                    d[v] = du + c
                    heapq.heappush(pq, (du + c, v))
        self._maps[target] = d
        return d

    def cost(self, a, b) -> float:
        """Cheapest travel cost from a to b (inf if b is unreachable)."""
        return 0.0 if a == b else self._to_target(tuple(b)).get(tuple(a), INF)

    # ------------------------------------------------------------ order of the goals
    def tour_order(self, start, goals: list, end=None) -> tuple:
        """Visiting order: nearest neighbour, then 2-opt improvement (exact for <= 7 goals
        by trying all orders). Returns (order, estimated cost)."""
        goals = list(dict.fromkeys(tuple(g) for g in goals if tuple(g) != tuple(start)))
        if not goals:
            return [], (self.cost(start, end) if end else 0.0)

        def length(order):
            pts = [start] + list(order) + ([end] if end else [])
            return sum(self.cost(a, b) for a, b in zip(pts, pts[1:]))

        if len(goals) <= 7:
            best = min(itertools.permutations(goals), key=length)
            return list(best), length(best)
        order, cur, left = [], start, set(goals)
        while left:                                       # nearest neighbour
            nxt = min(left, key=lambda g: self.cost(cur, g))
            order.append(nxt); left.discard(nxt); cur = nxt
        improved = True
        while improved:                                   # 2-opt
            improved = False
            for i in range(len(order) - 1):
                for j in range(i + 1, len(order)):
                    cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                    if length(cand) + 1e-9 < length(order):
                        order, improved = cand, True
        return order, length(order)

    # ------------------------------------------------------------ plan(start, goals)
    def leg(self, a, b) -> list:
        """Cells from a to b (inclusive) with the OEL A* and our tunnel-aware heuristic."""
        if a == b:
            return [a]
        p = DeliveryProblem(self.world, a, [b], blocked_cells=self.blocked - {b})
        r = astar(p, make_heuristic("tunnel_mst", p))
        return [s[0] for s in r.path] if r.success else []

    def plan(self, start, goals: list, end=None) -> dict:
        """Route from start through every goal (and to `end` if given)."""
        order, est = self.tour_order(start, goals, end)
        cells, cur = [tuple(start)], tuple(start)
        for g in order + ([tuple(end)] if end else []):
            part = self.leg(cur, g)
            if not part:
                return {"ok": False, "order": order, "cells": cells, "cost": INF}
            cells += part[1:]
            cur = g
        return {"ok": True, "order": order, "cells": cells, "cost": self.path_cost(cells)}

    def path_cost(self, cells: list) -> float:
        """Cost of a cell path under this planner's cost map (tunnel jumps cost tunnel_cost)."""
        tot = 0.0
        for a, b in zip(cells, cells[1:]):
            if self.w.tunnels.get(a) == b:
                tot += self.w.tunnel_cost
            elif a != b:
                tot += float(self.cost_map[b])
        return tot


def risk_cost_map(w: World, p_delay: np.ndarray, lam: float) -> np.ndarray:
    """Task 3: c' = c * (1 + lambda * P(delay)) for every passable cell."""
    return np.where(np.isfinite(w.cost), w.cost * (1.0 + lam * p_delay), np.inf)
