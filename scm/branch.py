"""Branch-and-Price: schließt die Restlücke eines Depots durch vollständige Fallunterscheidung.

Ein Knoten legt fest: Satelliten, die offen (``z1``) bzw. geschlossen (``z0``) sind, Märkte, die ein
Lager nicht beliefern darf (``forb``), und Märkte, die beliefert werden müssen (``must``).
Für jeden Knoten gilt für beliebige Preise ``pi`` (>= 0, bei ``must`` beliebig) die Lagrange-Schranke

    sum(pi) - Depotkosten + G_d + sum_{w in z1} (G_w - f_w) + sum_{w frei} max(0, G_w - f_w),

``G_w`` = bewiesene Obergrenze des Lagerproblems (LP über ALLE Routen, ``warehouse_bound``).
Kinder eines Knotens zerlegen ihn vollständig; ein Knoten entfällt nur, wenn seine Schranke
die beste Lösung nicht übertrifft.
"""
from __future__ import annotations

import heapq
import time
from dataclasses import dataclass, field

import numpy as np

from .global_opt import INF, Problem, _bits, _lp, _work, run_lp

I32 = np.int32
BLOCK = 1e6      # Preis, der einen Markt für ein Lager sperrt
ART = 1e5        # Strafkosten künstlicher Variablen für Pflichtmärkte


@dataclass
class Node:
    pi: np.ndarray                 # Startpreise (vom Elternknoten)
    bound: float
    cand: tuple                    # Lager, die noch offen sein dürfen (ohne Depot)
    z1: frozenset = frozenset()
    forb: dict = field(default_factory=dict)   # Lager -> Bitmaske gesperrter Märkte
    must: frozenset = frozenset()              # globale Marktindizes
    depth: int = 0


def blocked(P: Problem, w: int, pi: np.ndarray, mask: int) -> np.ndarray:
    if not mask:
        return pi
    q = pi.copy()
    q[P.spos[w][_bits(mask)]] = BLOCK
    return q


class NodeLP:
    """Master-LP eines Knotens über bekannte Spalten."""

    def __init__(self, P: Problem, d: int, node: Node, cols: dict, width: float):
        self.P, self.d, self.di, self.node = P, d, P.ids.index(d), node
        h = self.h = _lp()
        ns = self.ns = len(P.stores)
        for i in range(ns):
            h.addRow(1.0 if i in node.must else -INF, 1.0, 0, np.array([], I32), np.array([]))
        for i in node.must:
            h.addCol(-ART, 0.0, 1.0, 1, np.array([i], I32), np.ones(1))
        self.zcol, self.off, self.have, self.col = {}, {}, {}, []
        r = ns
        for w in (d, *node.cand):
            n = P.wh[w].n
            for _ in range(n):
                h.addRow(-INF, 0.0, 0, np.array([], I32), np.array([]))
            fixed = w == d or w in node.z1
            self.zcol[w] = h.getNumCol()
            h.addCol(0.0 if w == d else -float(P.F[self.di, P.ids.index(w)]), float(fixed), 1.0, n,
                     np.arange(r, r + n, dtype=I32), -np.ones(n))
            self.off[w], self.have[w] = r, {}
            r += n
            self.add(w, cols[w], width)

    def add(self, w, cols, width=np.inf):
        P, have, off, fb = self.P, self.have[w], self.off[w], self.node.forb.get(w, 0)
        base = P.margin[P.spos[w]] - self.node.pi[P.spos[w]]
        W = P.wh[w]
        for m, km in cols.items():
            if m & fb or km >= have.get(m, np.inf) - 1e-7:
                continue
            b = _bits(m)
            if width < 1e9 and base[b].sum() - W.fixed - W.kmc * km < -width:
                continue
            have[m] = km
            r = np.concatenate([P.spos[w][b], off + np.array(b)]).astype(I32)
            self.col.append((self.h.getNumCol(), w, m, km))
            self.h.addCol(P.value(w, m, km), 0.0, INF, len(r), r, np.ones(len(r)))

    def solve(self):
        run_lp(self.h, "Knoten-LP")
        s = self.h.getSolution()
        self.x = np.array(s.col_value)
        pi = np.array(s.row_dual)[: self.ns]
        free = np.zeros(self.ns, bool)
        free[list(self.node.must)] = True
        pi = np.where(free, pi, np.maximum(0.0, pi))
        return float(self.h.getInfo().objective_function_value) - self.P.dep[self.di], pi

    def z(self):
        return {w: float(self.x[c]) for w, c in self.zcol.items() if w != self.d}

    def assignment(self):
        a = {}
        for c, w, m, _ in self.col:
            if self.x[c] > 1e-9:
                for i in self.P.spos[w][_bits(m)]:
                    a[int(i), w] = a.get((int(i), w), 0.0) + float(self.x[c])
        return a


