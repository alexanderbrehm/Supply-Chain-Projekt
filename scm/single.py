"""Exakter ganzzahliger Bestwert eines einzelnen Lagers.

``solve_single(P, w, forb)``: höchster Jahresgewinn (ohne Lagerkosten), den Lager w allein erzielen kann,
wenn die Märkte in der Bitmaske ``forb`` gesperrt sind. Jeder Markt wird 0- oder 3-mal pro Woche beliefert.

Für jede Zahl N von Wochenfahrten: LP über alle Routen (Spaltengenerierung, exaktes Pricing) liefert
U(N) >= Bestwert(N); U ist konkav in N. Ist U(N) > beste Lösung, werden alle Routen aufgezählt, die in
einer besseren Lösung vorkommen können (Verlust je Fahrt <= Lücke), und als MILP gelöst.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import highspy
import numpy as np

from .exact_pricing import PricingLimit
from .global_opt import INF, THR, Problem, _bits, _lp

I32 = np.int32
NONE = (np.array([], I32), np.array([]))
MIP_TOL = 0.5     # EUR/Jahr; wird zur Schranke addiert


@dataclass
class Single:
    lb: float                 # Wert der besten gefundenen Lösung
    ub: float                 # bewiesene Obergrenze
    trips: list               # [(Marktmenge, km)] je Wochenfahrt
    seconds: float = 0.0


class _SingleLP:
    def __init__(self, P: Problem, w: int, forb: int, start: dict):
        self.W, W = P.wh[w], P.wh[w]
        self.base = P.margin[P.spos[w]].copy()
        self.base[_bits(forb)] = -1e6
        self.h = _lp()
        for _ in range(W.n):
            self.h.addRow(-INF, 1.0, 0, *NONE)
        self.h.addRow(-INF, INF, 0, *NONE)            # 3 * sum x = N
        self.h.addCol(-1e6, 0.0, INF, 1, np.array([W.n], I32), np.ones(1))
        self.have: dict[int, float] = {}
        for m, km in start.items():
            if not m & forb:
                self.add(m, km)

    def add(self, m, km):
        if km >= self.have.get(m, np.inf) - 1e-7:
            return 0
        self.have[m] = km
        b = _bits(m)
        self.h.addCol(self.base[b].sum() - self.W.fixed - self.W.kmc * km, 0.0, INF, len(b) + 1,
                      np.array([*b, self.W.n], I32), np.array([1.0] * len(b) + [3.0]))
        return 1

    def solve(self, N=None):
        """Gültige Obergrenze, Marktpreise pi >= 0 und Preis nu je x-Einheit (N=None: Fahrtenzahl frei)."""
        W, h = self.W, self.h
        h.changeRowBounds(W.n, *((-INF, INF) if N is None else (float(N), float(N))))
        while True:
            h.run()
            if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
                raise RuntimeError(f"LP Lager {W.id}: {h.getModelStatus().name}")
            dual = np.array(h.getSolution().row_dual)
            pi, nu = np.maximum(0.0, dual[: W.n]), (0.0 if N is None else float(dual[W.n]))
            r = W.price(self.base - pi, THR, extra=3 * nu, max_out=60)
            if not sum(self.add(m, km) for m, km in zip(r.masks.tolist(), r.km.tolist())):
                slackv = THR
                if len(r.masks):
                    slackv = max(THR, W.price(self.base - pi, THR, mode=2, extra=3 * nu).best)
                return float(pi.sum()) + (N or 0) * nu + W.n * slackv, pi, nu


def _milp(lp: _SingleLP, N, masks, kms, limit, start=None, seed=0):
    """max Gewinn mit genau N Fahrten aus den gegebenen Routen -> (Wert, Schranke, Fahrten)."""
    W = lp.W
    n = len(masks)
    A = ((np.asarray(masks, np.uint64)[:, None] >> np.arange(W.n, dtype=np.uint64)) & np.uint64(1)).astype(float)
    val = (A @ lp.base - W.fixed - W.kmc * np.asarray(kms)) / 3.0
    h = highspy.Highs()
    for k, v in (("output_flag", False), ("threads", 1), ("time_limit", float(limit)), ("mip_rel_gap", 0.0),
                 ("mip_abs_gap", MIP_TOL), ("random_seed", seed)):
        h.setOptionValue(k, v)
    h.changeObjectiveSense(highspy.ObjSense.kMaximize)
    for _ in range(W.n):
        h.addRow(0.0, 0.0, 0, *NONE)
    h.addRow(float(N), float(N), 0, *NONE)
    for i in range(W.n):
        h.addCol(0.0, 0.0, 1.0, 1, np.array([i], I32), np.array([-3.0]))
    B = np.hstack([A, np.ones((n, 1))])
    ci = np.nonzero(B)
    st = np.concatenate([[0], np.cumsum(B.sum(1).astype(int))])[:-1].astype(I32)
    h.addCols(n, val, np.zeros(n), np.full(n, 3.0), len(ci[1]), st, ci[1].astype(I32), np.ones(len(ci[1])))
    t = n + W.n
    h.changeColsIntegrality(t, np.arange(t, dtype=I32), np.full(t, int(highspy.HighsVarType.kInteger), np.uint8))
    h.run()
    s, info = h.getModelStatus(), h.getInfo()
    if s == highspy.HighsModelStatus.kInfeasible:
        return -np.inf, -np.inf, []
    bound = float(info.mip_dual_bound)
    if not np.isfinite(bound):
        bound = np.inf
    if info.primal_solution_status != 2:
        return -np.inf, bound, []
    x = np.array(h.getSolution().col_value)[W.n:]
    tr = [(int(masks[j]), float(kms[j])) for j in np.flatnonzero(x > 0.5) for _ in range(int(round(x[j])))]
    return float(sum(val[j] * round(x[j]) for j in np.flatnonzero(x > 0.5))), bound, tr


def solve_single(P: Problem, w: int, forb: int = 0, *, start=None, limit: float = 1e9, log=None,
                 max_routes: int = 300_000, max_labels: int = 30_000_000, width0: float = 400.0) -> Single:
    """Exakt bis auf MIP_TOL, solange ``limit`` Sekunden reichen; ``ub`` ist in jedem Fall gültig."""
    t0 = time.time()
    W = P.wh[w]
    lp = _SingleLP(P, w, forb, start or {})
    if not (lp.base > 0).any():
        return Single(0.0, 0.0, [])
    u0, pi, _ = lp.solve()
    x = np.array(lp.h.getSolution().col_value)[1:]
    n0 = 3 * x.sum()
    best = Single(0.0, 0.0, [])
    done: dict[int, float] = {}      # N -> gültige Obergrenze
    U = {}

    def u(N):
        if N not in U:
            U[N] = lp.solve(N) if N > 0 else (0.0, None, 0.0)
        return U[N]

    lo, hi = int(np.floor(n0 + 1e-6)), int(np.floor(n0 + 1e-6)) + 1
    width = {}
    while True:
        # Kandidaten: konkav, daher vom LP-Optimum nach außen, bis U(N) <= beste Lösung
        for N, step in ((lo, -1), (hi, 1)):
            while N >= 0 and u(N)[0] > best.lb + MIP_TOL:
                done.setdefault(N, u(N)[0])
                N += step
        todo = [N for N, b in done.items() if b > best.lb + MIP_TOL]
        if not todo or time.time() - t0 > limit:
            break
        N = max(todo, key=lambda N: done[N])
        ub, pi, nu = u(N)
        gap = ub - best.lb
        wd = min(gap, width.get(N, width0))
        try:
            r = W.price(lp.base - pi, -3 * wd - 1e-3, mode=0, extra=3 * nu, max_out=max_routes, max_labels=max_labels)
        except PricingLimit as e:
            if log:
                log(f"  Lager {w} N={N}: {e}")
            break
        t = time.time()
        v, b, tr = _milp(lp, N, r.masks, r.km, max(5.0, limit - (time.time() - t0)))
        if log:
            log(f"  Lager {w} N={N}: U {ub:,.0f} Breite {wd:,.0f} {len(r.masks)} Routen MILP {v:,.0f}/{b:,.0f} {time.time()-t:.1f}s")
        if v > best.lb:
            best.lb, best.trips = v, tr
        done[N] = min(done[N], max(b, ub - wd))
        width[N] = wd * 2.5
        if v > -np.inf:                       # nächste Breite: gerade groß genug für den Beweis
            width[N] = max(wd * 1.2, min(width[N], ub - best.lb + 1.0))
    best.ub = max([best.lb, *done.values()])
    best.seconds = time.time() - t0
    return best
