# Projekt auf Kaggle rechnen

`supply_chain_kaggle.ipynb` holt das Repo von GitHub und rechnet alles in der
Kaggle-Cloud nach:

* Tests
* Aufgabe 1: Regel-Baseline
* Aufgabe 2: MILP mit Depotsuche
* Robustheitsanalyse
* Bericht und Folien

Die Ergebnisse landen in `/kaggle/working/ergebnisse.zip`.

## Variante A: im Browser (ohne Installation)

1. Auf kaggle.com einloggen → **Create → New Notebook**.
2. **File → Import Notebook** → `supply_chain_kaggle.ipynb` hochladen.
3. Rechts im Panel *Session options*:
   * **Internet: On**. Dafür muss das Konto einmalig per Handynummer verifiziert sein.
   * **Accelerator: None**.
4. Oben **Save Version → Save & Run All (Commit)**. Der Lauf läuft dann auf
   Kaggle weiter, auch wenn der Browser zu ist.
5. Nach ca. 30 Minuten: Version öffnen → **Output** → `ergebnisse.zip`
   herunterladen.

Ohne Robustheitsanalyse dauert der Lauf nur ca. 10 Minuten. Dafür in der zweiten
Zelle `ROBUSTHEIT = False` setzen.

## Variante B: per Kaggle-API

```bash
pip install kaggle
# API-Token: kaggle.com → Settings → API → Create New Token
#   → kaggle.json nach ~/.kaggle/ legen
# In kernel-metadata.json "DEIN-KAGGLE-NAME" durch den eigenen Benutzernamen ersetzen.
kaggle kernels push -p kaggle/                       # startet den Lauf
kaggle kernels status DEIN-KAGGLE-NAME/supply-chain-projekt
kaggle kernels output DEIN-KAGGLE-NAME/supply-chain-projekt -p ergebnisse/
```
