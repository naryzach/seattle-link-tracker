"""
Tiny 2-D geometry + obstacle database + grid A* router used by build_board.py.
Pure Python (runs inside KiCad's bundled interpreter, which has no numpy).
All units are millimeters.
"""
from __future__ import annotations

import heapq
import math
from collections import defaultdict

BUCKET = 4.0  # spatial hash cell size, mm


def _pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _pt_rect(px, py, x0, y0, x1, y1):
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return math.hypot(dx, dy)


class Obstacles:
    """Copper objects that routes must keep clear of.  Each item is tagged with a net and layer set."""

    def __init__(self) -> None:
        self.items: list[tuple] = []
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)

    # --- registration -------------------------------------------------
    def _index(self, i: int, x0: float, y0: float, x1: float, y1: float) -> None:
        for ix in range(int(math.floor(x0 / BUCKET)), int(math.floor(x1 / BUCKET)) + 1):
            for iy in range(int(math.floor(y0 / BUCKET)), int(math.floor(y1 / BUCKET)) + 1):
                self.grid[(ix, iy)].append(i)

    def add_rect(self, x0, y0, x1, y1, net, layers):
        i = len(self.items)
        self.items.append(("rect", x0, y0, x1, y1, net, frozenset(layers)))
        self._index(i, x0 - 1, y0 - 1, x1 + 1, y1 + 1)

    def add_circle(self, x, y, r, net, layers):
        i = len(self.items)
        self.items.append(("circ", x, y, r, 0.0, net, frozenset(layers)))
        self._index(i, x - r - 1, y - r - 1, x + r + 1, y + r + 1)

    def add_seg(self, ax, ay, bx, by, w, net, layer):
        i = len(self.items)
        self.items.append(("seg", ax, ay, bx, by, w, net, frozenset([layer])))
        self._index(i, min(ax, bx) - w - 1, min(ay, by) - w - 1, max(ax, bx) + w + 1, max(ay, by) + w + 1)

    # --- queries -------------------------------------------------------
    def _near(self, x, y):
        return self.grid.get((int(math.floor(x / BUCKET)), int(math.floor(y / BUCKET))), ())

    def clearance_at(self, x, y, net, layer, limit=1e9):
        """Smallest edge distance from point (x,y) to any foreign-net copper on `layer` (negative = inside)."""
        best = limit
        for i in self._near(x, y):
            it = self.items[i]
            kind = it[0]
            if kind == "rect":
                _, x0, y0, x1, y1, n, ls = it
                if layer not in ls or (n == net and net):
                    continue
                d = _pt_rect(x, y, x0, y0, x1, y1)
            elif kind == "circ":
                _, cx, cy, r, _, n, ls = it
                if layer not in ls or (n == net and net):
                    continue
                d = math.hypot(x - cx, y - cy) - r
            else:
                _, ax, ay, bx, by, w, n, ls = it
                if layer not in ls or (n == net and net):
                    continue
                d = _pt_seg(x, y, ax, ay, bx, by) - w / 2
            if d < best:
                best = d
        return best

    def polyline_clear(self, pts, width, net, layer, clr, step=0.08):
        """True if a track of `width` along `pts` keeps `clr` from all foreign copper."""
        need = clr + width / 2
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            L = math.hypot(bx - ax, by - ay)
            n = max(1, int(L / step))
            for k in range(n + 1):
                t = k / n
                if self.clearance_at(ax + (bx - ax) * t, ay + (by - ay) * t, net, layer) < need - 1e-6:
                    return False
        return True

    def point_clear(self, x, y, radius, net, layers, clr):
        return all(self.clearance_at(x, y, net, ly) >= radius + clr - 1e-6 for ly in layers)


