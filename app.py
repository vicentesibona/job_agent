#!/usr/bin/env python3
"""
VISOR DE OFERTAS + CVs GENERADOS
================================

Qué hace, en una frase:
    Levanta una app web local que muestra, para cada oferta de empleo de la base
    SQLite `empleos_santiago.db`, la oferta original (desde la BD) junto al CV
    generado por el agente (carpeta `output/`), emparejados por identificador.

Relación con el resto del proyecto:
    - `linkedin_scraper.py` crea la tabla `empleos` en la BD (una fila por oferta,
      clave primaria `identificador`).
    - `agent.py` lee esa tabla y escribe un archivo por oferta en `output/`
      llamado `cv_{identificador}_{slug_del_titulo}.md`.
    La app lee ambos en modo lectura y puede lanzarlos como subprocesos en
    segundo plano desde sus botones de scraper y generación de CV.

Sin dependencias extra: usa solo la librería estándar de Python
(http.server + sqlite3). La interfaz es un único archivo HTML en `web/`.

Uso:
    python app.py                       # http://localhost:8000
    python app.py --port 8080 --db empleos_santiago.db --output output
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import unicodedata
import webbrowser
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import md2html
import perfil_store
import profile_store

# `render.py` es el renderizador de diseño del proyecto (Markdown -> HTML con estilos
# de CV). Se usa si está disponible; si no, se recurre a `md2html`, que no depende
# de ningún paquete externo.
try:
    import render as cv_render
except Exception:  # pragma: no cover - depende del entorno
    cv_render = None


def weasyprint_available() -> bool:
    """True si se puede generar PDF (WeasyPrint instalado y funcional)."""
    try:
        import weasyprint  # noqa: F401
        return True
    except Exception:
        return False


def cv_pdf_filename(title: str, company: str = "", fallback: str = "CV") -> str:
    """Nombre del PDF: "cargo-empresa.pdf" (con fallback si render no está)."""
    if cv_render is not None and hasattr(cv_render, "pdf_filename"):
        return cv_render.pdf_filename(title, company, fallback)
    raw = "-".join(
        str(v).strip() for v in (title, company) if v and str(v).strip()
    )
    clean = (
        unicodedata.normalize("NFKD", raw)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    clean = re.sub(r"[^A-Za-z0-9]+", "-", clean).strip("-")
    return f"{clean or fallback}.pdf"

# ----------------------------------------------------------------------------
# CONFIGURACIÓN POR DEFECTO
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "empleos_santiago.db"
DEFAULT_OUT = BASE_DIR / "output"
DEFAULT_APPS = BASE_DIR / "postulaciones.json"
WEB_DIR = BASE_DIR / "web"

# Parámetros fijos de las tareas lanzadas desde la app.
SCRAPER_SCRIPT = BASE_DIR / "linkedin_scraper.py"
AGENT_SCRIPT = BASE_DIR / "agent.py"
CV_BASE_FILE = BASE_DIR / "cv_base.md"
SCRAPER_LOCATION = "Santiago, Chile"
SCRAPER_KEYWORDS = [
    "Ingeniero de Mejora Continua",
    "Ingeniero de Proceso",
    "Excelencia Operacional",
]
SCRAPER_DEFAULT_LIMIT = 5
SCRAPER_MAX_LIMIT = 100
CV_WRITER_PROVIDER = "gemini"
CV_WRITER_MODEL = "gemini-3.5-flash-lite"
CV_REVIEW_PROVIDER = "anthropic"
CV_REVIEW_MODEL = "claude-haiku-5-5"

# El estado de postulación se guarda en un JSON aparte para no escribir en la
# base que actualiza el scraper. El lock evita perder cambios si llegan dos
# clics al mismo tiempo (el servidor es multihilo).
APPLICATIONS_LOCK = threading.Lock()
PROFILE_LOCK = threading.Lock()

# Estado de las tareas en segundo plano (scraper y generación de CV).
SCRAPER_LOCK = threading.Lock()
SCRAPER_STATE: dict = {
    "running": False,
    "limit": None,
    "started_at": "",
    "finished_at": "",
    "returncode": None,
    "error": "",
    "log": [],
    "total_jobs": None,
}
CV_LOCK = threading.Lock()
CV_STATE: dict = {
    "running": False,
    "ids": [],
    "skipped": [],
    "generated": [],
    "failed": [],
    "started_at": "",
    "finished_at": "",
    "returncode": None,
    "error": "",
    "log": [],
}
LOG_LIMIT = 300


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_env_file(path: Path) -> None:
    """
    Carga el archivo .env del proyecto y tiene prioridad sobre variables ya
    definidas (así siempre se usan las claves de esta carpeta).
    Tolera nombres con espacios o guiones (ej: 'Gemini_API', 'MISTRAL_API-KEY').
    """
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = re.sub(r"[\s\-]+", "_", name.strip().upper())
        value = value.strip().strip("'\"")
        if name and value:
            os.environ[name] = value


def task_python() -> str:
    """Python del venv local si existe; si no, el mismo que corre la app."""
    venv_py = BASE_DIR / "venv" / "bin" / "python"
    return str(venv_py) if venv_py.is_file() else sys.executable


def task_env() -> dict:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    return env


def append_log(state: dict, line: str) -> None:
    log = state["log"]
    log.append(line)
    if len(log) > LOG_LIMIT:
        del log[: -LOG_LIMIT]


def state_snapshot(state: dict, lock: threading.Lock, log_tail: int = 12) -> dict:
    with lock:
        snap = {}
        for key, value in state.items():
            if key == "log":
                snap[key] = list(value[-log_tail:])
            elif isinstance(value, list):
                snap[key] = list(value)
            else:
                snap[key] = value
        return snap


def tasks_running() -> bool:
    """True si hay una búsqueda o generación de CV en curso."""
    with SCRAPER_LOCK:
        scraper = bool(SCRAPER_STATE.get("running"))
    with CV_LOCK:
        cv = bool(CV_STATE.get("running"))
    return scraper or cv

# Tabla y columnas de la BD (las mismas que usa linkedin_scraper.py).
TABLE = "empleos"
COL_ID = "identificador"
COL_TITLE = "empleo"
COL_COMPANY = "empresa"
COL_LOCATION = "ubicacion"

# agent.py guarda los CVs como: cv_{identificador}_{slug}.md
# y las versiones nuevas como: cv_{identificador}_{slug}_v2.md, _v3.md, ...
CV_FILENAME_RE = re.compile(
    r"^cv_(?P<id>[^_]+)_(?P<slug>.+?)(?:_v(?P<version>\d+))?\.(?P<ext>md|docx|txt|html)$",
    re.IGNORECASE,
)

# Formato "bonito" de los metadatos de la oferta (etiqueta -> columna en la BD).
META_FIELDS = [
    ("Empresa", COL_COMPANY),
    ("Ubicación", COL_LOCATION),
    ("Fecha de creación", "fecha_creacion"),
    ("Publicación", "fecha_publicacion_texto"),
    ("Nivel de experiencia", "nivel_experiencia"),
    ("Tipo de empleo", "tipo_empleo"),
    ("Función laboral", "funcion_laboral"),
    ("Industrias", "industrias"),
    ("Postulantes", "num_postulantes"),
    ("Criterio de búsqueda", "criterio_busqueda"),
    ("Extracción", "fecha_extraccion"),
]

# Secciones largas de la oferta, en el orden en que se muestran.
BODY_SECTIONS = [
    ("Responsabilidades", "responsabilidades"),
    ("Requisitos", "requisitos"),
    ("Descripción", "descripcion"),
]


# ----------------------------------------------------------------------------
# CAPA DE DATOS: LECTURA DE LA BD Y DE LA CARPETA output/
# ----------------------------------------------------------------------------
def load_token_stats(log_file: Path = None) -> dict:
    """
    Lee el historial de `contador_tokens.py` (logs/tokens.jsonl) y devuelve el
    consumo de tokens por identificador de empleo.

    Devuelve: {id_empleo: {"input":..., "output":..., "total":..., "calls":...,
                           "model":..., "when":...}}
    """
    path = log_file or profile_store.get_active_paths()["tokens"]
    stats: dict[str, dict] = {}
    if not path.exists():
        return stats
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            reg = json.loads(line)
            for job in reg.get("jobs", []):
                jid = str(job.get("id") or "")
                if not jid:
                    continue
                cur = stats.setdefault(
                    jid,
                    {"input": 0, "output": 0, "total": 0, "calls": 0,
                     "model": reg.get("model", ""), "when": reg.get("when", "")},
                )
                cur["input"] += job.get("input", 0)
                cur["output"] += job.get("output", 0)
                cur["total"] += job.get("input", 0) + job.get("output", 0)
                cur["calls"] += job.get("calls", 0)
                cur["when"] = reg.get("when", cur["when"])
    except (OSError, json.JSONDecodeError):
        return stats
    return stats


def connect(db_path: Path) -> sqlite3.Connection:
    """Abre la BD en modo lectura (SQLite no tiene modo lectura real, pero
    al menos no creamos tablas ni escribimos nada)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_jobs(db_path: Path) -> list[dict]:
    """Devuelve todas las ofertas como lista de diccionarios."""
    if not Path(db_path).is_file():
        return []
    try:
        with connect(db_path) as conn:
            rows = conn.execute(f'SELECT * FROM "{TABLE}"').fetchall()
    except sqlite3.Error:
        return []
    return [dict(r) for r in rows]


