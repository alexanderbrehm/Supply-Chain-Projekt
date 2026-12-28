"""Beweislauf: globales Optimum über alle Depots, Lager und alle zulässigen Routen.

Speichert den Zustand regelmäßig (--state) und setzt beim nächsten Aufruf dort fort.
Exit-Code 0 = Beweis fertig, 3 = Zeitbudget erreicht (einfach erneut starten).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from scm.data import load_data
from scm.global_opt import GlobalSearch
from scm.io import load_network, save_json
from scm.network import evaluate
from scm.routes_pool import generate_pool


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="results/milp_best.json", help="Startlösung")
    ap.add_argument("--state", default="results/global_state.pkl")
    ap.add_argument("--out", default="results/global_best.json")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-hours", type=float, default=11.0)
    ap.add_argument("--save-every", type=float, default=600.0)
    ap.add_argument("--tolerance", type=float, default=1.0, help="EUR/Jahr")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    t0 = time.time()

    def log(s: str) -> None:
        print(f"[{time.time()-t0:7.0f}s] {s}", flush=True)

    data = load_data()
    gs = GlobalSearch(data, load_network(a.start), Path(a.state), a.workers, a.save_every, log)
    start_profit = evaluate(data, load_network(a.start))["profit"]
    gs.verbose = a.verbose
    if not any(gs.cols.values()):
        pool = generate_pool(data)
        gs.seed(pool)
        log(f"Startpool: {len(pool)} Routen, Startlösung {gs.lb:,.2f} EUR")
    done = gs.run(t0 + a.max_hours * 3600, a.tolerance)
    b = evaluate(data, gs.best)
    ub = gs.global_ub()
    net = gs.best
    stalled = not done and time.time() < t0 + a.max_hours * 3600    # Lagerproblem im Zeitlimit nicht gelöst
    save_json(a.out, {
        "depot": net.depot, "satellites": sorted(net.satellites), "stores": sorted(net.stores),
        "assignment": {str(k): v for k, v in sorted(net.assignment.items())},
        "routes": {str(w): r for w, r in sorted(net.routes.items())},
        "breakdown": b, "proof_complete": done, "stalled": stalled,
        "global_upper_bound": ub if np.isfinite(ub) else None, "tolerance_eur": a.tolerance,
        "start_profit": start_profit, "rounds": gs.rounds, "runtime_s": gs.elapsed,
        "columns": sum(map(len, gs.cols.values())),
        "open_depots": [] if done else gs.open_depots(a.tolerance),
        "depot_bounds": {str(w): float(gs.ub[k]) if np.isfinite(gs.ub[k]) else None
                         for k, w in enumerate(gs.P.ids)},
    })
    log(f"{'BEWEIS FERTIG' if done else 'VERFAHREN AUSGEREIZT' if stalled else 'ZEITBUDGET ERREICHT'}: Gewinn {b['profit']:,.2f} EUR, "
        f"Obergrenze {ub:,.2f} EUR, Depot {net.depot}, Satelliten {sorted(net.satellites)}, "
        f"{len(net.stores)} Märkte, Lücke {(ub/gs.lb-1)*100:.2f} %, {gs.elapsed/60:.1f} min")
    return 0 if done else 3


if __name__ == "__main__":
    sys.exit(main())
