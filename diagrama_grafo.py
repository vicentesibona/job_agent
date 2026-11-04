#!/usr/bin/env python3
"""
DIAGRAMA DEL GRAFO LANGGRAPH
============================

Genera una imagen (PNG) con el diagrama del grafo definido en `build_graph()`
de agent.py.

Cómo funciona:
    1. Construye el grafo real con `agent.build_graph()` usando LLM "falsos"
       (los modelos solo se usan al ejecutar los nodos, no al construirlos; por
       eso no hace falta clave de API ni conexión a Ollama).
    2. Lee nodos y aristas del grafo compilado (graph.get_graph()) para que el
       dibujo SIEMPRE refleje la estructura real del código.
    3. Escribe el código Mermaid (.mmd) y lo renderiza a PNG usando un servicio
       público de renderizado (mermaid.ink, con kroki.io como respaldo).

Uso:
    python diagrama_grafo.py                     # -> grafo_langgraph.png
    python diagrama_grafo.py --out mi_grafo.png  # ruta personalizada

Si no hay internet, el archivo .mmd queda guardado igualmente y puedes pegarlo
en https://mermaid.live para exportar la imagen manualmente.
"""

import argparse
import base64
import urllib.parse
import urllib.request
from pathlib import Path

import agent

# Texto que se muestra dentro de cada nodo (nombre real + explicación breve).
NODE_LABELS = {
    "__start__": "START",
    "analizar_oferta": (
        "analizar_oferta<br/>Redactor (Nemotron Ultra 550B · OpenRouter)<br/>"
        "Analiza la oferta: requisitos,<br/>palabras clave ATS y responsabilidades"
    ),
    "redactar_cv": (
        "redactar_cv<br/>Redactor (Nemotron Ultra 550B · OpenRouter)<br/>"
        "Redacta el CV usando solo<br/>el CV base + el análisis"
    ),
    "revisar": (
        "revisar<br/>Auditor (Gemini)<br/>"
        "Auditoría de veracidad:<br/>reglas por código + auditor LLM"
    ),
    "__end__": "END",
}

# Etiquetas de las aristas condicionales (revisar -> ¿qué hacer?).
EDGE_LABELS = {
    ("revisar", "redactar_cv"): "hay problemas<br/>y quedan reintentos",
    ("revisar", "__end__"): "sin problemas<br/>o sin reintentos",
}

MERMAID_STYLE = """
    classDef default fill:#eef2ff,stroke:#4f46e5,stroke-width:2px,color:#1e1b4b
    classDef first fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#14532d
    classDef last fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#450a0a
"""

# Encabezado Mermaid: título visible y opciones de dibujo (horizontal, sin recorte de texto).
MERMAID_HEADER = """---
title: Grafo LangGraph del agente (agent.py) — redactor Nemotron Ultra 550B (OpenRouter, gratis) · auditor Gemini
config:
  flowchart:
    curve: basis
    nodeSpacing: 50
    rankSpacing: 70
    wrap: false
---
flowchart LR
"""


def graph_to_mermaid(graph) -> str:
    """
    Convierte el grafo compilado de LangGraph en código Mermaid.

    Parámetros:
        graph : grafo devuelto por `StateGraph(...).compile()`.

    Devuelve:
        Texto Mermaid listo para renderizar.
    """
    g = graph.get_graph()
    lines = [MERMAID_HEADER.rstrip("\n")]

    # Nodos: START/END con forma redondeada, el resto como rectángulos.
    for node in g.nodes.values():
        label = NODE_LABELS.get(node.id, node.name)
        if node.id in ("__start__", "__end__"):
            lines.append(f'    {node.id}(["{label}"])')
        else:
            lines.append(f'    {node.id}["{label}"]')

    # Aristas: continuas las fijas, punteadas las condicionales.
    for edge in g.edges:
        arrow = "-.->" if edge.conditional else "-->"
        label = EDGE_LABELS.get((edge.source, edge.target))
        if label:
            lines.append(f"    {edge.source} {arrow}|{label}| {edge.target}")
        else:
            lines.append(f"    {edge.source} {arrow} {edge.target}")

    # Colores (se aplican al final, como en cualquier diagrama Mermaid).
    lines.append(f'    class __start__ first')
    lines.append(f'    class __end__ last')
    return "\n".join(lines).rstrip() + "\n" + MERMAID_STYLE + "\n"


def render_png(mermaid_code: str) -> bytes:
    """
    Renderiza el código Mermaid a PNG.

    Intenta primero mermaid.ink y, si falla, kroki.io.

    Parámetros:
        mermaid_code : el diagrama en sintaxis Mermaid.

    Devuelve:
        Los bytes de la imagen PNG.

    Lanza:
        RuntimeError si ningún servicio pudo renderizar el diagrama.
    """
    # --- Opción 1: mermaid.ink (recibe el código en base64 dentro de la URL) ---
    encoded = base64.urlsafe_b64encode(mermaid_code.encode("utf-8")).decode("ascii")
    url = f"https://mermaid.ink/img/{encoded}?type=png&bgColor=FFFFFF"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception as exc:  # sin red, servicio caído, etc.
        print(f"  mermaid.ink no respondió ({exc}); probando kroki.io ...")

    # --- Opción 2: kroki.io (recibe el código en el cuerpo del POST) ----------
    req = urllib.request.Request(
        "https://kroki.io/mermaid/png",
        data=mermaid_code.encode("utf-8"),
        headers={"Content-Type": "text/plain", "User-Agent": "Mozilla/5.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception as exc:
        raise RuntimeError(
            f"No se pudo renderizar la imagen ({exc}). "
            "El archivo .mmd se guardó: pégalo en https://mermaid.live para exportar el PNG."
        ) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera el diagrama PNG del grafo LangGraph.")
    parser.add_argument("--out", default="grafo_langgraph.png",
                        help="Ruta del PNG de salida (por defecto: grafo_langgraph.png).")
    parser.add_argument("--revisions", type=int, default=1,
                        help="Valor de max_revisions usado al construir el grafo (solo afecta a la etiqueta).")
    args = parser.parse_args()

    # LLM de mentira: build_graph() solo guarda las referencias para los nodos;
    # no se invocan, así que no necesitamos claves ni servidores.
    graph = agent.build_graph(writer_llm=object(), reviewer_llm=object(),
                              max_revisions=args.revisions)

    mermaid_code = graph_to_mermaid(graph)
    out_png = Path(args.out)
    out_png.parent.mkdir(parents=True, exist_ok=True)

    # Guarda siempre el fuente Mermaid (útil sin internet o para editarlo).
    out_mmd = out_png.with_suffix(".mmd")
    out_mmd.write_text(mermaid_code, encoding="utf-8")
    print(f"✓ Código Mermaid: {out_mmd}")

    out_png.write_bytes(render_png(mermaid_code))
    print(f"✓ Imagen PNG:     {out_png}")


if __name__ == "__main__":
    main()
