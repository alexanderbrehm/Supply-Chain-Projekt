"""Exakter ganzzahliger Bestwert eines einzelnen Lagers.

``solve_single(P, w, forb)``: höchster Jahresgewinn (ohne Lagerkosten), den Lager w allein erzielen kann,
wenn die Märkte in der Bitmaske ``forb`` gesperrt sind. Jeder Markt wird 0- oder 3-mal pro Woche beliefert.

Branch-and-Price: Ein Knoten legt die Zahl N der Wochenfahrten fest sowie Märkte, die beliefert werden müssen
(``y1``) bzw. nicht beliefert werden (``y0``). Sein LP über alle Routen (Spaltengenerierung mit exaktem Pricing)
liefert eine Obergrenze. Ist ein Markt im LP nur teilweise beliefert, wird nach ihm verzweigt; sonst werden alle
Routen aufgezählt, die in einer besseren Lösung des Knotens vorkommen können (Verlust je Fahrt <= Lücke), und
als MILP gelöst. U(N) ist konkav, N wird daher vom LP-Optimum nach außen abgearbeitet.
"""
from __future__ import annotations

import heapq
import time
from dataclasses import dataclass

import highspy
import numpy as np

from .exact_pricing import PricingLimit
from .global_opt import INF, THR, Problem, _bits, _lp, run_lp

I32 = np.int32
NONE = (np.array([], I32), np.array([]))
ART = 1e5         # Strafe für unerfüllte Vorgaben; jeder Wert > 0 lässt die LP-Schranke gültig
START_GAP = 1500.0  # EUR/Jahr; ist die übertragene Lösung schlechter, wird eine eigene Startlösung gesucht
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
        for i in range(W.n + 1):                      # künstliche Variablen (Zeile n: Fahrtenzahl)
            self.h.addCol(-ART, 0.0, INF if i == W.n else 0.0, 1, np.array([i], I32), np.ones(1))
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

    def solve(self, N=None, y1=0, y0=0):
        """Gültige Obergrenze, Marktpreise pi (>= 0 außer in ``y1``), Preis nu der Fahrtenzahl, Belieferung y."""
        W, h = self.W, self.h
        h.changeRowBounds(W.n, *((-INF, INF) if N is None else (float(N), float(N))))
        must = np.array([bool(y1 >> i & 1) for i in range(W.n)])
        out = np.array([bool(y0 >> i & 1) for i in range(W.n)])
        for i in range(W.n):
            h.changeRowBounds(i, 1.0 if must[i] else -INF, 0.0 if out[i] else 1.0)
            h.changeColBounds(i, 0.0, 1.0 if must[i] else 0.0)
        base = np.where(out, -1e6, self.base)
        while True:
            run_lp(h, f"LP Lager {W.id}")
            dual = np.array(h.getSolution().row_dual)
            pi, nu = np.where(must, dual[: W.n], np.maximum(0.0, dual[: W.n])), (0.0 if N is None else float(dual[W.n]))
            r = W.price(base - pi, THR, extra=3 * nu, max_out=60)
            if not sum(self.add(m, km) for m, km in zip(r.masks.tolist(), r.km.tolist())):
                slackv = THR
                if len(r.masks):
                    slackv = max(THR, W.price(base - pi, THR, mode=2, extra=3 * nu).best)
                y = np.array(h.getSolution().row_value)[: W.n]
                return float(pi[~out].sum()) + (N or 0) * nu + W.n * slackv, pi, nu, y

    def trips(self) -> float:
        return 3 * float(np.array(self.h.getSolution().col_value)[self.W.n:].sum())


