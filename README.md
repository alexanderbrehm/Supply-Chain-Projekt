# Mini-Supermarkt-Netz – Supply-Chain-Optimierung

Ganzheitliches Optimierungsprojekt für ein deutsches Mini-Supermarkt-Netz:
Standortwahl, Satellitenlager, Märkte, Lieferzuordnung und Wochenrouten werden
gemeinsam geplant.  Als Solver wird **HiGHS** über `highspy` verwendet.

## 1. Schnellstart

Voraussetzungen: Python 3.12 und [`uv`](https://docs.astral.sh/uv/).

```bash
cd supply-chain-projekt   # Ordner des geklonten Repos
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Die drei Eingabedateien liegen in `Projektdateien/`:

* `Regions.csv`
* `DistanceMatrix.csv`
* `Parameter.csv`

### Aufgabe 1: Baseline nach Faustregeln

```bash
.venv/bin/python run_rule_baseline.py        # Netz, Gewinn, Karte
.venv/bin/python make_baseline_slides.py     # 4 Folien: slides/Baseline_Teil1.pptx
```

Fünf einfache Regeln (`scm/rule_baseline.py`): (1) Märkte nur bei positiver
Marge, (2) Depot im margengewichteten Schwerpunkt, (3) Satelliten für Märkte
mehr als 100 km vom nächsten Lager – nur wenn deren Marge die Fixkosten
deckt, (4) Zuordnung zum nächsten Lager und Touren nach „nächster Nachbar“
bis 8 h, (5) jeder Markt muss seinen Tourkostenanteil tragen.  Ergebnis:
Depot 221, Satelliten 38, 83, 144, 336, 421, 572, 84 Märkte, 48 Fahrten/Woche,
**2.192.346 EUR Jahresgewinn** (`results/baseline_regeln.json`).  Mit 80 km
Radius: 2.102.382 EUR, mit 120 km: 2.212.730 EUR.

### Baseline berechnen (erweitert)

```bash
.venv/bin/python run_baseline.py
```

Ergebnis: `results/baseline.json` (Netz + Gewinnaufschlüsselung).

### Referenzlauf: Depotsuche über alle 671 Regionen

```bash
.venv/bin/python run_depot_search.py
```

Das Skript baut **einen** Routenpool für alle 671 Regionen als Lager
(162.227 Routen, 8 s), löst für jedes mögliche Depot die LP-Relaxation des
starken Modells (Schranke) und danach das MILP für die Depots in absteigender
Schrankenreihenfolge, bis keine Schranke mehr über der besten Lösung liegt.
Laufzeit rund 6,7 min.  Ergebnisse: `results/milp_best.json` (Netz,
Zertifikat) und `results/depot_search.json` (Schranken aller Depots).

**Ergebnis: Depot 664, Satelliten 77, 122, 271, 419, 574, 117 Märkte,
57 Fahrten/Woche, 2.551.279 EUR Jahresgewinn – optimal für den Routenpool
über alle Depots und alle Lagerregionen.**

### Sensitivitätslauf (202 Kandidaten) berechnen

```bash
.venv/bin/python run_milp.py --candidates 200 --time-limit 900 --out results/milp_200
```

Wichtige Optionen:

| Option | Bedeutung |
|---|---|
| `--candidates N` | Top-N der heuristisch bewerteten Lagerregionen (Default 200); erzwungene Regionen kommen hinzu |
| `--time-limit S` | Zeitlimit für HiGHS in Sekunden |
| `--pair-threshold KM` | maximale Distanz für zusätzliche Zweier-Routen im Pool |
| `--jitter N` | zusätzliche randomisierte Savings-Läufe für den Routenpool |
| `--initial FILE` | Warmstart aus einem früheren Ergebnis |
| `--out FILE` | Zielpfad der JSON-Ergebnisdatei |

### Historischer 640er-Lauf (Depot fest 379)

```bash
.venv/bin/python run_proof.py
```

Das Skript löst die Relaxation mit stetigem `λ`, prüft die Ganzzahligkeit der
Optimallösung, extrahiert das Netz und schreibt `results/milp_640.json`
(Laufzeit rund 568 s).  Er war die frühere Referenz bei fest vorgegebenem
Depot 379 und bleibt als Vergleich erhalten.

### Robustheit

```bash
.venv/bin/python run_robustness.py --base results/milp_best.json --free-depot --time-limit 1200
```

Das Skript bewertet das bestehende Netz (Depot 664) unter beiden Szenarien und
baut für jedes Szenario einen **szenariospezifischen Routenpool** über alle
Lagerregionen auf (inkl. der durch den geänderten Rohertrag neu positiven
Märkte).  Dann wird zweimal reoptimiert: bei festem Depot 664 (mit dem
bestehenden Netz als Warmstart) und mit `--free-depot` über alle Depots per
LP-Schranken und exakten MILPs (`scm/depot_search.py`).  Alle Läufe enden mit
`kOptimal`, Gap 0; Gesamtlaufzeit rund 18 min.  Mit `--only pessimistisch`
bzw. `--only optimistisch` lässt sich ein Szenario einzeln rechnen.
Ergebnisse: `results/robustness_*.json`, `results/robustness_summary.json`,
Log `results/robustness_best.log`.

| Szenario | Bestehend (Depot 664) | Reoptimiert, Depot 664 | Reoptimiert, Depot frei | Delta | Depot | Märkte | Satelliten |
|---|---:|---:|---:|---:|---|---:|---|
| Pessimistisch | 1.576.277 EUR | 1.645.327 EUR | **1.651.768 EUR** | +75.491 EUR | 664 → 419 | 117 → 88 | 5 → 3 (81, 331, 574) |
| Optimistisch | 3.526.282 EUR | 3.528.217 EUR | **3.528.217 EUR** | +1.935 EUR | 664 → 664 | 117 → 118 | 5 → 5 |

Unter dem pessimistischen Szenario lohnt sich ein deutlich kleineres Netz:
88 statt 117 Märkte und nur drei Satelliten.  Der größte Teil des Gewinns
(+69.050 EUR) kommt schon bei festem Depot aus dem Schließen unrentabler
Märkte; der Wechsel auf Depot 419 bringt weitere 6.441 EUR.  Unter dem
optimistischen Szenario bleibt Depot 664 optimal, nur ein Markt kommt hinzu.
Das Referenznetz ist damit robust: Es bleibt in beiden Szenarien profitabel
und liegt höchstens 4,6 % unter dem jeweiligen Szenariooptimum.

Die früheren Szenarioläufe zum Netz mit Depot 379 (`kTimeLimit`, Gap 7,34 % bzw.
3,82 %) liegen in `results/archive_640/`, die noch älteren 202er-Läufe in
`results/archive_202/`.

### Tests

```bash
.venv/bin/python -m pytest -q
```

## 2. Modell

### Entscheidungen

* Depotregion `d` (genau eine) – über alle 671 Regionen: LP-Schranke je
  Depot, danach exaktes MILP für jedes Depot, dessen Schranke die beste
  Lösung noch schlagen könnte (`scm/depot_search.py`),
* Satellitenregionen `S` (optional),
* geöffnete Märkte `I_open`,
* Zuordnung jedes geöffneten Marktes zu genau einem Lager,
* Wochenrouten je Lager (Reihenfolge der Märkte),
* Routenmultiplizität `0…v` pro Woche mit `v = 3`.

### Annahmen

* 52 identische Wochen pro Jahr.
* Jeder geöffnete Markt wird genau `v`-mal pro Woche beliefert (Datenwert:
  `v = 3`).
* Ein Markt wird pro Route höchstens einmal angefahren; die Routen dürfen
  sich zwischen den drei Wochenlieferungen unterscheiden.
* Eine Route ist eine Rundtour Lager → Märkte → Lager.  Fahrzeit
  (Distanz / 50 km/h) plus 30 min Servicezeit pro Markt darf 8 h nicht
  überschreiten.
* Lkw fahren genau einmal pro Woche vom Depot zu jedem Satelliten (Hin- und
  Rückfahrt).
* Fahrzeuganzahl, Kapazitäten und Bestände sind unbeschränkt.
* Ein Markt deckt den Rohertrag seiner Region vollständig ab.

### Zielfunktion

```text
Gewinn = Σ Rohertrag(geöffnete Märkte)
       − Σ Marktkosten
       − Depotkosten
       − Σ Satellitenkosten
       − Σ Lkw-Kosten (Depot ↔ Satellit)
       − Σ Transporterkosten (Routen)
```

### MILP

Das Optimierungsmodell ist ein Set-Partitioning-Modell mit Standort- und
Zuordnungsentscheidungen:

* `y_i ∈ {0,1}`: Markt `i` geöffnet,
* `z_w ∈ {0,1}`: Lager `w` geöffnet (Depot oder Satellit),
* `a_{i,w} ∈ {0,1}`: Markt `i` wird von Lager `w` bedient,
* `λ_r ∈ {0,…,v}`: Route `r` wird 0- bis `v`-mal pro Woche gefahren.

Nebenbedingungen:

```text
Σ_{r ∋ i} λ_r = v · y_i                für jeden Markt i
Σ_w a_{i,w} = y_i                      für jeden Markt i
Σ_{r ∋ i, r aus w} λ_r ≤ v · a_{i,w}   für jedes Paar (i,w)
a_{i,w} ≤ z_w                          für jedes Paar (i,w)   (starke Kopplung)
Σ_{r aus w} λ_r ≤ M_w z_w              für jedes Lager w
```

Dabei ist `M_w = v · |{i : i kommt in einer Route von w vor}|` eine gültige
Obergrenze für die Fahrten von Lager `w`.

Die **starke Kopplung** `a_{i,w} ≤ z_w` folgt aus dem ganzzahligen Modell und
schneidet keine zulässige Lösung ab.  Sie ersetzt in der LP-Relaxation die
schwache Big-M-Kopplung: Beim 202er-Pool fällt die LP-Schranke von
3,156 auf 2,401 Mio. EUR – das ist exakt das ganzzahlige Optimum – und das MILP
löst in 8 s statt 81 s.  `solve_milp(..., strong_linking=False)` rechnet die
alte Formulierung.

Die **Depotwahl** nutzt, dass der Routenpool nicht vom Depot abhängt: Eine
Route gehört zu einem Lager, und das Depot ist nur das Lager, das immer offen
ist, Depot- statt Satellitenkosten trägt und keinen Lkw-Pendel braucht.  Ein
einziges LP-Modell wird daher für jedes Depot nur in Zielfunktion und
Schranken der `z`-Variablen angepasst (rund 0,6 s pro Depot).

Die Route `r` enthält eine Menge von Märkten; ihre Kosten sind die Rundtour
vom Lager über diese Märkte zurück zum Lager (bis 13 Märkte exakt per
Held-Karp, darüber 2-opt-Heuristik), annualisiert mit 52 Wochen.  Der
Routenpool wird aus Savings-Routen, Singletons, kurzen Zweier-Routen und
optionalen Jitter-Varianten erzeugt.

## 3. Ergebnisse

| Lauf | Kandidaten | Routenpool | Märkte | Fahrten/Woche | Jahresgewinn | Gap | Laufzeit |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | alle 671 Depots | Savings | 120 | 60 | 2.312.477 EUR | – | 170 s |
| MILP 202 (Sensitivität) | 202 | 103.063 | 111 | 54 | 2.400.887 EUR | 0,00 % | 481 s |
| MILP 640, Depot fest 379 | 640 | 159.060 | 115 | 57 | 2.422.985 EUR | 0,00 % | 568 s |
| **Depotsuche (Referenz)** | **alle 671 Depots und Lager** | **162.227** | **117** | **57** | **2.551.279 EUR** | **0,00 %** | **403 s** |

Die Depotsuche ist die Referenz (`results/milp_best.json`): **Depot 664**,
Satelliten **77, 122, 271, 419, 574**.  Sie verbessert die Baseline um
**238.803 EUR (+10,33 %)** und den früheren 640er-Lauf mit Depot 379 um
**128.294 EUR (+5,29 %)**.

Warum war 379 falsch?  Die Baseline bewertet jedes Depot **ohne Satelliten**
und ergänzt Satelliten erst danach.  Mit Satelliten ist ein Depot günstig,
das selbst niedrige Depotkosten hat (664: 317.613 EUR statt 336.787 EUR) und
nah an den Satelliten liegt.  Nach LP-Schranke liegen 318 der 665 nutzbaren
Depots über dem Wert von 379; das LP für Depot 664 ist bereits ganzzahlig.
Die zehn besten Schranken: 664 (2,551), 667 (2,550), 668 (2,547), 41 (2,544),
419 (2,542), 665, 39, 22, 37, 253 Mio. EUR.

Der 640er-Beweis wurde als Relaxation der Routenmultiplizitäten geführt:
Markt-, Lager- und Zuordnungsvariablen bleiben binär, `λ` wird stetig.  HiGHS
meldet `kOptimal`; die Optimallösung ist **ganzzahlig** und ergibt exakt
dieselbe Bewertung wie das extrahierte Netz.  Damit ist der 640er-Routenpool
exakt gelöst.  Der ganzzahlige 640er-MILP-Lauf selbst erreichte nach 1.827,6 s
nur `kTimeLimit` mit Gap 3,5685 %.

Die Robustheitsergebnisse (Abschnitt 1, „Robustheit“) stehen in `results/robustness_summary.json`; die
Einzelresultate liegen in `results/robustness_pessimistisch.json` und
`results/robustness_optimistisch.json`.  Das Skript `make_report.py` erzeugt daraus:

* `slides/gewinnbruecke.png`
* `slides/netzwerk.png`
* `slides/robustheit.png`
* die Präsentation `slides/Mini-Supermarkt-Netz.pptx`

## 4. Optimalität – was bewiesen ist und was nicht

Die Depotsuche liefert ein zertifiziertes Optimum für den **verwendeten
Routenpool** über **alle 671 Depots und alle 671 Lagerregionen**:

* Für jedes der 665 nutzbaren Depots ist die LP-Schranke des starken Modells
  berechnet (`results/depot_search.json`).  Sechs Regionen haben keine
  zulässige Route und können kein Depot sein.
* Die höchste Schranke hat Depot 664; sein MILP ergibt mit Gap 0 genau diesen
  Wert.  Keine andere Schranke liegt darüber – kein anderes Depot kann also
  besser sein.
* Das Netz ist mit `scm.network.evaluate` (strenge Validierung) geprüft.

Offen bleibt nur: **alle theoretisch möglichen Routen**.  Der Pool enthält
162.227 heuristisch erzeugte Routen.  Da das starke LP fast immer ganzzahlig
ist, würde Column Generation mit dem exakten Pricing aus `scm/pricing.py` an
der Wurzel jetzt einen echten globalen Beweis liefern; das ist der nächste
Schritt.

Der frühere 640er-Lauf (Depot fest 379) war optimal für seinen Routenpool und
alle 671 Lagerregionen bei diesem festen Depot:

* 31 Regionen sind durch eine Lagerregion mit nicht höheren Fixkosten und
  nicht größeren Distanzen zu allen Märkten dominiert.  Für jede dominierte
  Region wurde eine Dominanzkette in die Pareto-Front verifiziert.
* Die verbleibenden **640 nicht-dominierten Regionen** sind daher
  kandidatenvollständig: Jede Lösung mit einer dominierten Region lässt sich
  ohne Verschlechterung in eine Lösung mit ihrem Dominator umwandeln.
* Die 202er-Menge des früheren Referenzlaufs ist **nicht**
  kandidatenvollständig; 443 nicht-dominierte Regionen fehlen dort.  Sie bleibt
  als Sensitivität dokumentiert.

Für diesen Lauf galt noch:

* Das Depot 379 wurde vorgelagert in der Baseline bestimmt – das hat sich mit
  der Depotsuche als um 128.294 EUR zu schlecht erwiesen.
* Die LP-Relaxation der damaligen (schwachen) Formulierung lieferte beim
  202er-Modell 3,156 Mio. EUR und war zu schwach für einen Beweis; mit der
  starken Kopplung ist sie gleich dem Optimum.

### 4.1 Kandidatenvollständigkeit und 640er-Beweis

Die Details und Rohdaten des 640er-Beweises liegen in
`experiments/full_exact/`:

* `build_candidates.py` erzeugt die 640er-Pareto-Front und verifiziert alle
  Dominanzketten,
* `run_expanded.py` dokumentiert den ganzzahligen 640er-MILP-Lauf
  (`kTimeLimit`, Gap 3,5685 %),
* `run_relaxed_bound.py` löst die Relaxation mit stetigem `λ` und erzeugt die
  Solution-Datei,
* `extract_solution.py` extrahiert und validiert das ganzzahlige Netz,
* `results/milp_640.sol` und `results/milp_640_proof.log` dokumentieren den Beweislauf.

Ein exakter Pricing-Prototyp (`scm/pricing.py`) löst die getesteten Lager
149, 122, 575, 84, 419, 271 und 379 exakt (0,1–220,9 s).  Der Engpass ist die
Anzahl der Pricing-Aufrufe über 640 Lager und viele Branch-and-Price-Knoten.
Ein Probelauf mit sechs neuen Routen erhöhte die LP-Schranke von 3,3345 auf
3,3393 Mio. EUR; die verbleibende Lücke zum Integer-Optimum ist damit
Integralität der Standort-/Zuordnungsentscheidungen, nicht der Routenpool.

Die Baseline-Enumeration führt Depot 379 nur mit **2.512 EUR Vorsprung**
vor Depot 351 (722.019 vs. 719.507 EUR); die Depotwahl ist damit nicht
bewiesen.  Ein 640er-Relaxationslauf für Depot 375 ergibt 2.422.478,98 EUR
(`kOptimal`, 754,0 s, ganzzahlig) und liegt damit nur **506,12 EUR** unter
379.  Depot 351 liegt 2.582,37 EUR, Depot 349 8.296,20 EUR und Depot 350
14.884,56 EUR unter 379.  Das stützt 379, ist aber kein Beweis über alle 671
Depots.  Eine räumliche Top-5-Reduktion (316 Kandidaten, 93.092 Routen) ist 21.955 EUR
schlechter als die Referenz, weil sie die entscheidenden Satelliten 84 und 574
ausschließt.  Mit erzwungenen Referenzsatelliten (318 Kandidaten) bleibt das
Optimum erhalten und der Beweis dauert nur 305,5 s.  Räumliche Nähe ist also
ein Speed-up, kein Beweis.

Für die **optimale Zuordnung** wurde das Routing über alle Routen bewiesen:
Der feste Zuordnungsmaster hat 936.596,31 EUR Transporterkosten, keine Route
mit positivem reduziertem Preis und eine ganzzahlige Optimallösung
(`fixed_network_bp.log`).  Offen bleibt der Beweis für andere Zuordnungen und
alle 671 Depots.

## 5. Projektstruktur

```text
scm/
  data.py          Daten laden und validieren
  network.py       Netzwerk, Profitbewertung, Validierung
  routing.py       Savings, 2-opt, Held-Karp, Routenfeasibility
  rule_baseline.py Aufgabe 1: Baseline nach fünf Faustregeln
  baseline.py      Analytische Baseline + lokale Verbesserung
  routes_pool.py   Routenpool für das MILP
  milp.py          Set-Partitioning-MILP mit HiGHS (starke Kopplung a ≤ z)
  depot_search.py  LP-Schranken je Depot + exakte Depotsuche
  pricing.py       Exaktes Pricing (Branch-and-Price-Prototyp)
  scenarios.py     Robustheitsszenarien und Repricing
  analysis.py      Gewinnbrücke, Netzkarte, Szenariovergleich
  io.py            JSON-Serialisierung
run_baseline.py    Baseline ausführen
run_depot_search.py Referenzlauf: Depotsuche über alle Regionen
run_milp.py        MILP bei festem Depot ausführen
run_proof.py       640er-Pool-Beweis reproduzieren
run_robustness.py  Szenarien bewerten und reoptimieren
make_report.py     Abbildungen und Präsentation erzeugen
tests/             Pytest-Tests
results/           JSON-Ergebnisse und Provenienz (results/README.md)
slides/            Abbildungen und PPTX
experiments/       Kandidatenvollständigkeit und 640er-Beweis
```

## 6. Reproduzierbarkeit

Alle Zufallskomponenten (Jitter) verwenden einen festen Seed.  HiGHS läuft mit
fester Thread-Zahl und Zeitlimit.  Die Ergebnisse können je nach
HiGHS-Version und Thread-Anzahl minimal variieren; die JSON-Dateien enthalten
Status, Gap und Laufzeit.