# ----------------------------------------------------------------------------------------------
# A* maze router (8 directions) on a lazily evaluated grid
# ----------------------------------------------------------------------------------------------
def astar(obs: Obstacles, start, goal, net, layer, width, clr, window, res=0.1, bend_penalty=0.6,
          free_radius=1.2, max_nodes=400000):
    """Route start->goal.  `window` = (x0, y0, x1, y1).  Cells within `free_radius` of start/goal are treated
    as free so the route may leave/enter pads of its own net.  Returns a simplified polyline or None."""
    need = clr + width / 2
    x0, y0, x1, y1 = window
    nx, ny = int((x1 - x0) / res) + 1, int((y1 - y0) / res) + 1

    def cell(p):
        return (int(round((p[0] - x0) / res)), int(round((p[1] - y0) / res)))

    def pos(c):
        return (x0 + c[0] * res, y0 + c[1] * res)

    s, g = cell(start), cell(goal)
    cache: dict[tuple[int, int], bool] = {}

    def free(c):
        r = cache.get(c)
        if r is None:
            if not (0 <= c[0] < nx and 0 <= c[1] < ny):
                r = False
            else:
                p = pos(c)
                if math.hypot(p[0] - start[0], p[1] - start[1]) <= free_radius or \
                        math.hypot(p[0] - goal[0], p[1] - goal[1]) <= free_radius:
                    r = obs.clearance_at(p[0], p[1], net, layer) >= -0.5 * width  # only avoid sitting on foreign copper
                else:
                    r = obs.clearance_at(p[0], p[1], net, layer) >= need - 1e-6
            cache[c] = r
        return r

    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    costs = [1, 1, 1, 1, 1.41421356, 1.41421356, 1.41421356, 1.41421356]
    openq = [(0.0, 0, s, -1)]
    gscore = {(s, -1): 0.0}
    came: dict = {}
    counter = 0
    expanded = 0
    best_end = None
    while openq:
        f, _, cur, d_in = heapq.heappop(openq)
        if cur == g:
            best_end = (cur, d_in)
            break
        if gscore.get((cur, d_in), 1e18) + 1e-9 < f - _h(cur, g, res) - 1e-6 and False:
            continue
        expanded += 1
        if expanded > max_nodes:
            break
        for di, (dx, dy) in enumerate(dirs):
            nb = (cur[0] + dx, cur[1] + dy)
            if not free(nb):
                continue
            if dx and dy and not (free((cur[0] + dx, cur[1])) and free((cur[0], cur[1] + dy))):
                continue  # no corner cutting
            ng = gscore[(cur, d_in)] + costs[di] + (bend_penalty if (d_in != -1 and di != d_in) else 0.0)
            key = (nb, di)
            if ng < gscore.get(key, 1e18):
                gscore[key] = ng
                came[key] = (cur, d_in)
                counter += 1
                heapq.heappush(openq, (ng + _h(nb, g, res), counter, nb, di))
    if best_end is None:
        return None
    # rebuild
    path = []
    key = best_end
    while key[1] != -1 or key[0] != s:
        path.append(pos(key[0]))
        key = came[key]
    path.append(pos(s))
    path.reverse()
    path[0] = tuple(start)
    path[-1] = tuple(goal)
    return _simplify(obs, path, net, layer, width, clr, free_radius, start, goal)


def _h(c, g, res):
    dx, dy = abs(c[0] - g[0]), abs(c[1] - g[1])
    return (max(dx, dy) + 0.41421356 * min(dx, dy))


def _simplify(obs, path, net, layer, width, clr, free_radius, start, goal):
    # drop collinear points first
    pts = [path[0]]
    for i in range(1, len(path) - 1):
        a, b, c = pts[-1], path[i], path[i + 1]
        if abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 1e-9:
            pts.append(b)
    pts.append(path[-1])
    # greedy line-of-sight shortcuts (any angle) where clear
    out = [pts[0]]
    i = 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1:
            if _seg_ok(obs, out[-1], pts[j], net, layer, width, clr, start, goal, free_radius):
                break
            j -= 1
        out.append(pts[j])
        i = j
    return out


def _seg_ok(obs, a, b, net, layer, width, clr, start, goal, free_radius):
    need = clr + width / 2
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(1, int(L / 0.1))
    for k in range(n + 1):
        t = k / n
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        near_end = (math.hypot(x - start[0], y - start[1]) <= free_radius or
                    math.hypot(x - goal[0], y - goal[1]) <= free_radius)
        c = obs.clearance_at(x, y, net, layer)
        if c < (-0.5 * width if near_end else need - 1e-6):
            return False
    return True
