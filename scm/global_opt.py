"""Globales Optimum über ALLE zulässigen Routen (Column Generation + Aufzählung).

Mathematik (alle Beträge EUR/Jahr, ``x_r`` = Anteil der 3 Wochenbesuche auf Route r):

* Für beliebige Marktpreise ``pi >= 0`` und jedes Depot d gilt die Lagrange-Schranke

      Gewinn(d) <= sum(pi) - Depotkosten(d) + G_d(pi) + sum_{w != d} max(0, G_w(pi) - f_w(d)),

  ``G_w(pi)`` = bester Wert von Lager w (LP über alle Routen von w) bei Marktwerten
  ``Marge - pi``; ``f_w(d)`` = Satellitenkosten + Lkw-Kosten vom Depot d.
* ``G_w`` wird nach oben durch jede dual zulässige Lösung ``mu >= 0`` abgeschätzt. Die
  Zulässigkeit prüft das exakte Pricing über alle elementaren 8-h-Touren. Die Schranke hängt
  damit nicht von Toleranzen des LP-Lösers ab.
* Netze, die besser als die beste bekannte Lösung sind, haben höchstens K Satelliten
  (``max_satellites``); in der Summe zählen daher nur die K größten Beiträge.
* Bleibt eine Restlücke ``gap``, können nur Lager mit ``f_w - G_w <= gap`` und nur Routen mit
  Verlust ``<= 3*gap`` in einer besseren Lösung vorkommen. Diese werden vollständig aufgezählt
  und als MILP gelöst.
"""
from __future__ import annotations

import pickle
import time
from multiprocessing import get_context
from pathlib import Path

import highspy
import numpy as np

from .data import WEEKS_PER_YEAR, Data
from .depot_search import truck_cost
from .exact_pricing import PricingLimit, Warehouse, _load, triangle_violation
from .network import Network, evaluate
from .routes_pool import Route

THR = 1e-4          # Pricing-Toleranz; wird in jeder Schranke aufgeschlagen
INF = highspy.kHighsInf
_E = (np.array([], np.int32), np.array([], float))


def _lp() -> highspy.Highs:
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("threads", 1)
    h.changeObjectiveSense(highspy.ObjSense.kMaximize)
    return h


def _bits(m: int) -> list[int]:
    out = []
    while m:
        b = m & -m
        out.append(b.bit_length() - 1)
        m ^= b
    return out


class Problem:
    def __init__(self, data: Data):
        self.data = data
        self.stores = data.stores
        self.pos = {i: k for k, i in enumerate(self.stores)}
        self.margin = np.array([data.margin(i) for i in self.stores])
        self.tri = triangle_violation(data)
        self.ids = [int(w) for w in data.region_ids]
        self.wh = {w: Warehouse(data, w, self.tri) for w in self.ids}
        self.spos = {w: np.array([self.pos[i] for i in self.wh[w].stores], int) for w in self.ids}
        self.sat = np.array([data.satellite_cost(w) for w in self.ids])
        self.dep = np.array([data.depot_cost(w) for w in self.ids])
        # F[d, w] = Fixkosten, wenn w Satellit von Depot d ist
        self.F = np.array([[self.sat[k] + truck_cost(data, d, w) for k, w in enumerate(self.ids)] for d in self.ids])
        # Märkte mit Marge <= 0 können nur schaden, solange die Rundung der Distanzmatrix
        # (Dreiecksungleichung bis auf ``tri`` erfüllt) weniger spart, als der Markt verliert.
        r = data.regions
        neg = (r["ExpGrossProfit"] - r["ExpStoreCosts"]).to_numpy()
        neg = neg[neg <= 0]
        w0 = self.wh[self.ids[0]]
        assert not len(neg) or -neg.max() > w0.kmc * self.tri and self.tri < w0.svc

    def value(self, w: int, mask: int, km: float) -> float:
        W = self.wh[w]
        return float(self.margin[self.spos[w][_bits(mask)]].sum()) - W.fixed - W.kmc * km

    def max_satellites(self, lb: float) -> int:
        """So viele Satelliten kann ein Netz mit Gewinn > ``lb`` höchstens haben: Selbst wenn alle
        Märkte ohne Tourkosten beliefert würden, zehren mehr Fixkosten den Vorsprung auf."""
        room = self.margin.sum() - self.dep.min() - lb
        return max(0, int(np.floor(room / (self.F + np.diag(np.full(len(self.ids), INF))).min())))

    def upper_bounds(self, pi: np.ndarray, g: np.ndarray, k: int | None = None) -> np.ndarray:
        """Schranke für jedes Depot (Vektor in Reihenfolge ``ids``), höchstens ``k`` Satelliten."""
        s = np.maximum(0.0, g[None, :] - self.F)
        np.fill_diagonal(s, 0.0)
        if k is not None and k < s.shape[1]:
            s = -np.partition(-s, k, axis=1)[:, :k]
        return pi.sum() - self.dep + np.maximum(g, 0.0) + s.sum(axis=1)


