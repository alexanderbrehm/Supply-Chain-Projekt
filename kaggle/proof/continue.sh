#!/bin/bash
# Startet den Langlauf oder setzt ihn fort. Tut nichts, solange er läuft oder der Beweis fertig ist.
set -e
: "${KAGGLE_USER:?KAGGLE_USER setzen}"
HERE=$(cd "$(dirname "$0")" && pwd); KG="$HERE/../kg.sh"
RUN="$KAGGLE_USER/supply-chain-globales-optimum"; DS="$KAGGLE_USER/supply-chain-zwischenstand"
T=$(mktemp -d); mkdir "$T/out" "$T/ds" "$T/push"; SRC='[]'
if [ "$1" != "--start" ]; then
  ST=$("$KG" kernels status "$RUN"); echo "$ST"
  case "$ST" in *RUNNING*|*QUEUED*) echo "Läuft noch."; exit 0;; esac
  "$KG" kernels output "$RUN" -p "$T/out" --file-pattern '^global_(state\.pkl|best\.json)$' >/dev/null
  ls -la "$T/out"
  if [ -f "$T/out/global_best.json" ]; then
    cp "$T/out/global_best.json" "$HERE/../../results/global_best.json"
    python3 -c "
import json,sys; r=json.load(open('$T/out/global_best.json'))
print('Gewinn', r['breakdown']['profit'], 'Obergrenze', r['global_upper_bound'], 'Beweis fertig', r['proof_complete'], 'offene Depots', len(r['open_depots']))
sys.exit(10 if r['proof_complete'] or r.get('stalled') else 0)" || { echo "Beweis fertig oder Verfahren ausgereizt - kein Neustart."; exit 0; }
  fi
  [ -f "$T/out/global_state.pkl" ] || { echo "FEHLER: kein Zwischenstand im Output - bitte prüfen, kein automatischer Neustart."; exit 1; }
  cp "$T/out/global_state.pkl" "$T/ds/"
  echo "{\"title\": \"supply-chain-zwischenstand\", \"id\": \"$DS\", \"licenses\": [{\"name\": \"other\"}]}" > "$T/ds/dataset-metadata.json"
  if "$KG" datasets status "$DS" >/dev/null 2>&1; then "$KG" datasets version -p "$T/ds" -m "Zwischenstand"
  else "$KG" datasets create -p "$T/ds"; fi      # privat (Standard)
  sleep 20
  for _ in $(seq 30); do "$KG" datasets status "$DS" | grep -qi ready && break; sleep 10; done
  SRC="[\"$DS\"]"
fi
cp "$HERE/global_proof.ipynb" "$T/push/"
python3 - "$HERE/kernel-metadata.json" "$T/push/kernel-metadata.json" "$RUN" "$SRC" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); m["id"] = sys.argv[3]; m["dataset_sources"] = json.loads(sys.argv[4])
json.dump(m, open(sys.argv[2], "w"), indent=2)
PY
"$KG" kernels push -p "$T/push"