def lagrange(P, di, node, pi, g):
    """Schranke des Knotens und reduzierte Werte ``G_w - f_w`` je Lager."""
    r = {w: g[w] - float(P.F[di, P.ids.index(w)]) for w in node.cand}
    b = float(pi.sum() - P.dep[di] + g[P.ids[di]])
    return b + sum(v if w in node.z1 else max(0.0, v) for w, v in r.items()), r


def bound_node(P, d, node: Node, cols: dict, lb: float, pool, labels=1_000_000, tol=20.0, max_rounds=40):
    """LP-Schranke des Knotens. Liefert (Schranke, pi, r, g, NodeLP)."""
    di = P.ids.index(d)
    lp = NodeLP(P, d, node, cols, 6000.0)
    best = (np.inf, node.pi, {}, {})
    alpha, centre, whs = 0.5, node.pi, (d, *node.cand)
    order = sorted(whs, key=lambda w: -P.wh[w].n)
    for k in range(max_rounds):
        val, pi = lp.solve()
        pi = alpha * centre + (1 - alpha) * pi
        g = {}
        jobs = [(w, blocked(P, w, pi, node.forb.get(w, 0)), lp.have[w], labels) for w in order]
        for w, v, _mu, new, _s in pool.imap_unordered(_work, jobs, chunksize=1):
            g[w] = v
            new = {m: km for m, km in new.items() if not m & node.forb.get(w, 0)}
            for m, km in new.items():
                cols[w][m] = min(km, cols[w].get(m, np.inf))
            lp.add(w, new)
        b, r = lagrange(P, di, node, pi, g)
        if b < best[0] - 1e-6:
            best = (b, pi, r, g)
            centre, alpha = pi, 0.5
        else:
            alpha = max(0.0, alpha - 0.25)
        if best[0] <= lb or best[0] - val < tol:
            break
    lp.solve()
    return (*best, lp)


def fix_by_cost(node: Node, bound: float, r: dict, lb: float):
    """Lager, die bei den gefundenen Preisen nicht (z0) bzw. sicher (z1) in einer besseren Lösung sind.

    ``bound`` muss die Schranke zu genau den Preisen sein, aus denen ``r`` stammt.
    """
    gap = bound - lb
    cand = tuple(w for w in node.cand if w in node.z1 or r[w] >= -gap)
    z1 = node.z1 | {w for w in cand if r[w] > gap}
    return cand, z1


def satellite_leaves(P, d, root, cols, lb, pool, queue=None, deadline=float("inf"), log=print, on_save=lambda q, l: None):
    """Alle Satelliten-Auswahlen von Depot d, die ``lb`` noch übertreffen könnten.

    ``root`` = (Schranke, pi, g) der Wurzel. Liefert (Blätter [(Schranke, Satelliten)], offene Knoten).
    """
    di = P.ids.index(d)
    if queue is None:
        ub, pi, g = root
        r = {w: g[k] - P.F[di, k] for k, w in enumerate(P.ids) if w != d}
        b0 = float(pi.sum() - P.dep[di] + max(0.0, g[di]) + sum(max(0.0, v) for v in r.values()))
        queue = ([(-ub, 0, Node(pi, ub, tuple(w for w in r if r[w] >= lb - b0)))], [])
    q, leaves = queue
    heapq.heapify(q)
    cnt, n, t0 = max([x[1] for x in q], default=0) + 1, 0, time.time()
    while q and time.time() < deadline:
        nd = heapq.heappop(q)[2]
        n += 1
        b, pi, r, _, lp = bound_node(P, d, nd, cols, lb, pool)
        if min(b, nd.bound) > lb:
            cand, z1 = fix_by_cost(nd, b, r, lb)
            b = min(b, nd.bound)
            z, free = lp.z(), [w for w in cand if w not in z1]
            if not free:
                leaves.append((b, tuple(sorted(z1))))
            else:
                frac = [w for w in free if 1e-5 < z[w] < 1 - 1e-5]
                w = (max(frac, key=lambda w: min(z[w], 1 - z[w])) if frac
                     else max(free, key=lambda w: (z[w] > 0.5, r[w])))
                for zz, cc in ((z1 | {w}, cand), (z1, tuple(x for x in cand if x != w))):
                    heapq.heappush(q, (-b, cnt, Node(pi, b, cc, frozenset(zz), nd.forb, nd.must, nd.depth + 1)))
                    cnt += 1
        if n % 10 == 0 or not q:
            log(f"  Depot {d}: {n} Knoten, {len(q)} offen, {len(leaves)} Satelliten-Auswahlen übrig, "
                f"Schranke {max([-x[0] for x in q] + [x[0] for x in leaves], default=lb):,.2f}, {time.time()-t0:.0f} s")
        on_save(q, leaves)
    return leaves, q