def _milp(lp: _SingleLP, N, masks, kms, limit, y1=0, y0=0):
    """max Gewinn mit genau N Fahrten aus den gegebenen Routen -> (Wert, Schranke, Fahrten)."""
    W = lp.W
    n = len(masks)
    A = ((np.asarray(masks, np.uint64)[:, None] >> np.arange(W.n, dtype=np.uint64)) & np.uint64(1)).astype(float)
    val = (A @ lp.base - W.fixed - W.kmc * np.asarray(kms)) / 3.0
    h = highspy.Highs()
    for k, v in (("output_flag", False), ("threads", 1), ("time_limit", float(limit)), ("mip_rel_gap", 0.0),
                 ("mip_abs_gap", MIP_TOL)):
        h.setOptionValue(k, v)
    h.changeObjectiveSense(highspy.ObjSense.kMaximize)
    for _ in range(W.n):
        h.addRow(0.0, 0.0, 0, *NONE)
    h.addRow(float(N), float(N), 0, *NONE)
    for i in range(W.n):
        h.addCol(0.0, float(y1 >> i & 1), float(1 - (y0 >> i & 1)), 1, np.array([i], I32), np.array([-3.0]))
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


def transfer(P: Problem, w: int, forb: int, plan) -> tuple[float, list] | None:
    """Tourenplan (Marktlisten je Wochenfahrt) eines anderen Lagers auf Lager w übertragen, falls zulässig."""
    W = P.wh[w]
    loc = {i: b for b, i in enumerate(W.stores) if not forb >> b & 1}
    known, val, out = {}, 0.0, []
    for stores in plan:
        mine = tuple(sorted(loc[i] for i in stores if i in loc))
        if len(mine) < len(stores) and any(i not in W.stores for i in stores):
            return None
        if not mine:
            continue
        if mine not in known:
            prize = np.full(W.n, -1e6)
            prize[list(mine)] = 1e6               # beste Tour enthält alle Märkte oder ist unzulässig
            r = W.price(prize, 1e6 * (len(mine) - 0.5), mode=2, max_out=1)
            known[mine] = float(r.km[0]) if len(r.masks) and bin(int(r.masks[0])).count("1") == len(mine) else None
        km = known[mine]
        if km is None:
            return None
        val += (P.margin[P.spos[w][list(mine)]].sum() - W.fixed - W.kmc * km) / 3.0
        out.append((sum(1 << b for b in mine), km))
    return float(val), out


def transfer_routes(P: Problem, w: int, forb: int, plans) -> dict[int, float]:
    """Einzelne Fahrten anderer Lager als Routen von Lager w: nur erreichbare Märkte, notfalls einer weniger."""
    W = P.wh[w]
    loc = {i: b for b, i in enumerate(W.stores) if not forb >> b & 1}
    out: dict[int, float] = {}

    def add(mine):
        t = transfer(P, w, forb, [[W.stores[b] for b in mine]]) if mine else None
        if t and t[1]:
            out[t[1][0][0]] = t[1][0][1]
        return bool(t)

    for tour in {tuple(sorted(loc[i] for i in s if i in loc)) for plan in plans for s in plan}:
        if not add(tour):
            for b in tour:
                add(tuple(x for x in tour if x != b))
    return out


