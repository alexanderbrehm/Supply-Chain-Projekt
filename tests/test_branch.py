"""Beweis-Bausteine gegen unabhängige vollständige Aufzählung auf kleinen Ausschnitten."""
import itertools

import highspy
import numpy as np
import pytest

from scm import leaves as leaves_mod
from scm.branch import Node, bound_node, lagrange
from scm.data import load_data
from scm.global_opt import Problem, _work, _bits
from scm import global_opt
from scm.io import load_network
from scm.leaves import LeafSearch
from scm.network import evaluate
from scm.single import solve_single

DATA = load_data()


class Serial:
    def imap_unordered(self, f, jobs, chunksize=1):
        return map(f, jobs)


def small(ws, keep, seed):
    """Problem, in dem nur ``keep`` Märkte der Lager ``ws`` eine positive Marge haben."""
    P = Problem(DATA)
    rng = np.random.default_rng(seed)
    pool = sorted({int(i) for w in ws for i in P.spos[w]})
    shared = [i for i in pool if all(i in P.spos[w] for w in ws)]
    pick = list(rng.choice(shared, min(len(shared), keep // 2 + 1), replace=False)) if len(ws) > 1 else []
    rest = [i for i in pool if i not in pick]
    pick = sorted({int(i) for i in [*pick, *rng.choice(rest, min(len(rest), keep - len(pick)), replace=False)]})
    m = np.full(len(P.margin), -5e4)
    m[pick] = rng.uniform(5e3, 9e4, len(pick))
    P.margin = m
    return P, pick


def brute(P, ws, pick):
    """MILP über alle Teilmengen (Reihenfolge per Permutation) – unabhängig vom Label-Pricing."""
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("threads", 1)          # wie im Löser, sonst Konflikt im HiGHS-Scheduler
    h.setOptionValue("mip_rel_gap", 0.0)
    a = {(i, w): h.addBinary() for i in pick for w in ws if i in P.spos[w]}
    visits = {k: [] for k in a}
    obj = []
    for w in ws:
        W = P.wh[w]
        loc = [int(np.flatnonzero(P.spos[w] == i)[0]) for i in pick if i in P.spos[w]]
        for k in range(1, len(loc) + 1):
            for c in itertools.combinations(loc, k):
                km = min(W.D[0, o[0] + 1] + sum(W.D[x + 1, y + 1] for x, y in zip(o, o[1:])) + W.D[o[-1] + 1, 0]
                         for o in itertools.permutations(c) if o[0] <= o[-1])
                if km + W.svc * k > W.horizon + 1e-6:
                    continue
                v = h.addIntegral(lb=0, ub=3)
                obj.append((P.margin[P.spos[w][list(c)]].sum() - W.fixed - W.kmc * km) / 3 * v)
                for b in c:
                    visits[int(P.spos[w][b]), w].append(v)
    for k, vs in visits.items():
        h.addConstr(sum(1.0 * v for v in vs) == 3 * a[k])
    for i in pick:
        q = [1.0 * a[i, w] for w in ws if (i, w) in a]
        if q:
            h.addConstr(sum(q) <= 1)
    h.maximize(sum(obj))
    return h.getInfo().objective_function_value


@pytest.mark.parametrize("w,seed", [(61, 1), (579, 2), (272, 3), (461, 4), (122, 5), (332, 6)])
def test_single_matches_brute_force(w, seed):
    P, pick = small([w], 7, seed)
    r = solve_single(P, w)
    want = max(0.0, brute(P, [w], pick))
    assert r.lb == pytest.approx(want, abs=0.6)
    assert want <= r.ub + 1e-6 <= r.lb + 1.1


@pytest.mark.parametrize("ws,seed", [((61, 63), 1), ((272, 273), 2), ((272, 276), 3), ((579, 540), 4), ((61, 77), 5)])
def test_leaf_search_matches_brute_force(ws, seed, monkeypatch):
    P, pick = small(ws, 7, seed)
    monkeypatch.setattr(leaves_mod, "_P", P)
    d, s = ws
    di = P.ids.index(d)
    want = max(brute(P, ws, pick), 0.0) - P.dep[di] - P.F[di, P.ids.index(s)]
    q = LeafSearch(P, -1e9, log=lambda *_: None)
    assert q.run([(d, (s,))], Serial())
    assert q.lb == pytest.approx(want, abs=2.0)


def test_node_bound_never_below_known_network(monkeypatch):
    """Die Knotenschranke mit den Satelliten der besten Lösung liegt über deren Gewinn."""
    P = Problem(DATA)
    monkeypatch.setattr(global_opt, "_P", P)
    net = load_network("results/global_start.json")
    profit = evaluate(DATA, net)["profit"]
    Z = tuple(sorted(net.satellites))
    node = Node(np.zeros(len(P.stores)), np.inf, Z, frozenset(Z))
    b, pi, r, g, _ = bound_node(P, net.depot, node, {w: {} for w in P.ids}, -np.inf, Serial(), tol=200.0)
    assert profit <= b < profit + 2e4
    assert lagrange(P, P.ids.index(net.depot), node, pi, g)[0] == pytest.approx(b)


def test_satellite_leaves_cover_every_better_choice(monkeypatch):
    """Auf einer Handvoll Lager: Jede Auswahl, deren Schranke ``lb`` übertrifft, bleibt als Blatt übrig."""
    from scm.branch import satellite_leaves

    P = Problem(DATA)
    monkeypatch.setattr(global_opt, "_P", P)
    d, some = 667, (61, 63, 272, 273)
    di = P.ids.index(d)
    # Startpreise so hoch, dass alle übrigen Lager wertlos sind: Fallunterscheidung nur über ``some``
    P.F[di, [k for k, w in enumerate(P.ids) if w not in some]] = 1e9
    cols = {w: {} for w in P.ids}
    full = {}
    for k in range(len(some) + 1):
        for Z in itertools.combinations(some, k):
            nd = Node(np.zeros(len(P.stores)), np.inf, Z, frozenset(Z))
            full[Z] = bound_node(P, d, nd, cols, -np.inf, Serial(), tol=5.0)[0]
    lb = sorted(full.values())[-4] - 100.0
    pi = np.zeros(len(P.stores))
    g = np.array([_work((w, pi, {}, 1_000_000))[1] if w in (d, *some) else 0.0 for w in P.ids])
    ub = float(P.upper_bounds(pi, g)[di])
    leaves, q = satellite_leaves(P, d, (ub, pi, g), cols, lb, Serial(), log=lambda *_: None)
    assert not q
    got = {z for _, z in leaves}
    assert {Z for Z, v in full.items() if v > lb + 25.0} <= got
    assert len(got) < len(full)


@pytest.mark.parametrize("empty", [True, False])
def test_leaf_search_survives_unfinished_warehouses(empty, monkeypatch):
    """Abgebrochene Lagerprobleme (leer oder mit Teillösung) ändern das Ergebnis nicht."""
    ws = (667, 61)
    P, pick = small(ws, 7, 1)
    monkeypatch.setattr(leaves_mod, "_P", P)
    di = P.ids.index(ws[0])
    want = max(brute(P, ws, pick), 0.0) - P.dep[di] - P.F[di, P.ids.index(ws[1])]
    cut = []

    def flaky(P, w, forb, plans, limit, log):
        r = solve_single(P, w, forb, plans=plans, log=log)
        if limit <= 1500:                      # erst der erneute Versuch bekommt genug Zeit
            cut.append(w)
            r.ub += 5e3
            if empty:
                r.lb, r.trips = 0.0, []
        return r

    monkeypatch.setattr(leaves_mod, "solve_single", flaky)
    q = LeafSearch(P, -1e9, log=lambda *_: None)
    assert q.run([(ws[0], (ws[1],))], Serial())
    assert cut and q.limit > 1500
    assert q.lb == pytest.approx(want, abs=2.0)
