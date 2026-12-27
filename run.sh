#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
source .venv/bin/activate
if [[ -f .env ]]; then set -a; source .env; set +a; fi
python -m pip install -r requirements.txt
exec uvicorn yuno.api:app --host 127.0.0.1 --port 8000 --workers 1
