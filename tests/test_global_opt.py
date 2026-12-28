"""Prüft das exakte Pricing und die Schranken gegen vollständige Aufzählung."""
from itertools import combinations

import numpy as np
import pytest

from scm.data import load_data
from scm.exact_pricing import Warehouse, triangle_violation
from scm.global_opt import THR, Problem, warehouse_bound
from scm.io import load_network
from scm.network import evaluate
from scm.routing import feasible, route_km, tsp_exact


@pytest.fixture(scope="module")
def data():
    return load_data()


def brute(data, W, prize):
    """Alle Marktmengen mit exakter TSP-Tour (unabhängig vom C++-Code)."""
    out = {}
    pos = [k for k in range(W.n) if prize[k] > -1e5]
    for size in range(1, len(pos) + 1):
        for s in combinations(pos, size):
            ids = [W.stores[k] for k in s]
            o = tsp_exact(data, W.id, ids)
            if feasible(data, W.id, o):
                m = sum(1 << k for k in s)
                out[m] = sum(prize[k] for k in s) - W.fixed - W.kmc * route_km(data, W.id, o)
    return out


@pytest.mark.parametrize("seed", range(12))
def test_pricing_matches_enumeration(data, seed):
    rng = np.random.default_rng(seed)
    tri = triangle_violation(data)
    while True:
        W = Warehouse(data, int(rng.choice(data.region_ids)), tri)
        if W.n >= 9:
            break
    prize = np.full(W.n, -1e6)
    near = np.argsort(W.D[0, 1:])[: 2 * 9]            # nahe Märkte => lange Touren
    pick = rng.choice(near, min(9, len(near)), replace=False)
    prize[pick] = rng.uniform(-6000, 45000, len(pick))     # auch Märkte, die Wert kosten
    ref = brute(data, W, prize)
    best = max(ref.values())
    for thr in (best - 1.0, best - 15000.0):
        assert W.price(prize, thr, mode=2).best == pytest.approx(best, abs=1e-4)
        assert W.price(prize, thr, mode=1).best > thr
        r = W.price(prize, thr, mode=0, max_out=5000)
        want = {m: v for m, v in ref.items() if v > thr + 1e-5}
        got = dict(zip(r.masks.tolist(), r.values.tolist()))
        assert set(want) <= set(got)
        assert all(got[m] == pytest.approx(want[m], abs=1e-4) for m in want)
    assert len(W.price(prize, best + 1e-3).masks) == 0


def test_warehouse_bound_is_dual_feasible(data):
    P = Problem(data)
    pi = P.margin * 0.8
    w, g, mu, new, _ = warehouse_bound(P, 271, pi, {})
    W = P.wh[w]
    assert g >= 0 and (mu >= 0).all()
    assert len(W.price(P.margin[P.spos[w]] - pi[P.spos[w]] - mu, 2 * THR).masks) == 0


def test_bound_dominates_known_solution(data):
    """Für beliebige Marktpreise darf die Schranke nie unter einer bekannten Lösung liegen."""
    P = Problem(data)
    net = load_network("results/milp_best.json")
    profit = evaluate(data, net)["profit"]
    for share in (0.55, 0.8, 0.95):
        pi = P.margin * share
        g = np.zeros(len(P.ids))
        for w in net.warehouses():      # übrige Lager tragen >= 0 bei
            g[P.ids.index(w)] = warehouse_bound(P, w, pi, {}, 20_000)[1]
        assert P.upper_bounds(pi, g)[P.ids.index(net.depot)] >= profit - 1e-6


def test_milp_without_dual_bound_proves_nothing(monkeypatch):
    """Zeitlimit ohne Solver-Schranke darf die Obergrenze eines Depots nicht senken."""
    from types import SimpleNamespace

    import scm.milp
    from scm.global_opt import GlobalSearch

    for dual, want in ((float("inf"), np.inf), (float("-inf"), np.inf), (120.0, 120.0)):
        res = SimpleNamespace(breakdown={"profit": 100.0}, dual_bound=dual, network=None, status="kTimeLimit")
        monkeypatch.setattr(scm.milp, "solve_milp", lambda *a, _r=res, **k: _r)
        gs = GlobalSearch.__new__(GlobalSearch)
        gs.data, gs.workers, gs.nets, gs.lb, gs.log = None, 1, {}, 200.0, lambda s: None
        gs.routes_of = lambda *a: []
        assert gs._milp(1, {}, 1.0, "Test") == want
