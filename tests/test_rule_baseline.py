"""Tests für die regelbasierte Baseline (Aufgabe 1)."""
from __future__ import annotations

import pytest

from scm.data import load_data
from scm.network import evaluate
from scm.rule_baseline import build_rule_baseline, delivery_cost_share, nearest_neighbour_routes
from scm.routing import feasible


@pytest.fixture(scope="module")
def data():
    return load_data("Projektdateien")


@pytest.fixture(scope="module")
def baseline(data):
    return build_rule_baseline(data, radius_km=100.0)


def test_baseline_is_feasible_and_profitable(data, baseline):
    net, result, _ = baseline
    again = evaluate(data, net)  # strenge Validierung
    assert again["profit"] == pytest.approx(result["profit"])
    assert result["profit"] > 0


def test_every_store_covers_its_delivery_cost(data, baseline):
    net, _, _ = baseline
    share = delivery_cost_share(data, net)
    assert all(data.margin(i) >= share[i] for i in net.stores)


def test_every_satellite_covers_its_fixed_cost(data, baseline):
    from scm.rule_baseline import truck_cost

    net, _, _ = baseline
    for s in net.satellites:
        margin = sum(data.margin(i) for i in net.stores if net.assignment[i] == s)
        assert margin >= data.satellite_cost(s) + truck_cost(data, net.depot, s)


def test_nearest_neighbour_routes_cover_all_and_are_feasible(data):
    w = 221
    stores = [i for i in data.stores if feasible(data, w, [i])][:12]
    routes = nearest_neighbour_routes(data, w, stores)
    assert sorted(i for r in routes for i in r) == sorted(stores)
    assert all(feasible(data, w, r) for r in routes)