def solve_single(P: Problem, w: int, forb: int = 0, *, start=None, plans=(), limit: float = 1e9, log=None,
                 max_routes: int = 300_000, max_labels: int = 30_000_000, width0: float = 400.0) -> Single:
    """Exakt bis auf MIP_TOL, solange ``limit`` Sekunden reichen; ``ub`` ist in jedem Fall gültig."""
    t0 = time.time()
    W = P.wh[w]
    lp = _SingleLP(P, w, forb, start or {})
    if not (lp.base > 0).any():
        return Single(0.0, 0.0, [])
    u0 = lp.solve()[0]
    n0 = int(np.floor(lp.trips() + 1e-6))
    best = Single(0.0, 0.0, [])
    for plan in plans:
        t = transfer(P, w, forb, plan)
        if t and t[0] > best.lb:
            best.lb, best.trips = t
    if log and best.lb > 0:
        log(f"  Lager {w}: LP {u0:,.0f}, übertragene Startlösung {best.lb:,.0f}")
    heap, cnt, failed = [], 0, None

    def push(ub, N, y1=0, y0=0, sol=None, wd=width0, tl=20.0):
        nonlocal cnt
        if ub > best.lb + MIP_TOL:
            heapq.heappush(heap, (-ub, cnt, N, y1, y0, sol, wd, tl))
            cnt += 1

    def root(N):
        if N > 0:
            sol = lp.solve(N)
            push(sol[0], N, sol=sol)

    root(n0)
    root(n0 + 1)
    if u0 - best.lb > START_GAP:                     # Startlösung aus den bisher erzeugten Routen
        for m, km in transfer_routes(P, w, forb, plans).items():
            lp.add(m, km)
        for N in (n0, n0 + 1, n0 - 1):
            if N > 0:
                left = limit - (time.time() - t0)
                v, _, tr = _milp(lp, N, list(lp.have), list(lp.have.values()), max(1.0, min(20.0, left)))
                if v > best.lb:
                    best.lb, best.trips = v, tr
        if log:
            log(f"  Lager {w}: LP {u0:,.0f}, Startlösung aus {len(lp.have)} Routen {best.lb:,.0f}")
    opened = set()
    while heap and -heap[0][0] > best.lb + MIP_TOL:
        if time.time() - t0 > limit:
            break
        ub, _, N, y1, y0, sol, wd, tl = heapq.heappop(heap)
        ub = -ub
        if not (y1 or y0) and N not in opened:       # U konkav: Nachbar erst nötig, wenn U(N) > beste Lösung
            opened.add(N)
            root(N - 1 if N <= n0 else N + 1)
        _, pi, nu, y = sol
        part = np.where((y > 1e-5) & (y < 1 - 1e-5), np.minimum(y, 1 - y), 0.0)
        if part.max() > 0:
            i = 1 << int(part.argmax())
            for a, b in ((y1 | i, y0), (y1, y0 | i)):
                child = lp.solve(N, a, b)
                push(min(ub, child[0]), N, a, b, child)
            continue
        own = sol[0]                                 # Schranke zu genau diesen Preisen
        wd = min(own - best.lb + 1.0, wd)
        base = lp.base.copy()
        base[_bits(y0)] = -1e6
        try:
            r = W.price(base - pi, -3 * wd - 1e-3, mode=0, extra=3 * nu, max_out=max_routes, max_labels=max_labels)
        except PricingLimit as e:
            if log:
                log(f"  Lager {w} N={N}: {e}")
            failed = ub
            break
        if len(r.masks) > 4000 and wd > 25.0 and tl <= 20.0:      # erst mit wenigen, sehr guten Routen
            push(ub, N, y1, y0, sol, wd * max(0.3, 2000 / len(r.masks)), tl)
            continue
        t = time.time()
        v, b, tr = _milp(lp, N, r.masks, r.km, max(1.0, min(tl, limit - (time.time() - t0))), y1, y0)
        if log:
            log(f"  Lager {w} N={N} +{_bits(y1)} -{_bits(y0)}: U {ub:,.0f} Breite {wd:,.0f} {len(r.masks)} Routen "
                f"MILP {v:,.0f}/{b:,.0f} {time.time()-t:.1f}s")
        if v > best.lb:
            best.lb, best.trips = v, tr
        new = min(ub, max(b, own - wd))
        if new > best.lb + MIP_TOL:
            if b > own - wd and b > best.lb + MIP_TOL:      # MILP nicht fertig: mehr Zeit
                push(new, N, y1, y0, sol, wd, tl * 3)
            else:                                    # Schranke durch die Breite begrenzt
                gap = own - best.lb + 1.0
                push(new, N, y1, y0, sol, gap if gap <= 3 * wd else 1.7 * wd, max(tl, 21.0))
    best.ub = max([best.lb, *(-x[0] for x in heap), failed or -np.inf])
    best.seconds = time.time() - t0
    return best
