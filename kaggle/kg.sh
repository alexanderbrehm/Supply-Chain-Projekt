#!/bin/bash
# Kaggle-CLI für die Cloud-Sitzung: Der Proxy setzt den echten Token im Header ein,
# hier steht nur ein Platzhalter. KAGGLE_USER = Kaggle-Benutzername (Pflicht).
set -e
: "${KAGGLE_USER:?KAGGLE_USER setzen}"
export KAGGLE_API_TOKEN=KGAT_00000000000000000000000000000000
V="${KG_VENV:-/tmp/kaggle-cli}"
[ -x "$V/bin/kaggle" ] || { python3 -m venv "$V"; "$V/bin/pip" install -q kaggle >&2; }
python3 - <<'PY'
import hashlib, json, os, time
p = os.path.expanduser("~/.kaggle"); os.makedirs(p, exist_ok=True)
json.dump({"token_sha256": hashlib.sha256(os.environ["KAGGLE_API_TOKEN"].encode()).hexdigest(),
           "username": os.environ["KAGGLE_USER"], "cached_at": int(time.time()), "expires_at": None},
          open(p + "/access_token_cache.json", "w"))
PY
exec "$V/bin/kaggle" "$@"