# ---------------------------------------------------------------- Teilproblem je Lager
_P: Problem | None = None


def _init(data: Data) -> None:
    global _P
    _P = Problem(data)


def warehouse_bound(P: Problem, w: int, pi: np.ndarray, cols: dict[int, float], max_labels: int = 20_000_000):
    """Gültige Obergrenze für G_w(pi), Dualwerte mu und neu gefundene Spalten."""
    W = P.wh[w]
    if not W.n:
        return w, 0.0, np.zeros(0), {}, 0.0
    t0 = time.perf_counter()
    base = P.margin[P.spos[w]] - pi[P.spos[w]]
    h = _lp()
    for _ in range(W.n):
        h.addRow(-INF, 1.0, 0, *_E)
    known: dict[int, float] = {}      # Marktmenge -> kürzeste bisher bekannte Tour (km)
    new: dict[int, float] = {}

    def good(mu):   # Spalten, die bei den Schlusspreisen weniger als 1000 EUR verlieren
        out = {}
        for m, km in new.items():
            b = _bits(m)
            if (base[b] - mu[b]).sum() - W.fixed - W.kmc * km > -1000.0:
                out[m] = km
        return out

    def add(m: int, km: float) -> None:
        idx = np.array(_bits(m), np.int32)
        h.addCol(float(base[idx].sum()) - W.fixed - W.kmc * km, 0.0, INF, len(idx), idx, np.ones(len(idx)))
        known[m] = km

    for m, km in cols.items():
        add(m, km)
    while True:
        mu = np.zeros(W.n)
        if known:
            h.run()
            if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
                raise RuntimeError(f"LP Lager {w}: {h.getModelStatus().name}")
            mu = np.maximum(0.0, np.array(h.getSolution().row_dual))
        r = W.price(base - mu, THR, max_labels=max_labels)
        if r.limit is not None:     # Aufwandslimit: gröbere, aber gültige Schranke
            return w, float(mu.sum()) + W.n * max(THR, r.limit), mu, good(mu), time.perf_counter() - t0
        if not len(r.masks):
            # dual zulässig bis auf THR je Route; jede Route enthält >= 1 Markt => sum x <= n
            return w, float(mu.sum()) + W.n * THR, mu, good(mu), time.perf_counter() - t0
        fresh = 0
        for m, km in zip(r.masks.tolist(), r.km.tolist()):
            if km < known.get(m, np.inf) - 1e-7:
                add(m, km)
                new[m] = km
                fresh += 1
        if not fresh:  # nur LP-Toleranz: verbleibende Verletzung in die Schranke aufnehmen
            v = W.price(base - mu, THR, mode=2).best
            return w, float(mu.sum()) + W.n * max(THR, v), mu, good(mu), time.perf_counter() - t0


def _work(a):
    return warehouse_bound(_P, *a)


