"""Python-Anbindung des exakten Label-Pricings (``pricing_labels.cpp``)."""
from __future__ import annotations

import ctypes as ct
import hashlib
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .data import WEEKS_PER_YEAR, Data

_SRC = Path(__file__).with_name("pricing_labels.cpp")
MAX_STOPS = 20


def _load():
    tag = hashlib.sha256(_SRC.read_bytes()).hexdigest()[:12]
    lib = Path(tempfile.gettempdir()) / f"scm_pricing_{os.getuid()}_{tag}.so"
    if not lib.exists():
        tmp = lib.with_suffix(f".{os.getpid()}.tmp")
        subprocess.run(["g++", "-O3", "-std=c++17", "-shared", "-fPIC", "-o", str(tmp), str(_SRC)], check=True)
        tmp.replace(lib)
    f = ct.CDLL(str(lib)).price
    d, l, i = ct.c_double, ct.c_long, ct.c_int
    p = ct.c_void_p
    f.argtypes = [i, p, p, d, d, d, d, d, d, i, l, i, p, p, p, p, p, p, p]
    f.restype = i
    return f


@dataclass
class Priced:
    best: float               # Wert der besten gefundenen Tour (mode 2: exakt bester, falls > thr)
    masks: np.ndarray         # Marktmengen als Bitmaske über Warehouse.stores
    values: np.ndarray
    km: np.ndarray
    seqs: np.ndarray
    labels: int
    limit: float | None = None   # gesetzt, wenn max_labels erreicht: Obergrenze für jede Tour


class PricingLimit(RuntimeError):
    pass


class Warehouse:
    """Ein Lager mit seinen erreichbaren Märkten (höchstens 64)."""

    _f = None

    def __init__(self, data: Data, w: int, tri: float):
        p = data.params
        speed = p["transporter_durchschnittsgeschwindigkeit_kmh"]
        self.svc = p["transporter_servicezeit_pro_markt"] / 60.0 * speed
        self.horizon = p["transporter_schichtdauer"] * speed
        self.id = int(w)
        self.tri = tri
        self.stores = [i for i in data.stores if 2 * data.d(w, i) + self.svc <= self.horizon + 1e-6]
        self.n = len(self.stores)
        if self.n > 64:
            raise ValueError(f"Lager {w}: {self.n} erreichbare Märkte (> 64)")
        idx = [data.region_pos[w]] + [data.region_pos[i] for i in self.stores]
        self.D = np.ascontiguousarray(data.dist_km[np.ix_(idx, idx)], dtype=np.float64)
        visits = p["transporter_lieferungen_pro_woche_pro_markt"]
        # Kosten einer 3x pro Woche gefahrenen Tour pro Jahr
        self.fixed = WEEKS_PER_YEAR * visits * p["transporter_fixkosten_pro_route"]
        self.kmc = WEEKS_PER_YEAR * visits * p["transporter_kosten_pro_km"]

    def price(self, prize: np.ndarray, thr: float = 1e-6, *, max_out: int = 30,
              mode: int = 1, max_labels: int = 20_000_000, extra: float = 0.0) -> Priced:
        """``extra``: zusätzliche Fixkosten je Tour (z. B. Preis der Fahrtenzahl)."""
        if Warehouse._f is None:
            Warehouse._f = staticmethod(_load())
        prize = np.ascontiguousarray(prize, dtype=np.float64)
        best, nl, rx = ct.c_double(), ct.c_long(), ct.c_double()
        m = np.zeros(max_out, np.uint64); v = np.zeros(max_out); km = np.zeros(max_out)
        s = np.full((max_out, MAX_STOPS), -1, np.int8)
        k = Warehouse._f(self.n, self.D.ctypes.data, prize.ctypes.data, self.fixed + extra, self.kmc, self.svc,
                         self.horizon, self.tri, thr, mode, max_labels, max_out,
                         ct.addressof(best), m.ctypes.data, v.ctypes.data, km.ctypes.data, s.ctypes.data,
                         ct.addressof(nl), ct.addressof(rx))
        if k == -1 and mode == 1 and rx.value < 1e299:
            return Priced(-np.inf, m[:0], v[:0], km[:0], s[:0], nl.value, rx.value)
        if k < 0:
            raise PricingLimit(f"Lager {self.id}: Limit erreicht ({k}, {nl.value} Labels)")
        return Priced(best.value, m[:k], v[:k], km[:k], s[:k], nl.value)


def triangle_violation(data: Data) -> float:
    A = data.dist_km
    return max(0.0, max(float((A - (A[:, [k]] + A[[k], :])).max()) for k in range(len(A))))
