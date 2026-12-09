"""Bring die Baseline-Folien (3, 4, 5, 10) ins Design der MILP-Folien.

Usage: python restyle.py <in.pptx> <baseline_regeln.json> <out.pptx> <figdir>
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

SRC, DATA, OUT, FIG = sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4])

BG = RGBColor(0xF4, 0xEC, 0xE0)
CARD = RGBColor(0xFF, 0xFD, 0xF9)
ORANGE = RGBColor(0xE0, 0x7B, 0x24)
KICK = RGBColor(0xB0, 0x56, 0x12)
INK = RGBColor(0x2B, 0x21, 0x18)
MUTED = RGBColor(0x6B, 0x5C, 0x4C)
LINE = RGBColor(0xE2, 0xD5, 0xC3)
HEAD = "Space Grotesk"
BODY = "Inter"
FOOTER = "Mini-Supermarkt-Netz · Lösungsansatz"


# ------------------------------------------------------------------ helpers
def tb(slide, x, y, w, h, runs, size=14, color=MUTED, font=BODY, bold=False,
       align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.15):
    """Textbox ohne Innenabstand; runs: str | list[str | list[(text, overrides)]]"""
    s = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    paras = runs if isinstance(runs, list) else [runs]
    for n, para in enumerate(paras):
        p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        parts = para if isinstance(para, list) else [(para, {})]
        for text, o in parts:
            r = p.add_run()
            r.text = text
            r.font.name = o.get("font", font)
            r.font.size = Pt(o.get("size", size))
            r.font.bold = o.get("bold", bold)
            r.font.color.rgb = o.get("color", color)
    return s


def rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE, adj=None):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    s.line.fill.background()
    s.shadow.inherit = False
    if adj is not None:
        s.adjustments[0] = adj
    return s


def card(slide, x, y, w, h, fill=CARD):
    """Karte wie in den MILP-Folien: abgerundet, orange Oberkante."""
    rect(slide, x, y, w, h, fill, MSO_SHAPE.ROUNDED_RECTANGLE, adj=0.046)
    rect(slide, x + 0.06, y, w - 0.12, 0.055, ORANGE)


def hline(slide, x, y, w):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x + w), Inches(y))
    c.line.color.rgb = LINE
    c.line.width = Pt(1)


def header(slide, kicker, title, subtitle=None):
    tb(slide, 0.89, 0.89, 11.9, 0.26, kicker.upper(), size=12, color=KICK, font=HEAD, bold=True)
    tb(slide, 0.89, 1.23, 11.9, 0.6, title, size=32, color=INK, font=HEAD, bold=True)
    if subtitle:
        tb(slide, 0.89, 1.89, 10.5, 0.4, subtitle, size=16)


def footer(slide, number):
    tb(slide, 0.89, 6.82, 4.5, 0.26, FOOTER, size=12)
    tb(slide, 11.95, 6.82, 0.5, 0.26, str(number), size=12, align=PP_ALIGN.RIGHT)


def clear(slide, bg):
    tree = slide.shapes._spTree
    for sp in list(slide.shapes):
        tree.remove(sp._element)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = bg


def mio(x, digits=2):
    return f"{x / 1e6:.{digits}f}".replace(".", ",") + " Mio. €"


# ------------------------------------------------------------------ figures
for f in font_manager.findSystemFonts():
    if "Inter" in f:
        font_manager.fontManager.addfont(f)
plt.rcParams.update({"font.family": "Inter", "text.color": "#2B2118", "axes.labelcolor": "#6B5C4C",
                     "xtick.color": "#6B5C4C", "ytick.color": "#6B5C4C", "axes.edgecolor": "#CDBEA9"})

raw = json.loads(Path(DATA).read_text())
b, net, log = raw["breakdown"], raw["network"], raw["log"]
regions_csv = Path(DATA).resolve().parents[1] / "Projektdateien" / "Regions.csv"
import pandas as pd  # noqa: E402

reg = pd.read_csv(regions_csv, index_col="RegionId")


def xy(i):
    return reg.loc[int(i), "Long"], reg.loc[int(i), "Lat"]


def plot_map(path):
    fig, ax = plt.subplots(figsize=(5.6, 6.4))
    fig.patch.set_alpha(0)
    ax.set_facecolor("#FFFDF9")
    ax.scatter(reg["Long"], reg["Lat"], s=4, c="#D9CDBB", linewidths=0, zorder=1)
    for w, routes in net["routes"].items():
        wx, wy = xy(w)
        for r in routes:
            pts = [(wx, wy)] + [xy(i) for i in r] + [(wx, wy)]
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#8C7B68", lw=0.6, alpha=0.6, zorder=2)
    sx = [xy(i) for i in net["stores"]]
    ax.scatter([p[0] for p in sx], [p[1] for p in sx], s=22, c="#2E7D5B", edgecolors="white",
               linewidths=0.4, zorder=3, label=f"Märkte ({len(net['stores'])})")
    st = [xy(i) for i in net["satellites"]]
    ax.scatter([p[0] for p in st], [p[1] for p in st], s=80, c="#E07B24", marker="s",
               edgecolors="#2B2118", linewidths=0.6, zorder=4, label=f"Satelliten ({len(st)})")
    for i in net["satellites"]:
        ax.annotate(str(i), xy(i), xytext=(5, 4), textcoords="offset points", fontsize=8, color="#6B5C4C")
    dx, dy = xy(net["depot"])
    ax.scatter([dx], [dy], s=220, c="#2B2118", marker="*", zorder=5, label="Depot")
    ax.annotate(f"Depot {net['depot']}", (dx, dy), xytext=(7, 6), textcoords="offset points",
                fontsize=9, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.legend(loc="lower left", fontsize=8, frameon=False)
    ax.set_aspect(1.55)
    fig.tight_layout()
    fig.savefig(path, dpi=220, transparent=True)
    plt.close(fig)


def plot_waterfall(path):
    steps = [("Rohertrag", b["gross_profit"]), ("Märkte", -b["store_costs"]), ("Depot", -b["depot_cost"]),
             ("Satelliten", -b["satellite_costs"]), ("Lkw", -b["truck_costs"]),
             ("Transporter", -b["transporter_costs"])]
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    fig.patch.set_alpha(0)
    ax.set_facecolor("none")
    level = 0.0
    for n, (lab, v) in enumerate(steps):
        bottom = level if v >= 0 else level + v
        ax.bar(n, abs(v) / 1e6, bottom=bottom / 1e6, color="#2B2118" if v >= 0 else "#E07B24", width=0.62)
        ax.text(n, (bottom + abs(v)) / 1e6 + 0.1, f"{v / 1e6:+.2f}".replace(".", ","), ha="center", fontsize=10)
        level += v
    ax.bar(len(steps), level / 1e6, color="#2E7D5B", width=0.62)
    ax.text(len(steps), level / 1e6 + 0.1, f"{level / 1e6:.2f}".replace(".", ","), ha="center",
            fontsize=11, fontweight="bold")
    ax.set_xticks(range(len(steps) + 1), [s[0] for s in steps] + ["Gewinn"], fontsize=10)
    ax.set_ylabel("Mio. € pro Jahr")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#E2D5C3", lw=0.8)
    ax.set_axisbelow(True)
    ax.set_ylim(0, b["gross_profit"] / 1e6 * 1.12)
    fig.tight_layout()
    fig.savefig(path, dpi=220, transparent=True)
    plt.close(fig)


FIG.mkdir(parents=True, exist_ok=True)
plot_map(FIG / "baseline_karte.png")
plot_waterfall(FIG / "baseline_wasserfall.png")

# ------------------------------------------------------------------ slides
prs = Presentation(SRC)
slides = list(prs.slides)
radius = raw["radius_km"]

# Folie 3: Regeln -------------------------------------------------------------
s = slides[2]
clear(s, BG)
header(s, "Aufgabe 1 · Baseline", "Baseline: 5 einfache Regeln",
       "Bewusst einfach gehalten – jede Regel hat eine kurze Begründung.")
rules = [
    ("Märkte", "Nur Regionen, in denen der Rohertrag die Marktkosten übersteigt.",
     "Ein Markt ohne positive Marge kann nie Gewinn bringen."),
    ("Depot", "In den Schwerpunkt: kleinste nach Marge gewichtete Entfernung zu allen Märkten.",
     "Kurze Wege zu den wichtigsten Märkten."),
    ("Satelliten", f"Für Märkte über {radius:.0f} km vom nächsten Lager – nur wenn ihre Marge die Lagerkosten deckt.",
     f"{radius:.0f} km hin und zurück kosten die halbe 8-h-Schicht."),
    ("Touren", "Jeder Markt zum nächsten Lager; immer zum nächsten Markt, bis die 8 h voll sind; 3× pro Woche.",
     "Einfach, schnell und immer zulässig."),
    ("Kostencheck", "Jeder Markt muss seinen Anteil der Tourkosten tragen – sonst wird er gestrichen.",
     "Kein Markt kostet mehr Fahrt, als er einbringt."),
]
for n, (head, rule, why) in enumerate(rules):
    x = 0.89 + n * 2.345
    card(s, x, 2.5, 2.18, 4.1)
    tb(s, x + 0.22, 2.8, 1.79, 0.38, str(n + 1), size=22, color=ORANGE, font=HEAD, bold=True)
    tb(s, x + 0.22, 3.24, 1.79, 0.35, head, size=16, color=INK, font=HEAD, bold=True)
    tb(s, x + 0.22, 3.65, 1.79, 1.6, rule, size=13)
    hline(s, x + 0.22, 5.3, 1.74)
    tb(s, x + 0.22, 5.42, 1.79, 1.0, [[("Warum? ", {"bold": True, "color": KICK}), (why, {})]], size=12)
footer(s, 3)

# Folie 4: Netz -----------------------------------------------------------------
s = slides[3]
clear(s, CARD)
header(s, "Aufgabe 1 · Baseline", "Das Baseline-Netz")
s.shapes.add_picture(str(FIG / "baseline_karte.png"), Inches(0.75), Inches(1.95), height=Inches(4.75))
facts = [
    ("Depot", f"Region {net['depot']}", "PLZ-Bereich 34, Nordhessen"),
    ("Satelliten", str(len(net["satellites"])), "Regionen " + ", ".join(map(str, net["satellites"]))),
    ("Märkte", str(b["n_stores"]), f"von {log['n_positive_margin']} Regionen mit positiver Marge"),
    ("Touren", str(b["n_trips_per_week"]), "Fahrten pro Woche"),
    ("Strecke", f"{b['route_km_per_week']:,.0f} km".replace(",", "."), "Transporter pro Woche"),
]
for n, (lab, val, sub) in enumerate(facts):
    y = 2.0 + n * 0.62
    tb(s, 6.4, y, 1.6, 0.4, lab, size=14, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 8.0, y, 1.6, 0.4, val, size=19, color=INK, font=HEAD, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 9.7, y, 2.9, 0.4, sub, size=12, anchor=MSO_ANCHOR.MIDDLE)
    hline(s, 6.4, y + 0.52, 6.05)
rect(s, 6.4, 5.2, 6.05, 1.3, BG, MSO_SHAPE.ROUNDED_RECTANGLE, adj=0.06)
rect(s, 6.4, 5.2, 0.07, 1.3, ORANGE)
tb(s, 6.7, 5.35, 5.6, 1.05,
   [[("Auffällig: ", {"bold": True, "color": INK}),
     ("Das Depot im Schwerpunkt beliefert selbst keinen Markt – alle Märkte liegen in Ballungsräumen "
      "am Rand und laufen über Satelliten.", {})]], size=14, anchor=MSO_ANCHOR.MIDDLE)
footer(s, 4)

# Folie 5: Gewinn -------------------------------------------------------------------
s = slides[4]
clear(s, BG)
header(s, "Aufgabe 1 · Baseline", f"Jahresgewinn der Baseline: {mio(b['profit'])}",
       "Rohertrag minus alle Kostenblöcke – berechnet mit unserer geprüften Gewinnfunktion.")
s.shapes.add_picture(str(FIG / "baseline_wasserfall.png"), Inches(0.75), Inches(2.45), width=Inches(6.6))
card(s, 7.75, 2.5, 4.7, 4.1)
rows = [("Rohertrag", b["gross_profit"]), ("− Marktkosten", b["store_costs"]), ("− Depot", b["depot_cost"]),
        ("− Satelliten", b["satellite_costs"]), ("− Lkw (Depot ↔ Satellit)", b["truck_costs"]),
        ("− Transporter (Touren)", b["transporter_costs"])]
for n, (lab, val) in enumerate(rows):
    y = 2.72 + n * 0.43
    tb(s, 8.0, y, 2.6, 0.35, lab, size=14, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 10.5, y, 1.7, 0.35, mio(val), size=14, color=INK, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
    hline(s, 8.0, y + 0.39, 4.2)
y = 2.72 + len(rows) * 0.43 + 0.06
tb(s, 8.0, y, 2.6, 0.42, "= Jahresgewinn", size=16, color=INK, font=HEAD, bold=True, anchor=MSO_ANCHOR.MIDDLE)
tb(s, 10.3, y, 1.9, 0.42, mio(b["profit"]), size=17, color=ORANGE, font=HEAD, bold=True,
   align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
logistics = b["depot_cost"] + b["satellite_costs"] + b["truck_costs"] + b["transporter_costs"]
tb(s, 8.0, y + 0.5, 4.2, 0.6,
   f"Größter Kostenblock: die Märkte selbst. Logistik kostet zusammen {mio(logistics)}.", size=12)
footer(s, 5)

# Folie 10: Erkenntnisse -------------------------------------------------------------
s = slides[9]
clear(s, CARD)
header(s, "Aufgabe 1 · Erkenntnisse", "Was wir gelernt haben – und was in Teil 2 kommt")
tb(s, 0.89, 2.11, 5.6, 0.3, "Regel 5 wirkt stark", size=14, color=KICK, font=HEAD, bold=True)
rounds = log["rounds"]
for n, r in enumerate(rounds):
    y = 2.6 + n * 0.72
    last = n == len(rounds) - 1
    w = 1.2 + 3.4 * r["profit"] / rounds[-1]["profit"]
    rect(s, 0.89, y, w, 0.52, ORANGE if last else BG, MSO_SHAPE.ROUNDED_RECTANGLE, adj=0.12)
    tb(s, 1.05, y, w - 0.2, 0.52, f"{mio(r['profit'])} · {r['n_stores']} Märkte", size=13,
       color=CARD if last else INK, bold=last, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 0.89 + w + 0.15, y, 1.0, 0.52, f"Runde {n + 1}", size=12, anchor=MSO_ANCHOR.MIDDLE)
tb(s, 0.89, 2.6 + len(rounds) * 0.72 + 0.05, 5.6, 0.7,
   "Ohne Kostendeckungsregel würden viele Märkte eröffnet, deren Belieferung mehr kostet, als sie einbringen.",
   size=13)
tb(s, 6.89, 2.11, 5.6, 0.3, "Schwachstellen = Ansatzpunkte für Teil 2", size=14, color=KICK, font=HEAD, bold=True)
weak = [("Depotstandort", "Der Schwerpunkt ist nicht automatisch der beste Ort – das Depot beliefert keinen Markt."),
        ("Satellitenwahl", "Nach Faustregel, nicht nach Gesamtgewinn."),
        ("Touren", "„Nächster Nachbar“ ist einfach, aber nicht kurz."),
        ("Teil 2", "Standorte, Märkte und Touren systematisch verbessern und die Gewinnbrücke zeigen.")]
for n, (k, t) in enumerate(weak):
    y = 2.55 + n * 0.98
    tb(s, 6.89, y, 5.56, 0.85, [[(k + "  ", {"bold": True, "color": ORANGE, "font": HEAD}), (t, {"color": INK})]],
       size=14)
    hline(s, 6.89, y + 0.86, 5.56)
footer(s, 10)

# Seitenzahlen der übrigen Folien an die tatsächliche Position anpassen -------------
for idx, sl in enumerate(slides):
    if idx in (2, 3, 4, 9):
        continue
    for sh in sl.shapes:
        if sh.has_text_frame and sh.text_frame.text.strip().isdigit() and sh.top > Inches(6.5):
            runs = sh.text_frame.paragraphs[0].runs
            runs[0].text = str(idx + 1)
            for r in runs[1:]:
                r.text = ""

prs.save(OUT)
print("saved", OUT)