# ---------------------------------------------------------------- Master für ein Depot
class Master:
    """LP über die bekannten Spalten; wächst mit und startet jede Runde aus der letzten Basis."""

    def __init__(self, P: Problem, depot: int, max_sats: int):
        self.P, self.depot, self.di = P, depot, P.ids.index(depot)
        self.h = _lp()
        self.ns = len(P.stores)
        self.rows = self.ns + 1
        for _ in range(self.ns):
            self.h.addRow(-INF, 1.0, 0, *_E)
        self.h.addRow(-INF, float(max_sats + 1), 0, *_E)      # Satelliten + Depot
        self.off: dict[int, int] = {}
        self.done: dict[int, dict[int, float]] = {}
        self.zcol: dict[int, int] = {}

    def set_depot(self, depot: int) -> None:
        """Anderes Depot: nur Kosten und Schranken der Lagervariablen ändern sich."""
        self.depot, self.di = depot, self.P.ids.index(depot)
        for w, c in self.zcol.items():
            dep = w == depot
            self.h.changeColCost(c, 0.0 if dep else -float(self.P.F[self.di, self.P.ids.index(w)]))
            self.h.changeColBounds(c, float(dep), 1.0)

    def sync(self, whs, cols) -> None:
        P, h = self.P, self.h
        for w in whs:
            n = P.wh[w].n
            if w not in self.off:
                self.off[w], self.done[w] = self.rows, {}
                for _ in range(n):
                    h.addRow(-INF, 0.0, 0, *_E)
                dep = w == self.depot
                f = 0.0 if dep else P.F[self.di, P.ids.index(w)]
                idx = np.append(np.arange(self.rows, self.rows + n), self.ns).astype(np.int32)
                self.zcol[w] = h.getNumCol()
                h.addCol(-f, float(dep), 1.0, n + 1, idx, np.append(-np.ones(n), 1.0))
                self.rows += n
            have, off = self.done[w], self.off[w]
            for m, km in cols[w].items():
                if km < have.get(m, np.inf) - 1e-7:
                    have[m] = km
                    b = _bits(m)
                    r = np.concatenate([P.spos[w][b], off + np.array(b)]).astype(np.int32)
                    h.addCol(P.value(w, m, km), 0.0, INF, len(r), r, np.ones(len(r)))

    def solve(self):
        self.h.run()
        if self.h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            raise RuntimeError(f"Master: {self.h.getModelStatus().name}")
        pi = np.maximum(0.0, np.array(self.h.getSolution().row_dual)[: self.ns])
        return float(self.h.getInfo().objective_function_value) - self.P.dep[self.di], pi


