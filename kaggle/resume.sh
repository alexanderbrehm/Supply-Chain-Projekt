#!/bin/bash
# Setzt einen abgebrochenen Kaggle-Lauf fort: letzten Checkpoint holen, als privates
# Dataset ablegen und das Notebook mit diesem Dataset neu starten.
set -e
: "${KAGGLE_USER:?KAGGLE_USER setzen}"
HERE=$(cd "$(dirname "$0")" && pwd); KG="$HERE/kg.sh"
RUN="$KAGGLE_USER/supply-chain-projekt"; DS="$KAGGLE_USER/supply-chain-checkpoint"
T=$(mktemp -d); mkdir "$T/out" "$T/ds" "$T/push"

case "$("$KG" kernels status "$RUN")" in
  *RUNNING*|*QUEUED*|*COMPLETE*) echo "Lauf läuft noch oder ist fertig – nichts zu tun."; exit 0;;
esac
cp "$HERE/supply_chain_kaggle.ipynb" "$T/push/"
SRC='[]'
"$KG" kernels output "$RUN" -p "$T/out" --file-pattern 'checkpoint\.zip' || true
CP=$(find "$T/out" -name checkpoint.zip | head -1)
if [ -n "$CP" ]; then
  cp "$CP" "$T/ds/checkpoint.bin"
  echo "{\"title\": \"supply-chain-checkpoint\", \"id\": \"$DS\", \"licenses\": [{\"name\": \"other\"}]}" > "$T/ds/dataset-metadata.json"
  if "$KG" datasets status "$DS" >/dev/null 2>&1; then
    "$KG" datasets version -p "$T/ds" -m "Checkpoint $(date -u +%FT%TZ)"
  else
    "$KG" datasets create -p "$T/ds"      # privat (Standard)
  fi
  for _ in $(seq 20); do "$KG" datasets status "$DS" | grep -qi ready && break; sleep 10; done
  SRC="[\"$DS\"]"
else
  echo "Kein Checkpoint im Output – Neustart von vorn."
fi
python3 - "$HERE/kernel-metadata.json" "$T/push/kernel-metadata.json" "$RUN" "$SRC" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); m["id"] = sys.argv[3]; m["dataset_sources"] = json.loads(sys.argv[4])
json.dump(m, open(sys.argv[2], "w"), indent=2)
PY
"$KG" kernels push -p "$T/push"
