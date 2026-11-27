#!/usr/bin/env bash
# Repoyu klonladıktan sonra BİR KEZ çalıştır: bash scripts/setup-hooks.sh
set -e
PY="$(command -v python3 || command -v python)"
"$PY" -m pip install --user pre-commit >/dev/null
"$PY" -m pre_commit install --hook-type commit-msg
echo "Tamam: AI co-author satırları artık commit'ten otomatik silinecek."
