"""Aufgabe 1: vier einfache Folien zur regelbasierten Baseline.

Liest results/baseline_regeln.json (aus run_rule_baseline.py) und erzeugt
slides/Baseline_Teil1.pptx sowie die Abbildung slides/baseline_regeln_gewinn.png.

Usage:  .venv/bin/python make_baseline_slides.py
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from make_proposal import ACCENT, DARK, GRAY, GREEN, LIGHT, MID, WHITE, box, bullets, notes, text

SRC = Path("results/baseline_regeln.json")
MAP = Path("slides/baseline_regeln_netz.png")
CHART = Path("slides/baseline_regeln_gewinn.png")
OUT = Path("slides/Baseline_Teil1.pptx")
TOTAL = 4


def mio(x: float) -> str:
    return f"{x / 1e6:.2f}".replace(".", ",") + " Mio. €"


def tsd(x: float) -> str:
    return f"{x / 1e3:,.0f} Tsd. €".replace(",", ".")


def waterfall(b: dict, path: Path) -> None:
    """Einfacher Wasserfall: Rohertrag minus Kostenblöcke = Gewinn."""
    steps = [
        ("Rohertrag", b["gross_profit"]),
        ("Märkte", -b["store_costs"]),
        ("Depot", -b["depot_cost"]),
        ("Satelliten", -b["satellite_costs"]),
        ("Lkw", -b["truck_costs"]),
        ("Transporter", -b["transporter_costs"]),
    ]
    fig, ax = plt.subplots(figsize=(8.0, 4.6))
    level = 0.0
    for n, (label, value) in enumerate(steps):
        bottom = level if value >= 0 else level + value
        color = "#1F3A5F" if value >= 0 else "#C62828"
        ax.bar(n, abs(value) / 1e6, bottom=bottom / 1e6, color=color, width=0.6)
        ax.text(n, (bottom + abs(value)) / 1e6 + 0.08, f"{value / 1e6:+.2f}".replace(".", ","),
                ha="center", fontsize=10)
        level += value
    ax.bar(len(steps), level / 1e6, color="#2E7D32", width=0.6)
    ax.text(len(steps), level / 1e6 + 0.08, f"{level / 1e6:.2f}".replace(".", ","),
            ha="center", fontsize=11, fontweight="bold")
    ax.set_xticks(range(len(steps) + 1), [s[0] for s in steps] + ["Gewinn"], fontsize=10)
    ax.set_ylabel("Mio. € pro Jahr")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.25)
    ax.set_ylim(0, b["gross_profit"] / 1e6 * 1.12)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def slide(prs, number: int, title: str):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, Inches(1.0))
    bar.fill.solid()
    bar.fill.fore_color.rgb = DARK
    bar.line.fill.background()
    text(s, 0.6, 0.15, 11.2, 0.7, title, size=28, color=WHITE, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 11.8, 0.15, 1.0, 0.7, f"{number}/{TOTAL}", size=20, color=ACCENT, bold=True,
         align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 0.6, 7.0, 10.0, 0.35, "Aufgabe 1 · Baseline nach Faustregeln · Mini-Supermarkt-Netz",
         size=10, color=GRAY)
    return s


def main() -> None:
    raw = json.loads(SRC.read_text())
    b = raw["breakdown"]
    net = raw["network"]
    log = raw["log"]
    radius = raw["radius_km"]
    rounds = log["rounds"]
    sats = net["satellites"]
    waterfall(b, CHART)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 1 Regeln ---------------------------------------------------------------
    s = slide(prs, 1, "Unsere Baseline: ein Netz nach 5 einfachen Regeln")
    rules = [
        ("Märkte", "Nur Regionen, in denen der Rohertrag die Marktkosten übersteigt.",
         "Ein Markt ohne positive Marge kann nie Gewinn bringen."),
        ("Depot", "In den Schwerpunkt: kleinste nach Marge gewichtete Entfernung zu allen Märkten.",
         "Kurze Wege zu den wichtigsten Märkten."),
        ("Satelliten", f"Wo Märkte mehr als {radius:.0f} km vom nächsten Lager liegen – "
                       "nur wenn deren Marge die Lager- und Lkw-Kosten deckt.",
         f"Bei {radius:.0f} km frisst allein Hin- und Rückfahrt die Hälfte der 8-h-Schicht."),
        ("Touren", "Jeder Markt zum nächsten Lager; Tour = immer zum nächsten Markt, "
                   "bis die 8 h voll sind; 3× pro Woche.",
         "Einfach, schnell und immer zulässig."),
        ("Kostendeckung", "Jeder Markt muss seinen Anteil der Tourkosten tragen – sonst wird er "
                          "gestrichen; danach Touren neu bilden.",
         "Verhindert Märkte, die mehr Fahrtkosten verursachen, als sie einbringen."),
    ]
    for n, (head, rule, why) in enumerate(rules):
        y = 1.3 + n * 1.12
        box(s, 0.6, y, 0.75, 0.75, str(n + 1), fill=DARK, color=WHITE, size=22, bold=True,
            shape=MSO_SHAPE.OVAL)
        text(s, 1.6, y - 0.05, 2.3, 0.8, head, size=20, bold=True, color=DARK, anchor=MSO_ANCHOR.MIDDLE)
        text(s, 3.9, y - 0.08, 5.4, 0.95, rule, size=15, anchor=MSO_ANCHOR.MIDDLE)
        box(s, 9.5, y - 0.02, 3.3, 0.85, ["Warum? " + why], fill=LIGHT, color=DARK, size=12)
    notes(s, "Wir haben bewusst einfache Regeln gewählt, die man ohne Optimierungssoftware "
             "nachvollziehen kann. Jede Regel hat eine kurze betriebswirtschaftliche Begründung.")

    # 2 Netz -------------------------------------------------------------------
    s = slide(prs, 2, "Das Baseline-Netz")
    s.shapes.add_picture(str(MAP), Inches(0.5), Inches(1.15), height=Inches(5.8))
    facts = [
        ("Depot:", f"Region {net['depot']} (PLZ-Bereich 34, Nordhessen)"),
        ("Satelliten:", f"{len(sats)} – Regionen {', '.join(map(str, sats))}"),
        ("Märkte:", f"{b['n_stores']} von {log['n_positive_margin']} Regionen mit positiver Marge"),
        ("Touren:", f"{b['n_trips_per_week']} Fahrten pro Woche"),
        ("Strecke:", f"{b['route_km_per_week']:,.0f} km Transporter pro Woche".replace(",", ".")),
    ]
    bullets(s, 6.0, 1.5, 6.8, 3.6, facts, size=20)
    box(s, 6.0, 4.75, 6.8, 1.6,
        ["Auffällig",
         "Das Depot im Schwerpunkt beliefert selbst keinen Markt – "
         "alle Märkte liegen in Ballungsräumen am Rand und laufen über Satelliten."],
        fill=LIGHT, color=DARK, size=17, bold=True, line=ACCENT)
    notes(s, "Die Märkte konzentrieren sich auf wenige Ballungsräume. Das Depot liegt durch "
             "Regel 2 in der Mitte und hat selbst keine Märkte in Reichweite.")

    # 3 Gewinn -----------------------------------------------------------------
    s = slide(prs, 3, f"Jahresgewinn der Baseline: {mio(b['profit'])}")
    s.shapes.add_picture(str(CHART), Inches(0.4), Inches(1.3), width=Inches(7.9))
    rows = [
        ("Rohertrag", b["gross_profit"]),
        ("− Marktkosten", b["store_costs"]),
        ("− Depot", b["depot_cost"]),
        ("− Satelliten", b["satellite_costs"]),
        ("− Lkw (Depot ↔ Satellit)", b["truck_costs"]),
        ("− Transporter (Touren)", b["transporter_costs"]),
        ("= Jahresgewinn", b["profit"]),
    ]
    tbl = s.shapes.add_table(len(rows), 2, Inches(8.6), Inches(1.5), Inches(4.3), Inches(3.6)).table
    tbl.columns[0].width = Inches(2.7)
    tbl.columns[1].width = Inches(1.6)
    for r, (label, value) in enumerate(rows):
        last = r == len(rows) - 1
        for c, val in enumerate((label, tsd(value))):
            cell = tbl.cell(r, c)
            cell.text = val
            p = cell.text_frame.paragraphs[0]
            p.font.size = Pt(15)
            p.font.bold = last
            p.alignment = PP_ALIGN.RIGHT if c == 1 else PP_ALIGN.LEFT
            p.font.color.rgb = WHITE if last else DARK
            cell.fill.solid()
            cell.fill.fore_color.rgb = GREEN if last else (LIGHT if r % 2 == 0 else WHITE)
    text(s, 8.6, 5.35, 4.3, 1.4,
         "Größter Kostenblock: die Märkte selbst. Logistik (Lager, Lkw, Transporter) "
         f"kostet zusammen {mio(b['depot_cost'] + b['satellite_costs'] + b['truck_costs'] + b['transporter_costs'])}.",
         size=14, color=GRAY)
    notes(s, "Gewinn = Rohertrag minus alle Kosten. Berechnet mit unserer Gewinnfunktion, "
             "die wir am Beispiel aus dem Starter-Skript geprüft haben.")

    # 4 Erkenntnisse ------------------------------------------------------------
    s = slide(prs, 4, "Was wir gelernt haben – und was in Teil 2 kommt")
    text(s, 0.6, 1.3, 6.0, 0.5, "Regel 5 wirkt stark", size=21, bold=True, color=DARK)
    for n, r in enumerate(rounds):
        y = 1.95 + n * 0.85
        w = 1.0 + 4.6 * r["profit"] / rounds[-1]["profit"]
        box(s, 0.6, y, w, 0.6, [f"{mio(r['profit'])}  ·  {r['n_stores']} Märkte"],
            fill=GREEN if n == len(rounds) - 1 else MID, color=WHITE if n == len(rounds) - 1 else DARK,
            size=14, bold=True, shape=MSO_SHAPE.RECTANGLE)
        text(s, 0.6 + w + 0.1, y + 0.08, 1.4, 0.5, f"Runde {n + 1}", size=12, color=GRAY)
    text(s, 0.6, 1.95 + len(rounds) * 0.85, 6.2, 0.9,
         "Ohne Kostendeckungsregel würden viele Märkte eröffnet, deren Belieferung mehr kostet "
         "als sie einbringen.", size=14, color=GRAY)
    text(s, 7.2, 1.3, 5.6, 0.5, "Schwachstellen = Ansatzpunkte für Teil 2", size=21, bold=True, color=DARK)
    bullets(s, 7.2, 1.95, 5.6, 4.8, [
        ("Depotstandort:", "Der Schwerpunkt ist nicht automatisch der beste Ort – das Depot beliefert keinen Markt."),
        ("Satellitenwahl:", "Nach Faustregel, nicht nach Gesamtgewinn."),
        ("Touren:", "„Nächster Nachbar“ ist einfach, aber nicht kurz."),
        ("Teil 2:", "Standorte, Märkte und Touren systematisch verbessern und die Gewinnbrücke zeigen."),
    ], size=16)
    notes(s, "Die Baseline ist bewusst einfach. Die Schwachstellen zeigen, wo die Optimierung "
             "in Teil 2 ansetzt.")

    assert len(prs.slides) == TOTAL
    prs.save(OUT)
    print(f"saved {OUT} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
