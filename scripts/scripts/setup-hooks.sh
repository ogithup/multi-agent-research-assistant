#!/usr/bin/env bash
# Repoyu klonladıktan sonra BİR KEZ çalıştır: bash scripts/setup-hooks.sh
set -e
pip install --user pre-commit >/dev/null 2>&1 || true
pre-commit install --hook-type pre-commit --hook-type commit-msg
echo "Tamam: AI co-author satırları artık commit'ten otomatik silinecek."
