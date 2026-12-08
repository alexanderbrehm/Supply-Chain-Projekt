"""Regelbasierte Baseline (Aufgabe 1): ein Netz nach einfachen Faustregeln.

Die fünf Regeln sind bewusst einfach und einzeln begründbar:

1. Märkte:     nur Regionen, in denen der Rohertrag die Marktkosten übersteigt.
2. Depot:      der „Schwerpunkt“ der Märkte – die Region mit der kleinsten
               margengewichteten Entfernung zu allen Märkten.
3. Satelliten: Märkte, die weiter als ``radius_km`` vom nächsten Lager
               entfernt sind, gelten als „schlecht erreichbar“.  Ein Satellit
               wird dort eröffnet, wo er die meiste Marge solcher Märkte
               abdeckt – aber nur, wenn diese Marge seine Fixkosten
               (Satellit + wöchentlicher Lkw) deckt.
4. Zuordnung und Touren: jeder Markt zum nächsten Lager; Touren nach dem
               Prinzip „nächster Nachbar“, bis die 8-Stunden-Schicht voll ist.
               Jede Tour wird dreimal pro Woche gefahren.
5. Kostendeckung: Jeder Markt muss seinen Anteil an den Tourkosten tragen
               (Tourkosten gleichmäßig auf die Märkte der Tour verteilt).
               Märkte, die das nicht schaffen, werden gestrichen, und
               Satelliten, deren Märkte ihre Fixkosten nicht mehr decken,
               werden geschlossen.  Danach werden die Touren neu gebildet;
               das wird wiederholt, bis sich nichts mehr ändert.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .data import Data, WEEKS_PER_YEAR
from .network import Network, evaluate
from .routing import feasible, route_cost


@dataclass
class RuleBaselineLog:
    """Kennzahlen der einzelnen Regelschritte, für Folien und Nachvollziehbarkeit."""

    n_positive_margin: int = 0
    depot: int = 0
    satellites_opened: list[int] = field(default_factory=list)
    n_unreachable: int = 0
    rounds: list[dict[str, object]] = field(default_factory=list)


def truck_cost(data: Data, depot: int, satellite: int) -> float:
    """Jährliche Lkw-Kosten Depot <-> Satellit."""
    p = data.params
    return WEEKS_PER_YEAR * p["lkw_lieferungen_pro_woche_pro_zwischenlager"] * (
        p["lkw_fixkosten_pro_fahrt"] + p["lkw_kosten_pro_km"] * 2.0 * data.d(depot, satellite)
    )


def choose_depot(data: Data, stores: list[int]) -> int:
    """Regel 2: Region mit der kleinsten margengewichteten Distanzsumme."""
    regions = [int(r) for r in data.region_ids]
    return min(regions, key=lambda w: sum(data.margin(i) * data.d(w, i) for i in stores))


def choose_satellites(data: Data, depot: int, stores: list[int], radius_km: float) -> list[int]:
    """Regel 3: Satelliten greedy für schlecht erreichbare Märkte."""
    regions = [int(r) for r in data.region_ids]
    satellites: list[int] = []
    while True:
        warehouses = [depot] + satellites
        far = [i for i in stores if min(data.d(w, i) for w in warehouses) > radius_km]
        if not far:
            return satellites

        def covered_margin(w: int) -> float:
            return sum(data.margin(i) for i in far if data.d(w, i) <= radius_km)

        best = max(regions, key=covered_margin)
        if covered_margin(best) < data.satellite_cost(best) + truck_cost(data, depot, best):
            return satellites
        satellites.append(best)


def nearest_neighbour_routes(data: Data, warehouse: int, stores: list[int]) -> list[list[int]]:
    """Regel 4: Touren nach „nächster Nachbar“, bis die Schicht voll ist."""
    left = set(stores)
    routes: list[list[int]] = []
    while left:
        route: list[int] = []
        current = warehouse
        while True:
            nxt = next(
                (i for i in sorted(left, key=lambda i: (data.d(current, i), i))
                 if feasible(data, warehouse, route + [i])),
                None,
            )
            if nxt is None:
                break
            route.append(nxt)
            left.remove(nxt)
            current = nxt
        if not route:
            raise ValueError(f"store not reachable from warehouse {warehouse}: {sorted(left)}")
        routes.append(route)
    return routes


def _build_network(data: Data, depot: int, satellites: list[int], stores: set[int]) -> Network:
    """Regel 4: Zuordnung zum nächsten erreichbaren Lager und Touren bilden."""
    visits = int(round(data.params["transporter_lieferungen_pro_woche_pro_markt"]))
    warehouses = [depot] + list(satellites)
    stores = {i for i in stores if any(feasible(data, w, [i]) for w in warehouses)}
    assignment = {
        i: min((w for w in warehouses if feasible(data, w, [i])), key=lambda w: (data.d(w, i), w))
        for i in stores
    }
    used = set(assignment.values())
    satellites = [s for s in satellites if s in used]
    routes = {}
    for w in [depot] + satellites:
        base = nearest_neighbour_routes(data, w, sorted(i for i in stores if assignment[i] == w))
        routes[w] = [list(r) for r in base for _ in range(visits)]
    return Network(depot=depot, satellites=set(satellites), stores=stores,
                   assignment=assignment, routes=routes)


def delivery_cost_share(data: Data, net: Network) -> dict[int, float]:
    """Jährlicher Tourkostenanteil je Markt (Tourkosten / Märkte der Tour)."""
    share = {i: 0.0 for i in net.stores}
    for w, routes in net.routes.items():
        for r in routes:
            c = WEEKS_PER_YEAR * route_cost(data, w, r) / len(r)
            for i in r:
                share[i] += c
    return share


def build_rule_baseline(
    data: Data, *, radius_km: float = 100.0, max_rounds: int = 10
) -> tuple[Network, dict[str, float], RuleBaselineLog]:
    """Baut die regelbasierte Baseline und gibt Netz, Gewinn und Protokoll zurück."""
    log = RuleBaselineLog()
    stores = list(data.stores)                                   # Regel 1
    log.n_positive_margin = len(stores)
    depot = choose_depot(data, stores)                           # Regel 2
    log.depot = depot
    satellites = choose_satellites(data, depot, stores, radius_km)  # Regel 3
    log.satellites_opened = list(satellites)
    net = _build_network(data, depot, satellites, set(stores))   # Regel 4
    log.n_unreachable = len(stores) - len(net.stores)

    for _ in range(max_rounds):                                  # Regel 5
        result = evaluate(data, net)
        share = delivery_cost_share(data, net)
        uncovered = {i for i in net.stores if data.margin(i) < share[i]}
        keep = net.stores - uncovered
        sats = [
            s for s in sorted(net.satellites)
            if sum(data.margin(i) for i in keep if net.assignment[i] == s)
            >= data.satellite_cost(s) + truck_cost(data, depot, s)
        ]
        log.rounds.append({
            "profit": result["profit"],
            "n_stores": result["n_stores"],
            "n_satellites": result["n_satellites"],
            "dropped_stores": len(uncovered),
            "closed_satellites": sorted(set(net.satellites) - set(sats)),
        })
        if not uncovered and len(sats) == len(net.satellites):
            break
        net = _build_network(data, depot, sats, keep)

    result = evaluate(data, net)
    return net, result, log