# ---------------------------------------------------------------- Gesamtlauf
class GlobalSearch:
    KEEP = ("cols", "ub", "dual", "lp", "nets", "stage", "stuck", "active", "rounds", "elapsed")

    def __init__(self, data: Data, incumbent: Network, state_file: Path, workers: int = 4,
                 save_every: float = 600.0, log=print):
        self.P = Problem(data)
        self.data = data
        self.file = Path(state_file)
        self.workers, self.save_every, self.log = workers, save_every, log
        self.cols: dict[int, dict[int, float]] = {w: {} for w in self.P.ids}
        self.ub = np.full(len(self.P.ids), np.inf)
        self.dual: dict[int, tuple] = {}         # Depot -> (ub, pi, g, mus) der besten Schranke
        self.lp: dict[int, float] = {}           # Depot -> LP-Wert über alle Routen (konvergiert)
        self.nets: dict[int, Network] = {incumbent.depot: incumbent}
        self.stage: dict[int, tuple] = {}        # Depot -> (Breite, Zeitlimit) der nächsten Aufzählung
        self.stuck: dict[int, float] = {}        # Aufzählung zu groß
        self.verbose = False
        self.active: list[int] = []
        self.best = incumbent
        self.lb = evaluate(data, incumbent)["profit"]
        self.rounds = 0
        self.labels = 60_000            # Aufwandslimit je Pricing, wächst bei Bedarf
        self.elapsed = 0.0
        self._t = self._saved = time.time()
        if self.file.exists():
            s = pickle.loads(self.file.read_bytes())
            for k in self.KEEP:
                setattr(self, k, s[k])
            if s["lb"] > self.lb:
                self.best, self.lb = s["best"], s["lb"]
            log(f"Fortsetzung: {self.rounds} Runden, {self.elapsed/3600:.2f} h, bester Gewinn {self.lb:,.2f}")

    def save(self, force: bool = True) -> None:
        if not force and time.time() - self._saved < self.save_every:
            return
        now = time.time()
        self.elapsed += now - self._t
        self._t = self._saved = now
        s = {k: getattr(self, k) for k in
             (*self.KEEP, "best", "lb")}
        keep = set(self.open_depots(0.0))        # Dualwerte erledigter Depots werden nicht mehr gebraucht
        s["dual"] = {d: v for d, v in self.dual.items() if d in keep}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(s))
        tmp.replace(self.file)

    def seed(self, pool: list[Route]) -> None:
        for r in pool:
            W = self.P.wh[r.warehouse]
            m = sum(1 << W.stores.index(i) for i in r.stores)
            self.cols[r.warehouse][m] = min(r.km, self.cols[r.warehouse].get(m, np.inf))

    def _round(self, pool, pi):
        """Exakte Schranken aller Lager für ``pi``; verbessert die Schranke jedes Depots."""
        P = self.P
        g = np.zeros(len(P.ids))
        mus = {}
        order = sorted(P.ids, key=lambda w: -P.wh[w].n)
        slow = (0.0, 0)
        for w, val, mu, new, sec in pool.imap_unordered(_work, [(w, pi, self.cols[w], self.labels) for w in order], chunksize=2):
            g[P.ids.index(w)] = val
            mus[w] = mu
            slow = max(slow, (sec, w))
            self.cols[w].update(new)
        ub = P.upper_bounds(pi, g, P.max_satellites(self.lb))
        for k in np.flatnonzero(ub < self.ub - 1e-6):
            self.dual[P.ids[k]] = (float(ub[k]), pi, g, mus)
        self.ub = np.minimum(self.ub, ub)
        self.rounds += 1
        self.slow = f"max {slow[0]:.0f} s (Lager {slow[1]})"
        return g, ub

    def routes_of(self, whs, cols=None) -> list[Route]:
        out = []
        for w in whs:
            W = self.P.wh[w]
            for m, km in (cols or self.cols)[w].items():
                b = _bits(m)
                out.append(Route(w, tuple(sorted(W.stores[k] for k in b)), W.fixed / 156 + W.kmc / 156 * km,
                                 km, (km + W.svc * len(b)) / 50.0))
        return out

    def open_depots(self, tol: float) -> list[int]:
        o = np.argsort(-self.ub)
        return [self.P.ids[k] for k in o if self.ub[k] > self.lb + tol]

    def run(self, deadline: float, tol: float = 1.0) -> bool:
        """Läuft bis zum Beweis (True) oder bis ``deadline`` (False, Zustand gespeichert).

        Phase 1: LP-Schranke über alle Routen für jedes Depot, das die beste Lösung noch schlagen
                 könnte; dazu je Depot ein MILP über die besten Routen (verbessert die Lösung).
        Phase 2: Restlücke schließen, höchstes Depot zuerst (``_tighten``).
        """
        _load()
        with get_context("fork").Pool(self.workers, _init, (self.data,)) as pool:
            master = None
            while todo := [d for d in self.open_depots(tol) if d not in self.lp]:
                d = self.best.depot if self.best.depot in todo else todo[0]
                if master is None:
                    master = Master(self.P, d, self.P.max_satellites(self.lb))
                if not self._lp_bound(pool, master, d, tol, deadline):
                    self.save()
                    return False
                self.save(False)
        while todo := [d for d in self.open_depots(tol) if d not in self.stuck]:
            if time.time() > deadline - 60:
                break
            self._tighten(todo[0], deadline)
            self.save()
        self.save()
        return not self.open_depots(tol)

    def _lp_bound(self, pool, master, d, tol, deadline) -> bool:
        P, di = self.P, self.P.ids.index(d)
        n_open = len([x for x in self.open_depots(tol) if x not in self.lp])
        base = {d, self.best.depot} | self.best.satellites
        act = sorted(base | (set(self.active) or {w for w in P.ids if self.cols[w]}))
        alpha, r0, t0 = 0.6, self.rounds, time.time()
        self.labels = 60_000
        master.set_depot(d)
        while True:
            t = time.time()
            c = self.dual.get(d)
            master.sync(act, self.cols)
            val, pi = master.solve()
            if c is not None:       # Stabilisierung: zwischen bestem Dualpunkt und LP-Dualwerten
                pi = alpha * c[1] + (1 - alpha) * pi
            before = self.ub[di]
            tm = time.time() - t
            g, ub = self._round(pool, pi)
            act = sorted(set(act) | {w for k, w in enumerate(P.ids) if g[k] > P.F[di, k]})
            self.active = act
            if ub[di] >= before - 1e-6 or self.ub[di] - val < 20_000:
                self.labels = min(1_000_000, self.labels * 2)
            alpha = 0.6 if ub[di] < before - 1e-6 else max(0.0, alpha - 0.3)
            if self.rounds - r0 <= 2 or self.verbose:
                self.log(f"    Runde {self.rounds}: LP {val:,.0f} | Schranke {ub[di]:,.0f} (min {self.ub[di]:,.0f}) | "
                         f"{tm:.0f}+{time.time()-t-tm:.0f} s, {self.slow}")
            self.save(False)
            if self.ub[di] <= self.lb + tol or self.ub[di] - val < 100.0 or self.rounds - r0 >= 60:
                break
            if time.time() > deadline:
                return False
        if self.ub[di] > self.lb + tol:
            self.lp[d] = val
            self._milp(d, self._columns(d, 1500.0), min(120.0, max(10.0, deadline - time.time())), "Spalten")
        self.log(f"Depot {d}: LP {val:,.2f}, Schranke {self.ub[di]:,.2f} | beste Lösung {self.lb:,.2f} | "
                 f"Obergrenze {self.global_ub():,.2f} | LP offen {n_open} | {self.rounds-r0} Runden, "
                 f"{time.time()-t0:.0f} s")
        return True

    def global_ub(self) -> float:
        return max(self.lb, float(self.ub.max()))

    def _columns(self, d: int, loss: float) -> dict[int, dict[int, float]]:
        """Bekannte Routen, die bei den Schlusspreisen höchstens ``loss`` verlieren."""
        P, di = self.P, self.P.ids.index(d)
        _, pi, g, mus = self.dual[d]
        out = {}
        for k, w in enumerate(P.ids):
            if not P.wh[w].n or (w != d and P.F[di, k] - g[k] > loss):
                continue
            price = pi[P.spos[w]] + mus[w]
            c = {m: km for m, km in self.cols[w].items() if P.value(w, m, km) - price[_bits(m)].sum() > -loss}
            if c:
                out[w] = c
        return out

    def _milp(self, d, cols, limit, what) -> float:
        """MILP über ``cols``; aktualisiert die beste Lösung und liefert die Obergrenze des MILP."""
        from .milp import solve_milp

        t = time.time()
        highspy.Highs.resetGlobalScheduler(True)     # LPs laufen mit 1 Thread, das MILP mit mehreren
        try:
            res = solve_milp(self.data, self.routes_of(list(cols), cols), d, time_limit=limit,
                             threads=self.workers, verbose=False, initial=self.nets.get(d))
        except RuntimeError as e:
            self.log(f"  MILP Depot {d} ({what}): {e}")
            return np.inf
        finally:
            highspy.Highs.resetGlobalScheduler(True)
        profit = res.breakdown["profit"]
        # Bei Zeitlimit vor der ersten LP-Lösung hat HiGHS noch keine Schranke (±inf): nichts bewiesen.
        bound = max(profit, res.dual_bound) if np.isfinite(res.dual_bound) else np.inf
        if d not in self.nets or profit > evaluate(self.data, self.nets[d])["profit"]:
            self.nets[d] = res.network
        self.log(f"  MILP Depot {d} ({what}): {len(cols)} Lager, {sum(map(len, cols.values()))} Routen -> "
                 f"{profit:,.2f}, MILP-Schranke {bound:,.2f}, {res.status}, {time.time()-t:.0f} s")
        if profit > self.lb + 1e-6:
            self.log(f"  *** bessere Lösung: {profit:,.2f} EUR (+{profit-self.lb:,.2f}), Depot {d}, "
                     f"Satelliten {sorted(res.network.satellites)}")
            self.best, self.lb = res.network, profit
        return bound

    def _tighten(self, d: int, deadline: float) -> None:
        """Senkt die Schranke von Depot d durch Aufzählung.

        Jedes Netz mit Gewinn > ``ub - width`` besteht nur aus Lagern und Routen, die zusammen
        höchstens ``width`` verlieren.  Diese werden VOLLSTÄNDIG aufgezählt.  Mit der Schranke B des
        MILP darüber gilt: Gewinn(d) <= max(B, ub - width).
        """
        P, di = self.P, self.P.ids.index(d)
        ub, pi, g, mus = self.dual[d]
        width, limit = self.stage.get(d, (250.0, 300.0))
        width = min(width, ub - self.lb)
        cols = {}
        try:
            for k, w in enumerate(P.ids):
                W = P.wh[w]
                loss = 0.0 if w == d else max(0.0, P.F[di, k] - g[k])
                if not W.n or loss > width:
                    continue
                r = W.price(P.margin[P.spos[w]] - pi[P.spos[w]] - mus[w], -3.0 * (width - loss) - 1e-3,
                            mode=0, max_out=300_000, max_labels=2_000_000)
                if len(r.masks):
                    cols[w] = dict(zip(r.masks.tolist(), r.km.tolist()))
        except PricingLimit as e:
            self.log(f"  Depot {d}: Aufzählung mit Breite {width:,.0f} zu groß ({e})")
            self.stuck[d] = width
            return
        b = self._milp(d, cols, max(30.0, min(limit, deadline - time.time())), f"vollständig, Breite {width:,.0f}")
        new = max(b, ub - width)
        self.ub[di] = min(self.ub[di], new)
        # Engpass bestimmt den nächsten Schritt: Breite oder Rechenzeit
        self.stage[d] = (width * 2, limit) if b <= ub - width else (width, limit * 2)
        self.log(f"Depot {d}: Schranke {self.ub[di]:,.2f} | beste Lösung {self.lb:,.2f} | Obergrenze "
                 f"{self.global_ub():,.2f} | offene Depots {len(self.open_depots(1.0))}")
