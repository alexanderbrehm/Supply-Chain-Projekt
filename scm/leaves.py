"""Letzte Stufe des Optimalitätsbeweises: feste Satelliten-Auswahl, exakt ganzzahlig.

Bei festem Depot und festen Satelliten beeinflussen sich die Lager nur über Märkte, die mehrere von ihnen
erreichen. Dürften alle Lager jeden erreichbaren Markt beliefern, wäre der Gewinn höchstens

    sum_w V_w - Fixkosten,        V_w = exakter Bestwert von Lager w allein (``solve_single``).

Beliefern zwei Lager in ihren Bestlösungen denselben Markt i, wird verzweigt: Entweder beliefert Lager w
Markt i nicht, oder kein anderes Lager beliefert ihn. Ohne Doppelbelieferung ist die Kombination ein
zulässiges Netz und die Schranke wird angenommen.
"""
from __future__ import annotations

import time

from .global_opt import Problem, _bits
from .single import MIP_TOL, Single, solve_single

_P: Problem | None = None


def _init(data):
    global _P
    _P = Problem(data)


def _job(a):
    (w, forb), start, limit = a
    lines = []
    r = solve_single(_P, w, forb, start=start, limit=limit, log=lines.append)
    return (w, forb), r, lines


class LeafSearch:
    def __init__(self, P: Problem, lb: float, cache=None, log=print, limit=3600.0):
        self.P, self.lb, self.log, self.limit = P, lb, log, limit
        self.cache: dict[tuple[int, int], Single] = cache if cache is not None else {}
        self.best = None                  # (Depot, [(w, Marktmenge, km)])
        self.unsolved: list = []

    def lookup(self, w: int, forb: int) -> Single | None:
        """Bekannter Wert; gilt auch, wenn die Lösung mit weniger Sperren die neuen Sperren schon einhält."""
        r = self.cache.get((w, forb))
        if r is None:
            for (v, f), q in self.cache.items():
                if v == w and f & forb == f and not any(m & forb for m, _ in q.trips):
                    r = self.cache[w, forb] = q
                    break
        return r

    def bound(self, d, Z, forb):
        P = self.P
        di = P.ids.index(d)
        fixed = float(P.dep[di] + sum(P.F[di, P.ids.index(w)] for w in Z))
        rs = {w: self.lookup(w, forb.get(w, 0)) for w in (d, *Z)}
        return rs, fixed

    def run(self, leaves, pool, on_save=lambda: None, deadline=float("inf"), tol=1.0) -> bool:
        """``leaves``: [(Depot, Satelliten)]. True, wenn alle Knoten erledigt sind."""
        t0 = time.time()
        nodes = [(d, tuple(Z), {}) for d, Z in leaves]
        level = 0
        self.nodes_done = 0
        while nodes:
            need = {}
            for d, Z, forb in nodes:
                for w in (d, *Z):
                    if self.lookup(w, forb.get(w, 0)) is None:
                        need[w, forb.get(w, 0)] = None
            self.log(f"Stufe {level}: {len(nodes)} Fälle, {len(need)} Lagerprobleme zu lösen")
            jobs = [(k, {}, self.limit) for k in sorted(need, key=lambda k: -self.P.wh[k[0]].n)]
            for k, r, _lines in pool.imap_unordered(_job, jobs, chunksize=1):
                self.cache[k] = r
                self.log(f"[{time.time()-t0:6.0f}s] Lager {k[0]} (gesperrt {[self.P.wh[k[0]].stores[b] for b in _bits(k[1])]}): "
                         f"{r.lb:,.2f} .. {r.ub:,.2f} EUR, {len(r.trips)} Fahrten, {r.seconds:.0f} s")
                on_save()
                if time.time() > deadline:
                    return False
            nxt = []
            for d, Z, forb in nodes:
                rs, fixed = self.bound(d, Z, forb)
                ub = sum(r.ub for r in rs.values()) - fixed
                self.nodes_done += 1
                if ub <= self.lb + tol:
                    continue
                serve: dict[int, list[int]] = {}
                for w, r in rs.items():
                    u = 0
                    for m, _ in r.trips:
                        u |= m
                    for b in _bits(u):
                        serve.setdefault(self.P.wh[w].stores[b], []).append(w)
                clash = {i: ws for i, ws in serve.items() if len(ws) > 1}
                if not clash:
                    v = sum(r.lb for r in rs.values()) - fixed
                    if v > self.lb + 1e-6:
                        self.lb = v
                        self.best = (d, [(w, m, km) for w, r in rs.items() for m, km in r.trips])
                        self.log(f"*** bessere Lösung {v:,.2f} EUR: Depot {d}, Satelliten {sorted(Z)}")
                    if ub > v + tol + MIP_TOL * len(rs):
                        self.unsolved.append((d, Z, forb, ub))
                        self.log(f"!!! nicht geschlossen: Depot {d}, {sorted(Z)}: {v:,.2f} .. {ub:,.2f}")
                    continue
                i = max(clash, key=lambda i: self.P.margin[self.P.pos[i]])
                w = clash[i][0]
                bit = {v: 1 << self.P.wh[v].stores.index(i) for v in (d, *Z) if i in self.P.wh[v].stores}
                nxt.append((d, Z, {**forb, w: forb.get(w, 0) | bit[w]}))
                nxt.append((d, Z, {**forb, **{v: forb.get(v, 0) | b for v, b in bit.items() if v != w}}))
            nodes = nxt
            level += 1
        return not self.unsolved
