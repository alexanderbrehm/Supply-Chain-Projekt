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
    (w, forb), plans, limit = a
    lines = []
    r = solve_single(_P, w, forb, plans=plans, limit=limit, log=lines.append)
    return (w, forb), r, lines


class LeafSearch:
    def __init__(self, P: Problem, lb: float, cache=None, log=print, limit=1500.0):
        self.P, self.lb, self.log, self.limit = P, lb, log, limit
        self.cache: dict[tuple[int, int], Single] = cache if cache is not None else {}
        self.partial: list = []           # (Lager, Teillösung) nicht fertig gelöster Lager: nur Startpläne
        self._reopen(lambda k, r: not r.trips)       # ohne Startlösung abgebrochen: neu rechnen
        self.best = None                  # (Depot, [(w, Marktmenge, km)])
        self.unsolved: list = []
        self.nodes_done = 0
        self.proved = lb                  # am Ende bewiesen: kein geprüfter Fall liegt darüber

    def _reopen(self, which) -> int:
        """Nicht fertig gelöste Lager aus dem Zwischenspeicher nehmen; ihre Teillösung bleibt Startplan."""
        ks = [k for k, r in self.cache.items() if r.ub > r.lb + 2 * MIP_TOL and which(k, r)]
        for k in ks:
            self.partial.append((k[0], self.cache.pop(k)))
        return len(ks)

    def lookup(self, w: int, forb: int) -> Single | None:
        """Bekannter Wert; gilt auch, wenn die Lösung mit weniger Sperren die neuen Sperren schon einhält."""
        r = self.cache.get((w, forb))
        if r is None:
            for (v, f), q in self.cache.items():
                if v == w and f & forb == f and not any(m & forb for m, _ in q.trips):
                    r = self.cache[w, forb] = q
                    break
        return r

    def upper(self, w: int, forb: int) -> float:
        """Obergrenze ohne neue Rechnung: Zusätzliche Sperren können den Bestwert nur senken."""
        return min((r.ub for (v, f), r in self.cache.items() if v == w and f & forb == f), default=float("inf"))

    def bound(self, d, Z, forb):
        P = self.P
        di = P.ids.index(d)
        fixed = float(P.dep[di] + sum(P.F[di, P.ids.index(w)] for w in Z))
        rs = {w: self.lookup(w, forb.get(w, 0)) for w in (d, *Z)}
        return rs, fixed

    def plans(self, w: int):
        """Tourenpläne bereits gelöster Lager, die Lager w auch fahren könnte (nächste zuerst)."""
        P = self.P
        near = sorted((float(P.data.d(w, v)), v, f) for (v, f), r in self.cache.items() if r.trips)
        near = [(v, r) for v, r in self.partial if v == w and r.trips] + [(v, self.cache[v, f]) for _, v, f in near[:12]]
        out = []
        for v, r in near:
            p = [tuple(P.wh[v].stores[b] for b in _bits(m)) for m, _ in r.trips]
            if p not in out:
                out.append(p)
        return out

    def _solve(self, pool, keys):
        """Erst alle Lagerprobleme mit kurzem Zeitlimit, dann die schweren mit den Plänen der Nachbarn."""
        keys = sorted(keys, key=lambda k: self.P.wh[k[0]].n)
        for limit in (min(60.0, self.limit), self.limit):
            hard = []
            if not hasattr(pool, "apply_async"):          # seriell (Tests)
                results = (_job((k, self.plans(k[0]), limit)) for k in keys)
            else:
                results = self._dynamic(pool, keys, limit)
            for k, r, lines in results:
                if r.ub > r.lb + 2 * MIP_TOL and limit < self.limit:
                    hard.append(k)
                    self.cache[k] = r                      # Teillösung dient anderen als Startplan
                else:
                    yield k, r, lines
            for k in hard:
                self.partial.append((k[0], self.cache.pop(k)))
            keys = hard

    def _dynamic(self, pool, keys, limit):
        keys, running = list(keys), []
        while keys or running:
            while keys and len(running) < pool._processes:
                k = keys.pop(0)
                running.append(pool.apply_async(_job, ((k, self.plans(k[0]), limit),)))
            ready = [x for x in running if x.ready()]
            for x in ready:
                running.remove(x)
                yield x.get()
            if not ready:
                time.sleep(0.05)

    def run(self, leaves, pool, on_save=lambda: None, deadline=float("inf"), tol=1.0) -> bool:
        """``leaves``: [(Depot, Satelliten)]. True, wenn alle Knoten erledigt sind.

        Ein nicht fertig gelöstes Lager geht mit gültiger Obergrenze ein; oft reicht das. Nur wenn am Ende
        Fälle offen sind, werden ihre Lager mit der vierfachen Zeit erneut gerechnet.
        """
        while not self._run(leaves, pool, on_save, deadline, tol):
            if time.time() > deadline or not self.unsolved:
                return False
            ws = {w for d, Z, _, _ in self.unsolved for w in (d, *Z)}
            if not self._reopen(lambda k, r: k[0] in ws):
                return False
            leaves = list(dict.fromkeys((d, Z) for d, Z, _, _ in self.unsolved))
            self.unsolved, self.limit = [], 4 * self.limit
            self.log(f"{len(leaves)} Fälle offen, neuer Versuch mit {self.limit:,.0f} s je Lager")
        return True

    def _run(self, leaves, pool, on_save, deadline, tol) -> bool:
        t0 = time.time()
        nodes = [(d, tuple(Z), {}) for d, Z in leaves]
        level = 0
        while nodes:
            need, keep = {}, []
            for d, Z, forb in nodes:
                fixed = float(self.P.dep[self.P.ids.index(d)] + sum(self.P.F[self.P.ids.index(d), self.P.ids.index(w)] for w in Z))
                if sum(self.upper(w, forb.get(w, 0)) for w in (d, *Z)) - fixed <= self.lb + tol:
                    self.nodes_done += 1
                    self.proved = max(self.proved, self.lb + tol)
                    continue
                keep.append((d, Z, forb))
                for w in (d, *Z):
                    if self.lookup(w, forb.get(w, 0)) is None:
                        need[w, forb.get(w, 0)] = None
            nodes = keep
            self.log(f"Stufe {level}: {len(nodes)} Fälle, {len(need)} Lagerprobleme zu lösen")
            for k, r, _lines in self._solve(pool, list(need)):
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
                    self.proved = max(self.proved, ub)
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
                    self.proved = max(self.proved, ub)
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
