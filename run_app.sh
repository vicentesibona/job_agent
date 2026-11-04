#!/usr/bin/env bash
# Lanzador de la app web (revisor de ofertas vs CVs).
# Si el entorno virtual no existe, lo crea e instala requirements.txt.
# El directorio venv/ es local y está ignorado por Git: no se comparte.

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${SCRIPT_DIR}/venv"
PY="${VENV}/bin/python"

if [ ! -x "$PY" ]; then
    echo "Entorno virtual no encontrado. Creando ${VENV} (local, no se versiona)..."
    if ! python3 -m venv "$VENV"; then
        echo "No se pudo crear el entorno virtual. Instala python3-venv y vuelve a intentarlo." >&2
        exit 1
    fi
    "$PY" -m pip install -r "${SCRIPT_DIR}/requirements.txt"
    echo "Entorno listo."
fi

# Ejecutar la app pasando los argumentos recibidos
exec "$PY" "${SCRIPT_DIR}/app.py" "$@"
