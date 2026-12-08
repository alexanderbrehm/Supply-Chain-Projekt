"""Aufgabe 1: regelbasierte Baseline berechnen, speichern und zeichnen.

Usage:  .venv/bin/python run_rule_baseline.py [--radius 100]
"""
from __future__ import annotations

import argparse
from dataclasses import asdict

from scm.analysis import plot_network
from scm.data import load_data
from scm.io import network_to_dict, save_json
from scm.rule_baseline import build_rule_baseline


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--radius", type=float, default=100.0, help="Satellitenregel: max. km zum nächsten Lager")
    ap.add_argument("--out", default="results/baseline_regeln.json")
    ap.add_argument("--figure", default="slides/baseline_regeln_netz.png")
    args = ap.parse_args()

    data = load_data("Projektdateien")
    net, result, log = build_rule_baseline(data, radius_km=args.radius)

    print(f"Märkte mit positiver Marge: {log.n_positive_margin}")
    print(f"Depot (Schwerpunkt): {log.depot}")
    print(f"Satelliten nach Regel 3: {log.satellites_opened}")
    for n, r in enumerate(log.rounds, 1):
        print(f"Runde {n}: Gewinn {r['profit']:,.0f} EUR, {r['n_stores']} Märkte, "
              f"{r['n_satellites']} Satelliten, gestrichen {r['dropped_stores']} Märkte, "
              f"geschlossen {r['closed_satellites']}")
    print(f"\nBaseline: Depot {net.depot}, Satelliten {sorted(net.satellites)}, "
          f"{len(net.stores)} Märkte, {result['n_trips_per_week']} Fahrten/Woche")
    for key in ("gross_profit", "store_costs", "depot_cost", "satellite_costs",
                "truck_costs", "transporter_costs", "profit"):
        print(f"  {key:18s} {result[key]:>14,.2f} EUR")

    save_json(args.out, {
        "network": network_to_dict(net),
        "breakdown": result,
        "radius_km": args.radius,
        "log": asdict(log),
    })
    plot_network(data, net, args.figure, title="Baseline nach Faustregeln")
    print(f"saved {args.out} and {args.figure}")


if __name__ == "__main__":
    main()
