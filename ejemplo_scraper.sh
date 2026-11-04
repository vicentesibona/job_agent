#!/usr/bin/env bash
# Ejemplo de ejecución del scraper de LinkedIn con parámetros explícitos.
# Uso: ./ejemplo_scraper.sh

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

"${SCRIPT_DIR}/run.sh" \
    --limit 50 \
    --location "Santiago, Chile" \
    --keywords "Data Scientist" "Business Intelligence" "Machine Learning"\
    --delay 2.5 \
    --output empleos_santiago \
    --db empleos_santiago.db
