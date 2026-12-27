"""Gesamtlauf in Etappen mit Checkpoints – gedacht für Kaggle, läuft aber überall.

* Jede Etappe schreibt nach Erfolg eine Marke ``.stages/<name>.done``; ein neuer Lauf
  überspringt erledigte Etappen.
* Alle ``--every`` Sekunden (Standard 600 = 10 min) wird ein Checkpoint geschrieben:
  ``<out>/checkpoint.zip`` mit ``results/``, ``slides/`` und ``.stages/``.
* ``--resume-from`` nimmt einen früheren Checkpoint (Zip oder Ordner, auch irgendwo
  unter ``/kaggle/input``) und setzt dort fort.

Aufruf im Repo-Wurzelverzeichnis:
    python kaggle/run_pipeline.py --out /kaggle/working [--resume-from auto] [--quick]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

STAGE_DIR = Path(".stages")
KEEP = ["results", "slides", ".stages"]


def stages(threads: int, quick: bool) -> list[tuple[str, list[str]]]:
    s = [
        ("tests", ["-m", "pytest", "-q"]),
        ("aufgabe1_regel_baseline", ["run_rule_baseline.py"]),
        ("aufgabe1_folien", ["make_baseline_slides.py"]),
        ("analytische_baseline", ["run_baseline.py"]),
        ("aufgabe2_depotsuche", ["run_depot_search.py", "--threads", str(threads)]),
    ]
    if not quick:
        for sc in ("pessimistisch", "optimistisch"):
            s.append((f"robustheit_{sc}", [
                "run_robustness.py", "--base", "results/milp_best.json", "--free-depot",
                "--time-limit", "1200", "--only", sc]))
    s += [("bericht", ["make_report.py"]), ("loesungsvorschlag", ["make_proposal.py"])]
    return s


def write_checkpoint(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "checkpoint.zip.tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for d in KEEP:
            for f in Path(d).rglob("*"):
                if f.is_file():
                    z.write(f)
    final = out / "checkpoint.zip"
    tmp.replace(final)
    return final


def find_checkpoint(spec: str) -> Path | None:
    if spec == "auto":
        # .bin = umbenanntes Zip: Kaggle entpackt .zip-Dateien in Datasets automatisch
        hits = [p for pat in ("checkpoint.bin", "checkpoint.zip") for p in Path("/kaggle/input").rglob(pat)]
        return hits[0] if hits else None
    p = Path(spec)
    return p if p.exists() else None


def restore(src: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        if src.is_file():
            with zipfile.ZipFile(src) as z:
                z.extractall(tmp)
            root = Path(tmp)
        else:
            root = src
        for d in KEEP:
            if (root / d).exists():
                shutil.copytree(root / d, d, dirs_exist_ok=True)
    done = sorted(p.stem for p in STAGE_DIR.glob("*.done"))
    print(f"Checkpoint geladen ({src}); erledigt: {', '.join(done) or '–'}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="kaggle_out", help="Ausgabeordner (Kaggle: /kaggle/working)")
    ap.add_argument("--resume-from", default="auto", help="Checkpoint-Zip/Ordner, 'auto' oder 'none'")
    ap.add_argument("--every", type=float, default=600.0, help="Checkpoint-Intervall in Sekunden")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--quick", action="store_true", help="ohne Robustheitsanalyse")
    args = ap.parse_args()
    out = Path(args.out)

    if args.resume_from != "none":
        cp = find_checkpoint(args.resume_from)
        if cp:
            restore(cp)
        else:
            print("Kein Checkpoint gefunden – Start von vorn.", flush=True)
    STAGE_DIR.mkdir(exist_ok=True)

    stop = threading.Event()

    def saver() -> None:
        while not stop.wait(args.every):
            write_checkpoint(out)
            print(f"[{time.strftime('%H:%M:%S')}] Zwischenstand gespeichert", flush=True)

    threading.Thread(target=saver, daemon=True).start()
    t0 = time.time()
    try:
        for name, cmd in stages(args.threads, args.quick):
            marker = STAGE_DIR / f"{name}.done"
            if marker.exists():
                print(f"== {name}: schon erledigt, übersprungen", flush=True)
                continue
            print(f"== {name}: $ python {' '.join(cmd)}", flush=True)
            t = time.time()
            subprocess.run([sys.executable, *cmd], check=True)
            marker.write_text(f"{time.time() - t:.0f} s\n")
            write_checkpoint(out)
            print(f"== {name}: fertig in {time.time() - t:.0f} s (Checkpoint gespeichert)\n", flush=True)
    finally:
        stop.set()
        write_checkpoint(out)

    (out / "FERTIG").write_text(f"Gesamtlaufzeit {time.time() - t0:.0f} s\n")
    shutil.make_archive(str(out / "ergebnisse"), "zip", root_dir=".", base_dir="results")
    print(f"Alles fertig in {time.time() - t0:.0f} s – Ergebnisse in {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