def fetch_job(db_path: Path, job_id: str) -> dict | None:
    """Devuelve una oferta por identificador, o None si no existe."""
    if not Path(db_path).is_file():
        return None
    try:
        with connect(db_path) as conn:
            row = conn.execute(
                f'SELECT * FROM "{TABLE}" WHERE "{COL_ID}" = ?', (job_id,)
            ).fetchone()
    except sqlite3.Error:
        return None
    return dict(row) if row else None


def read_applications(path: Path) -> dict[str, dict]:
    """
    Lee el archivo de postulaciones y devuelve solo las ofertas marcadas.

    Formato actual: {"<id>": {"applied": true, "applied_at": "..."}}.
    También acepta el formato antiguo {"<id>": true}.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}

    result: dict[str, dict] = {}
    for job_id, value in data.items():
        if isinstance(value, dict):
            applied = bool(value.get("applied", value.get("postulado", False)))
            applied_at = str(value.get("applied_at") or value.get("fecha") or "")
        else:
            applied = bool(value)
            applied_at = ""
        if applied:
            result[str(job_id)] = {"applied": True, "applied_at": applied_at}
    return result


def write_applications(path: Path, applications: dict[str, dict]) -> None:
    """Guarda el estado de postulación de forma atómica (temporal + replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(applications, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def scan_output(out_dir: Path) -> dict[str, list[dict]]:
    """
    Escanea la carpeta `output/` y agrupa los CVs por identificador de empleo.

    Se aceptan los nombres que produce agent.py: `cv_<id>_<slug>.md`
    (versión 1) y `cv_<id>_<slug>_vN.md` (versiones siguientes).
    Si el prefijo no viene con `_` (por ejemplo `cv_<id>.md`) también se acepta.

    Devuelve:
        {identificador: [{"file":..., "slug":..., "ext":..., "size":..., "mtime":...,
                          "version":N, "stem":...}, ...]}
    """
    index: dict[str, list[dict]] = {}
    if not out_dir.exists():
        return index

    for path in sorted(out_dir.iterdir()):
        if not path.is_file():
            continue
        m = CV_FILENAME_RE.match(path.name)
        if m:
            job_id = m.group("id")
            slug = m.group("slug")
            ext = m.group("ext").lower()
            version = int(m.group("version") or 1)
        else:
            m2 = re.match(r"^cv_(?P<id>[^.]+)\.(?P<ext>md|docx|txt|html)$", path.name, re.IGNORECASE)
            if not m2:
                continue
            job_id, slug, ext = m2.group("id"), "", m2.group("ext").lower()
            version = 1

        st = path.stat()
        index.setdefault(job_id, []).append(
            {
                "file": path.name,
                "slug": slug.replace("_", " "),
                "ext": ext,
                "size": st.st_size,
                "mtime": st.st_mtime,
                "version": version,
                "stem": path.stem,
            }
        )
    # Orden estable: versión más nueva primero, luego md antes que html.
    ext_rank = {"md": 0, "html": 1, "docx": 2, "txt": 3}
    for files in index.values():
        files.sort(key=lambda c: (-c["version"], c["stem"], ext_rank.get(c["ext"], 9), c["file"]))
    return index


def group_cv_versions(cvs: list[dict]) -> list[dict]:
    """
    Agrupa los archivos de un mismo CV (md/html/etc. con el mismo stem) en
    versiones listas para la UI, de la más nueva a la más antigua.
    """
    groups: dict[str, dict] = {}
    for c in cvs:
        stem = c.get("stem") or Path(c["file"]).stem
        g = groups.get(stem)
        if g is None:
            g = groups[stem] = {
                "stem": stem,
                "version": c.get("version", 1),
                "slug": c.get("slug", ""),
                "files": [],
                "md": None,
                "html": None,
                "mtime": c.get("mtime", 0),
            }
        g["files"].append(c)
        g["version"] = max(g["version"], c.get("version", 1))
        g["mtime"] = max(g["mtime"], c.get("mtime", 0))
        if c.get("slug"):
            g["slug"] = c["slug"]
        if c["ext"] == "md":
            g["md"] = c
        elif c["ext"] == "html":
            g["html"] = c
    result = list(groups.values())
    result.sort(key=lambda g: (-g["version"], g["stem"]))
    for i, g in enumerate(result):
        g["label"] = f"v{g['version']}"
        g["is_latest"] = i == 0
    return result


def build_job_summary(job: dict, cvs: list[dict]) -> dict:
    """Resumen ligero de una oferta para la lista lateral de la UI."""
    versions = group_cv_versions(cvs)
    return {
        "id": job.get(COL_ID) or "",
        "title": job.get(COL_TITLE) or "(sin título)",
        "company": job.get(COL_COMPANY) or "",
        "location": job.get(COL_LOCATION) or "",
        "date": job.get("fecha_creacion") or "",
        "url": job.get("url") or "",
        "has_cv": bool(cvs),
        "cv_count": len(cvs),
        "versions": len(versions),
    }


# ----------------------------------------------------------------------------
# TAREAS EN SEGUNDO PLANO (SCRAPER Y GENERACIÓN DE CV)
# ----------------------------------------------------------------------------
def _run_scraper_task(db_path: Path, limit: int, location: str, keywords: list[str]) -> None:
    cmd = [
        task_python(),
        str(SCRAPER_SCRIPT),
        "--limit", str(limit),
        "--location", location,
        "--keywords", *keywords,
        "--output", str(db_path.with_suffix("")),
        "--db", str(db_path),
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(BASE_DIR),
            env=task_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except Exception as e:
        with SCRAPER_LOCK:
            append_log(SCRAPER_STATE, f"Error al iniciar scraper: {e}")
            SCRAPER_STATE.update(
                running=False, finished_at=now_iso(), error=str(e)
            )
        return

    if proc.stdout is not None:
        for raw in proc.stdout:
            line = raw.rstrip()
            if line:
                with SCRAPER_LOCK:
                    append_log(SCRAPER_STATE, line)

    rc = proc.wait()
    try:
        total_jobs = len(fetch_jobs(db_path))
    except Exception:
        total_jobs = None
    with SCRAPER_LOCK:
        SCRAPER_STATE.update(
            running=False,
            finished_at=now_iso(),
            returncode=rc,
            total_jobs=total_jobs,
        )
        if rc != 0 and not SCRAPER_STATE["error"]:
            SCRAPER_STATE["error"] = f"El scraper terminó con código {rc}"


def _run_cv_task(
    db_path: Path,
    out_dir: Path,
    ids: list[str],
    skipped: list[str],
    profile_paths: dict,
    cv_settings: dict,
) -> None:
    # Archivos .md existentes antes de lanzar el agente, para distinguir qué
    # ofertas obtuvieron realmente una versión nueva (y no contar las previas).
    before_index = scan_output(out_dir)
    before_md = {
        job_id: {c["file"] for c in before_index.get(job_id, []) if c["ext"] == "md"}
        for job_id in ids
    }
    cmd = [
        task_python(),
        str(AGENT_SCRIPT),
        "--db", str(db_path),
        "--table", TABLE,
        "--id-col", COL_ID,
        "--title-col", COL_TITLE,
        "--out", str(out_dir),
        "--profile-dir", str(profile_paths["dir"]),
        "--cv", str(profile_paths["cv_base"]),
        "--formats", "md,html",
        "--max-revisions", "1",
        "--new-version",
        "--provider", str(cv_settings.get("writer_provider") or "gemini"),
        "--model", str(cv_settings.get("writer_model") or "gemini-3.5-flash-lite"),
        "--review-provider", str(cv_settings.get("review_provider") or "anthropic"),
        "--review-model", str(cv_settings.get("review_model") or "claude-haiku-5-5"),
        "--ids", *ids,
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(BASE_DIR),
            env=task_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except Exception as e:
        with CV_LOCK:
            append_log(CV_STATE, f"Error al iniciar generación: {e}")
            CV_STATE.update(
                running=False,
                finished_at=now_iso(),
                error=str(e),
                failed=list(ids),
            )
        return

    if proc.stdout is not None:
        for raw in proc.stdout:
            line = raw.rstrip()
            if line:
                with CV_LOCK:
                    append_log(CV_STATE, line)

    rc = proc.wait()
    cv_index = scan_output(out_dir)
    generated, failed = [], []
    for job_id in ids:
        now_md = {c["file"] for c in cv_index.get(job_id, []) if c["ext"] == "md"}
        if now_md - before_md.get(job_id, set()):
            generated.append(job_id)
        else:
            failed.append(job_id)
    with CV_LOCK:
        CV_STATE.update(
            running=False,
            finished_at=now_iso(),
            returncode=rc,
            generated=generated,
            failed=failed,
            skipped=list(skipped),
        )
        if rc != 0 and not CV_STATE["error"]:
            CV_STATE["error"] = f"El generador de CV terminó con código {rc}"


# ----------------------------------------------------------------------------
# SERVIDOR HTTP
# ----------------------------------------------------------------------------
class JobAppHandler(BaseHTTPRequestHandler):
    """Maneja las peticiones: '/' sirve la UI, '/api/*' los datos."""

    server_version = "JobViewer"
    sys_version = ""

    # Inyectado por main()
    web_dir: Path = WEB_DIR
    db_path: Path = DEFAULT_DB
    out_dir: Path = DEFAULT_OUT
    apps_path: Path = DEFAULT_APPS
    profile: dict = {}
    paths: dict = {}

    def _bind_profile(self):
        """Toma una foto del perfil activo para esta petición."""
        rec = profile_store.get_active()
        p = profile_store.paths_for(rec["id"])
        self.profile = rec
        self.paths = p
        self.db_path = p["db"]
        self.out_dir = p["output"]
        self.apps_path = p["applications"]

    # -- utilidades ---------------------------------------------------------
    def log_message(self, fmt, *args):  # silencia el log por petición en consola
        pass

    def end_headers(self):
        """Cabeceras de seguridad comunes a todas las respuestas."""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self' 'unsafe-inline' data: blob:; "
            "img-src 'self' data: https:; connect-src 'self'; "
            "frame-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'",
        )
        super().end_headers()

    def _post_same_origin(self) -> bool:
        """Rechaza POST cross-site (CSRF) comprobando Sec-Fetch-Site/Origin."""
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site:
            return site in ("same-origin", "none")
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True  # curl u otros clientes que no envían Origin
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").strip().lower()
        try:
            netloc = urlparse(origin).netloc.lower()
        except ValueError:
            return False
        return bool(netloc) and netloc == host

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message, status=400):
        self._send_json({"error": message}, status=status)

    def _read_json(self):
        """Lee y valida un cuerpo JSON; devuelve (payload, mensaje_error)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, "Cuerpo inválido"
        if length <= 0 or length > 1_000_000:
            return None, "Cuerpo inválido"
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "JSON inválido"
        if not isinstance(payload, dict):
            return None, "JSON inválido"
        return payload, None

    def _send_file(self, path: Path, download: bool = False):
        if not path.is_file():
            self._send_error_json("Archivo no encontrado", 404)
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix.lower() in (".md", ".txt"):
            ctype = "text/plain; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if path.suffix.lower() in (".html", ".htm"):
            self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    # -- enrutado -----------------------------------------------------------
    def do_GET(self):
        self._bind_profile()
        parsed = urlparse(self.path)
        route = unquote(parsed.path)
        query = parse_qs(parsed.query)

        try:
            if route == "/" or route == "/index.html":
                return self._send_file(self.web_dir / "index.html")
            if route in ("/perfil", "/perfil/", "/configuracion", "/configuracion/"):
                return self._send_file(self.web_dir / "perfil.html")
            if route == "/api/config":
                return self._api_get_config()
            if route == "/api/perfil":
                return self._api_get_profile()
            if route == "/api/jobs":
                return self._api_jobs(query)
            if route.startswith("/api/job/"):
                return self._api_job(route[len("/api/job/"):])
            if route.startswith("/api/cv/"):
                return self._api_cv(route[len("/api/cv/"):], query)
            if route == "/api/scrape/status":
                return self._send_json(state_snapshot(SCRAPER_STATE, SCRAPER_LOCK))
            if route == "/api/generate-cv/status":
                return self._send_json(state_snapshot(CV_STATE, CV_LOCK))
            if route == "/api/reload":
                return self._send_json({"ok": True, "message": "Recargado"})
            if route == "/health":
                return self._send_json({"ok": True})
        except Exception as e:  # no romper el servidor por un error puntual
            return self._send_error_json(f"Error interno: {e}", 500)

        self._send_error_json("Ruta no encontrada", 404)

    def do_POST(self):
        """Marca postuladas, lanza scraper/generación de CV y gestiona perfiles."""
        self._bind_profile()
        parsed = urlparse(self.path)
        route = unquote(parsed.path)

        if not self._post_same_origin():
            return self._send_error_json("Origen no permitido", 403)

        try:
            if route == "/api/config/perfil-activo":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_set_active_profile(payload)
            if route == "/api/config/perfiles":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_create_profile(payload)
            if route.startswith("/api/config/perfiles/"):
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_profile_action(route[len("/api/config/perfiles/"):], payload)
            if route == "/api/apply":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_apply(payload)
            if route == "/api/scrape":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_scrape(payload)
            if route == "/api/generate-cv":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_generate_cv(payload)
            if route == "/api/perfil/contacto":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_save_contact(payload)
            if route == "/api/perfil/cv-base":
                payload, err = self._read_json()
                if err:
                    return self._send_error_json(err, 400)
                return self._api_save_cv_base(payload)
        except Exception as e:
            return self._send_error_json(f"Error interno: {e}", 500)

        self._send_error_json("Ruta no encontrada", 404)

    # -- endpoints ----------------------------------------------------------
    def _api_get_config(self):
        """GET /api/config -> perfil activo, lista de perfiles y settings."""
        return self._send_json(profile_store.public_state())

    def _api_set_active_profile(self, payload: dict):
        """POST /api/config/perfil-activo {"id": "..."} -> cambia el perfil global."""
        if tasks_running():
            return self._send_error_json(
                "Hay una búsqueda o generación de CV en curso; espera a que termine para cambiar de perfil.",
                409,
            )
        pid = str(payload.get("id") or "").strip()
        try:
            profile_store.set_active(pid)
        except ValueError as e:
            return self._send_error_json(str(e), 400)
        return self._send_json({"ok": True, **profile_store.public_state()})

    def _api_create_profile(self, payload: dict):
        """POST /api/config/perfiles -> crea un perfil (vacío o duplicado)."""
        if tasks_running():
            return self._send_error_json(
                "Hay una búsqueda o generación de CV en curso; espera antes de crear perfiles.",
                409,
            )
        nombre = str(payload.get("nombre") or "").strip()
        duplicar_de = payload.get("duplicar_de") or None
        copiar_datos = bool(payload.get("copiar_datos"))
        activar = bool(payload.get("activar", True))
        try:
            rec = profile_store.create_profile(
                nombre, duplicate_from=duplicar_de, copy_data=copiar_datos
            )
            if activar:
                profile_store.set_active(rec["id"])
        except ValueError as e:
            return self._send_error_json(str(e), 400)
        return self._send_json(
            {"ok": True, "perfil": rec, **profile_store.public_state()}, status=201
        )

    def _api_profile_action(self, rest: str, payload: dict):
        """POST /api/config/perfiles/<id>[/renombrar|/duplicar|/eliminar]."""
        if tasks_running():
            return self._send_error_json(
                "Hay una búsqueda o generación de CV en curso; espera antes de modificar perfiles.",
                409,
            )
        parts = rest.strip("/").split("/", 1)
        pid = parts[0] if parts else ""
        action = parts[1] if len(parts) > 1 else ""
        if not pid:
            return self._send_error_json("Falta el id del perfil", 400)
        try:
            if action == "renombrar":
                rec = profile_store.update_profile(pid, {"nombre": payload.get("nombre")})
                return self._send_json({"ok": True, "perfil": rec, **profile_store.public_state()})
            if action == "duplicar":
                rec = profile_store.duplicate_profile(
                    pid,
                    payload.get("nombre"),
                    copy_data=bool(payload.get("copiar_datos")),
                )
                if payload.get("activar"):
                    profile_store.set_active(rec["id"])
                return self._send_json(
                    {"ok": True, "perfil": rec, **profile_store.public_state()},
                    status=201,
                )
            if action == "eliminar":
                result = profile_store.delete_profile(pid)
                return self._send_json({"ok": True, **result, **profile_store.public_state()})
            if action == "":
                profile_store.update_profile(pid, payload)
                return self._send_json({"ok": True, **profile_store.public_state()})
        except ValueError as e:
            return self._send_error_json(str(e), 400)
        return self._send_error_json("Acción de perfil no encontrada", 404)

    def _api_get_profile(self):
        """GET /api/perfil -> contacto resuelto (app -> secreto) y CV base."""
        prof_dir = self.paths["dir"]
        with PROFILE_LOCK:
            contact, sources = perfil_store.resolve_contact(prof_dir, with_sources=True)
            cv_text = perfil_store.read_cv_base(prof_dir)
        warnings = re.findall(r"\[CONFIRMAR[^\]]*\]", cv_text)
        return self._send_json({
            "contact": contact,
            "sources": sources,
            "fields": list(perfil_store.CONTACT_FIELDS),
            "cv_base": cv_text,
            "confirm_warnings": warnings,
            "perfil": {"id": self.profile.get("id"), "nombre": self.profile.get("nombre")},
        })

    def _api_save_contact(self, payload: dict):
        """POST /api/perfil/contacto -> guarda contacto.app.json (ignorado por Git)."""
        raw = payload.get("contact") if isinstance(payload.get("contact"), dict) else payload
        updates: dict[str, str] = {}
        for field in perfil_store.CONTACT_FIELDS:
            if field not in raw:
                continue
            value = raw.get(field)
            if isinstance(value, (dict, list)):
                return self._send_error_json(f"Valor inválido para '{field}'", 400)
            text = "" if value is None else str(value).strip()
            if len(text) > 500:
                return self._send_error_json(f"El campo '{field}' es demasiado largo", 400)
            updates[field] = text
        if not updates:
            return self._send_error_json("No se recibieron campos de contacto", 400)

        prof_dir = self.paths["dir"]
        with PROFILE_LOCK:
            perfil_store.write_app_contact(prof_dir, updates)
            contact, sources = perfil_store.resolve_contact(prof_dir, with_sources=True)
        return self._send_json({
            "ok": True,
            "contact": contact,
            "sources": sources,
            "message": "Datos de contacto guardados.",
        })

    def _api_save_cv_base(self, payload: dict):
        """POST /api/perfil/cv-base -> guarda cv_base.md."""
        text = payload.get("cv_base")
        if not isinstance(text, str):
            return self._send_error_json("Falta el contenido del CV base", 400)
        if not text.strip():
            return self._send_error_json("El CV base no puede estar vacío", 400)
        if len(text) > 500_000:
            return self._send_error_json("El CV base es demasiado largo", 400)

        prof_dir = self.paths["dir"]
        with PROFILE_LOCK:
            perfil_store.write_cv_base(prof_dir, text)
        warnings = re.findall(r"\[CONFIRMAR[^\]]*\]", text)
        return self._send_json({
            "ok": True,
            "confirm_warnings": warnings,
            "message": "CV base guardado.",
        })

    def _api_jobs(self, query: dict):
        """GET /api/jobs?q=texto&only_cv=1&sort=fecha_desc -> lista de ofertas."""
        jobs = fetch_jobs(self.db_path)
        cv_index = scan_output(self.out_dir)
        token_stats = load_token_stats(self.paths["tokens"])
        applications = read_applications(self.apps_path)

        q = (query.get("q", [""])[0] or "").strip().lower()
        only_cv = query.get("only_cv", ["0"])[0] in ("1", "true", "yes")
        sort = (query.get("sort", ["fecha_desc"])[0] or "fecha_desc").strip().lower()

        summaries = []
        for job in jobs:
            job_id = str(job.get(COL_ID) or "")
            cvs = cv_index.get(job_id, [])
            if only_cv and not cvs:
                continue
            s = build_job_summary(job, cvs)
            tok = token_stats.get(job_id)
            s["tokens"] = tok["total"] if tok else 0
            application = applications.get(job_id)
            s["applied"] = bool(application)
            s["applied_at"] = (application or {}).get("applied_at", "")
            if q:
                haystack = " ".join(
                    str(s.get(k) or "") for k in ("id", "title", "company", "location")
                ).lower()
                if q not in haystack:
                    continue
            summaries.append(s)

        if sort == "fecha_asc":
            # Más antiguas primero; las ofertas sin fecha quedan al final.
            summaries.sort(
                key=lambda s: (not bool(s.get("date")), s.get("date") or "", s.get("id") or "")
            )
        else:
            # "fecha_desc" (por defecto): más recientes primero.
            summaries.sort(
                key=lambda s: (bool(s.get("date")), s.get("date") or "", s.get("id") or ""),
                reverse=True,
            )

        return self._send_json(
            {
                "jobs": summaries,
                "stats": {
                    "total": len(jobs),
                    "con_cv": sum(1 for j in jobs if cv_index.get(str(j.get(COL_ID) or ""))),
                    "sin_cv": sum(1 for j in jobs if not cv_index.get(str(j.get(COL_ID) or ""))),
                    "archivos_cv": sum(len(v) for v in cv_index.values()),
                    "tokens_total": sum(t.get("total", 0) for t in token_stats.values()),
                    "postuladas": sum(
                        1 for j in jobs
                        if applications.get(str(j.get(COL_ID) or ""))
                    ),
                },
            }
        )

    def _api_apply(self, payload: dict):
        """POST /api/apply {"id": "...", "applied": true|false}."""
        job_id = str(payload.get("id") or "").strip()
        if not job_id:
            return self._send_error_json("Falta el id de la oferta", 400)
        if not fetch_job(self.db_path, job_id):
            return self._send_error_json(f"No existe la oferta con id {job_id}", 404)

        applied = payload.get("applied")
        if isinstance(applied, str):
            applied = applied.strip().lower() in ("1", "true", "yes", "si", "sí", "on")
        else:
            applied = bool(applied)

        with APPLICATIONS_LOCK:
            applications = read_applications(self.apps_path)
            if applied:
                record = {
                    "applied": True,
                    "applied_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                applications[job_id] = record
            else:
                record = None
                applications.pop(job_id, None)
            write_applications(self.apps_path, applications)

        return self._send_json(
            {
                "ok": True,
                "id": job_id,
                "applied": applied,
                "applied_at": (record or {}).get("applied_at", ""),
            }
        )

    def _api_scrape(self, payload: dict):
        """POST /api/scrape {"limit": N} -> lanza el scraper en segundo plano."""
        bus = self.profile.get("busqueda") or {}
        default_limit = int(bus.get("limit") or profile_store.DEFAULT_SEARCH_LIMIT)
        raw = payload.get("limit", default_limit)
        max_limit = profile_store.MAX_SEARCH_LIMIT
        if isinstance(raw, bool):
            return self._send_error_json(f"La cantidad debe ser un entero entre 1 y {max_limit}", 400)
        if isinstance(raw, float):
            if not raw.is_integer():
                return self._send_error_json(f"La cantidad debe ser un entero entre 1 y {max_limit}", 400)
            raw = int(raw)
        try:
            limit = int(raw)
        except (TypeError, ValueError):
            return self._send_error_json(f"La cantidad debe ser un entero entre 1 y {max_limit}", 400)
        if limit < 1 or limit > max_limit:
            return self._send_error_json(f"La cantidad debe ser un entero entre 1 y {max_limit}", 400)

        if not SCRAPER_SCRIPT.is_file():
            return self._send_error_json("No se encontró linkedin_scraper.py", 500)

        location = str(bus.get("location") or profile_store.DEFAULT_LOCATION)
        keywords = [str(k) for k in (bus.get("keywords") or profile_store.DEFAULT_KEYWORDS)]

        try:
            total_jobs = len(fetch_jobs(self.db_path))
        except Exception:
            total_jobs = None

        with SCRAPER_LOCK:
            if SCRAPER_STATE["running"]:
                return self._send_error_json("Ya hay una búsqueda en curso", 409)
            SCRAPER_STATE.update(
                running=True,
                limit=limit,
                started_at=now_iso(),
                finished_at="",
                returncode=None,
                error="",
                log=[f"Ejecutando scraper (cantidad={limit})..."],
                total_jobs=total_jobs,
            )

        threading.Thread(
            target=_run_scraper_task,
            args=(self.db_path, limit, location, keywords),
            daemon=True,
        ).start()
        return self._send_json(
            {"ok": True, "status": state_snapshot(SCRAPER_STATE, SCRAPER_LOCK)},
            status=202,
        )

    def _api_generate_cv(self, payload: dict):
        """POST /api/generate-cv {"ids": [...]} -> genera CV de las ofertas seleccionadas."""
        raw_ids = payload.get("ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            return self._send_error_json("Selecciona al menos una oferta", 400)

        ids: list[str] = []
        seen: set[str] = set()
        for value in raw_ids:
            job_id = str(value).strip()
            if job_id and job_id not in seen:
                seen.add(job_id)
                ids.append(job_id)
        if not ids:
            return self._send_error_json("Selecciona al menos una oferta", 400)

        missing_jobs = [job_id for job_id in ids if not fetch_job(self.db_path, job_id)]
        if missing_jobs:
            return self._send_error_json(
                f"No existe(n) la(s) oferta(s): {', '.join(missing_jobs)}", 400
            )

        if not AGENT_SCRIPT.is_file():
            return self._send_error_json("No se encontró agent.py", 500)
        if not self.paths["cv_base"].is_file():
            return self._send_error_json("No se encontró cv_base.md en el perfil activo", 500)

        # Cada generación guarda una versión nueva si la oferta ya tenía CV.
        pending = list(ids)
        skipped: list[str] = []
        profile_paths = dict(self.paths)
        cv_settings = dict(self.profile.get("cv") or {})

        with CV_LOCK:
            if CV_STATE["running"]:
                return self._send_error_json("Ya hay una generación de CV en curso", 409)
            CV_STATE.update(
                running=True,
                ids=pending,
                skipped=skipped,
                generated=[],
                failed=[],
                started_at=now_iso(),
                finished_at="",
                returncode=None,
                error="",
                log=[f"Generando CV para {len(pending)} oferta(s)..."],
            )

        threading.Thread(
            target=_run_cv_task,
            args=(self.db_path, self.out_dir, pending, skipped, profile_paths, cv_settings),
            daemon=True,
        ).start()
        message = f"Generando CV para {len(pending)} oferta(s)."
        message += " Si ya tenían CV, se guardará una versión nueva."
        return self._send_json(
            {
                "ok": True,
                "message": message,
                "status": state_snapshot(CV_STATE, CV_LOCK),
            },
            status=202,
        )

    def _api_job(self, job_id: str):
        """GET /api/job/<id> -> oferta completa + lista de CVs generados."""
        job = fetch_job(self.db_path, job_id)
        if not job:
            return self._send_error_json(f"No existe la oferta con id {job_id}", 404)

        cv_index = scan_output(self.out_dir)
        cvs = cv_index.get(job_id, [])
        versions = group_cv_versions(cvs)
        applications = read_applications(self.apps_path)
        application = applications.get(job_id)

        meta = [{"label": label, "value": job.get(col)} for label, col in META_FIELDS]
        meta = [m for m in meta if m["value"] not in (None, "", [])]

        sections = [
            {"label": label, "value": job.get(col)}
            for label, col in BODY_SECTIONS
            if job.get(col) not in (None, "", [])
        ]

        token_stats = load_token_stats(self.paths["tokens"])
        job_tokens = token_stats.get(str(job.get(COL_ID) or ""), None)

        return self._send_json(
            {
                "job": job,
                "id": job.get(COL_ID),
                "title": job.get(COL_TITLE) or "(sin título)",
                "company": job.get(COL_COMPANY) or "",
                "url": job.get("url") or "",
                "meta": meta,
                "sections": sections,
                "cvs": cvs,
                "versions": versions,
                "tokens": job_tokens,
                "applied": bool(application),
                "applied_at": (application or {}).get("applied_at", ""),
                "can_pdf": weasyprint_available(),
                "renderer": "render.py" if cv_render is not None else "md2html",
            }
        )

    def _api_cv(self, rest: str, query: dict):
        """
        GET /api/cv/<id>                     -> contenido del CV (texto crudo)
        GET /api/cv/<id>?file=xxx            -> contenido de un archivo concreto
        GET /api/cv/<id>/<file>?view=html    -> el CV como documento HTML (imprimible)
        GET /api/cv/<id>/<file>?view=pdf     -> el CV como PDF (si hay WeasyPrint)
        GET /api/cv/<id>/<file>?view=html&download=1 -> descarga el .html
        GET /api/cv/<id>/<file>?download=1   -> descarga el archivo original
        """
        job_id, _, filename = rest.partition("/")
        cv_index = scan_output(self.out_dir)
        cvs = cv_index.get(job_id, [])
        if not cvs:
            return self._send_error_json(f"No hay CV generado para el id {job_id}", 404)

        if filename:
            target = next((c for c in cvs if c["file"] == filename), None)
            if not target:
                return self._send_error_json("Ese CV no pertenece a esta oferta", 404)
        else:
            # Por defecto, la versión más nueva disponible (preferentemente .md).
            target = next((c for c in cvs if c["ext"] == "md"), cvs[0])

        # Seguridad: el archivo debe estar dentro de la carpeta output/
        path = (self.out_dir / target["file"]).resolve()
        if self.out_dir.resolve() not in path.parents:
            return self._send_error_json("Ruta no permitida", 403)

        want_download = query.get("download", ["0"])[0] in ("1", "true", "yes")
        view = query.get("view", [""])[0].lower()

        # --- Vista HTML o PDF ------------------------------------------------
        if view in ("html", "htm", "pdf"):
            # Si el archivo ya es un documento HTML y se pide PDF:
            if path.suffix.lower() in (".html", ".htm") and view == "pdf":
                doc = path.read_text(encoding="utf-8", errors="replace")
                pdf = self._html_to_pdf(doc)
                if pdf is None:
                    return self._send_error_json(
                        "No se puede generar PDF: fallo al procesar con WeasyPrint.",
                        501,
                    )
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf)))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{self._pdf_filename(job_id, target)}"',
                )
                self.end_headers()
                self.wfile.write(pdf)
                return

            # Si el archivo ya es un documento HTML y se pide HTML, se sirve tal cual:
            if path.suffix.lower() in (".html", ".htm"):
                data = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                if want_download:
                    self.send_header(
                        "Content-Disposition", f'attachment; filename="{path.name}"'
                    )
                self.end_headers()
                self.wfile.write(data)
                return

            doc = self._cv_to_html_doc(path, target, job_id)
            if doc is None:
                return self._send_error_json("No se pudo convertir a HTML", 500)

            # --- PDF (requiere WeasyPrint) ---
            if view == "pdf":
                pdf = self._html_to_pdf(doc)
                if pdf is None:
                    return self._send_error_json(
                        "No se puede generar PDF: falta WeasyPrint "
                        "(pip install weasyprint). Usa 'Abrir HTML' -> Imprimir -> Guardar como PDF.",
                        501,
                    )
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf)))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{self._pdf_filename(job_id, target)}"',
                )
                self.end_headers()
                self.wfile.write(pdf)
                return

            data = doc.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if want_download:
                self.send_header(
                    "Content-Disposition", f'attachment; filename="{path.stem}.html"'
                )
            self.end_headers()
            self.wfile.write(data)
            return

        if want_download:
            return self._send_file(path, download=True)

        if path.suffix.lower() == ".docx":
            return self._send_file(path, download=True)

        return self._send_file(path)

    # -- helpers para la vista HTML -----------------------------------------
    def _cv_to_html_doc(self, path: Path, target: dict, job_id: str) -> str | None:
        """
        Devuelve el documento HTML completo del CV.

        Prioridad:
          1. `render.py` (el diseño del proyecto) para los .md
          2. `md2html` (propio, sin dependencias) para .md y .docx
        """
        ext = path.suffix.lower()
        try:
            if ext == ".docx":
                body = md2html.docx_to_html(path)
                return md2html.render_document(
                    body,
                    title=self._cv_title(target),
                    subtitle=self._cv_subtitle(job_id),
                    meta=target["file"],
                    include_toolbar=True,
                )

            text = path.read_text(encoding="utf-8", errors="replace")

            # 1. render.py: diseño oficial del proyecto (Markdown -> HTML con estilos).
            if cv_render is not None:
                try:
                    return cv_render.md_to_html(text, title=self._cv_title(target))
                except Exception:
                    pass  # si falla, se usa el conversor propio

            # 2. md2html: conversor propio, sin dependencias externas.
            body = md2html.markdown_to_html(text)
            return md2html.render_document(
                body,
                title=self._cv_title(target),
                subtitle=self._cv_subtitle(job_id),
                meta=target["file"],
                include_toolbar=True,
            )
        except Exception:
            return None

    def _html_to_pdf(self, html: str) -> bytes | None:
        """Convierte el HTML del CV a PDF con WeasyPrint (si está disponible)."""
        try:
            from weasyprint import HTML
        except Exception:
            return None
        try:
            doc = HTML(string=html).render()
            pdf_bytes = doc.write_pdf()
            return pdf_bytes if isinstance(pdf_bytes, bytes) else bytes(pdf_bytes)
        except Exception:
            return None

    def _pdf_filename(self, job_id: str, target: dict | None = None) -> str:
        """Nombre de descarga del PDF: cargo-empresa.pdf (con -vN si es versión > 1)."""
        job = fetch_job(self.db_path, job_id)
        if not job:
            base = f"cv_{job_id}.pdf"
        else:
            base = cv_pdf_filename(
                job.get(COL_TITLE) or f"cv_{job_id}",
                job.get(COL_COMPANY) or "",
                fallback=f"cv_{job_id}",
            )
        version = int((target or {}).get("version") or 1)
        if version > 1:
            stem = base[:-4] if base.lower().endswith(".pdf") else base
            base = f"{stem}-v{version}.pdf"
        return base

    def _cv_title(self, target: dict) -> str:
        """Título del documento HTML: el slug del nombre del archivo, limpio."""
        slug = (target.get("slug") or "").strip()
        title = slug or target.get("file", "CV")
        version = int(target.get("version") or 1)
        return f"{title} · v{version}" if version > 1 else title

    def _cv_subtitle(self, job_id: str) -> str:
        """Subtítulo del documento HTML: la empresa de la oferta."""
        job = fetch_job(self.db_path, job_id)
        if not job:
            return ""
        parts = [p for p in (job.get(COL_COMPANY), job.get(COL_TITLE)) if p]
        return " — ".join(parts)


# ----------------------------------------------------------------------------
# PROGRAMA PRINCIPAL
# ----------------------------------------------------------------------------
def port_is_free(host: str, port: int) -> bool:
    """True si se puede abrir un socket en (host, port)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(host: str, port: int, max_try: int = 20) -> int:
    """
    Devuelve un puerto libre.

    - Si el puerto pedido está libre, lo usa tal cual.
    - Si está ocupado, busca el siguiente disponible (port, port+1, ...)
      para no tener que pelear con el error 'Address already in use'.
    """
    if port == 0 or port_is_free(host, port):
        return port
    for candidate in range(port + 1, port + max_try + 1):
        if port_is_free(host, candidate):
            return candidate
    sys.exit(
        f"No hay puertos libres entre {port} y {port + max_try}. "
        "Prueba con otro: --port 9000"
    )


def main():
    p = argparse.ArgumentParser(description="App web para revisar ofertas vs CVs generados.")
    # Opciones heredadas: se aceptan por compatibilidad, pero los datos ahora
    # se resuelven por perfil (ver perfiles/perfiles.json).
    p.add_argument("--db", default="", help=argparse.SUPPRESS)
    p.add_argument("--output", default="", help=argparse.SUPPRESS)
    p.add_argument("--applications", default="", help=argparse.SUPPRESS)
    p.add_argument("--host", default="127.0.0.1", help="Host (usa 0.0.0.0 para exponer en la red local).")
    p.add_argument("--port", type=int, default=8000,
                   help="Puerto HTTP. Si está ocupado se usa el siguiente libre. Usa 0 para que el "
                        "sistema elija uno cualquiera.")
    p.add_argument("--open", action="store_true", help="Abre el navegador automáticamente.")
    args = p.parse_args()

    # Carga las claves del .env de job_agent_nuevo (con prioridad) para que las
    # tareas lanzadas desde la app (scraper y agente) usen estas API keys.
    load_env_file(BASE_DIR / ".env")

    # Perfiles: la primera vez migra los datos sueltos de la raíz a perfiles/<id>/
    # o crea un perfil vacío si no hay datos.
    profile_store.ensure_profiles()
    active = profile_store.get_active()
    paths = profile_store.paths_for(active["id"])
    paths["output"].mkdir(parents=True, exist_ok=True)
    paths["logs"].mkdir(parents=True, exist_ok=True)
    if not paths["db"].is_file():
        profile_store.init_empty_db(paths["db"])

    if args.db or args.output or args.applications:
        print("Aviso: --db/--output/--applications se ignoran; los datos vienen del perfil activo.")

    JobAppHandler.web_dir = WEB_DIR

    jobs = fetch_jobs(paths["db"])
    cvs = scan_output(paths["output"])
    print(f"Perfil activo : {active['nombre']} ({active['id']})")
    print(f"Base de datos : {paths['db']}  ({len(jobs)} ofertas)")
    print(f"CVs generados : {paths['output']}  ({sum(len(v) for v in cvs.values())} archivos, "
          f"{len(cvs)} ofertas con CV)")
    print(f"Postulaciones : {paths['applications']}  ({len(read_applications(paths['applications']))} marcadas)")

    # Puerto: si el pedido está ocupado, se avisa y se toma el siguiente libre.
    port = pick_port(args.host, args.port)
    if port != args.port and port != 0:
        print(f"\n⚠ El puerto {args.port} está ocupado; se usará el {port}.")

    try:
        server = ThreadingHTTPServer((args.host, port), JobAppHandler)
    except OSError as e:
        sys.exit(f"No se pudo abrir el puerto {port}: {e}\nPrueba con: --port {port + 1}")

    url = f"http://{args.host}:{port}/"
    print(f"\nApp corriendo en {url}  (Ctrl+C para salir)\n")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando...")
        server.shutdown()


if __name__ == "__main__":
    main()
