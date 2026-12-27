#!/usr/bin/env python3
"""
Perfiles de usuario para job_agent_nuevo.

Cada perfil es una carpeta bajo `perfiles/<id>/` con su propio CV base,
contacto, base de empleos, postulaciones, CVs generados y logs.

El índice `perfiles/perfiles.json` guarda:
    {
      "activo": "<id>",
      "perfiles": [
        {
          "id": "...", "nombre": "...", "creado": "...",
          "busqueda": {"location": "...", "keywords": [...], "limit": 5},
          "cv": {"writer_provider": "...", "writer_model": "...",
                 "review_provider": "...", "review_model": "..."}
        }
      ]
    }

Sin autenticación: el perfil activo es único y global para la app.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROFILES_DIR = BASE_DIR / "perfiles"
INDEX_FILE = PROFILES_DIR / "perfiles.json"
_LOCK = threading.RLock()

PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

DEFAULT_LOCATION = "Santiago, Chile"
DEFAULT_KEYWORDS = [
    "Ingeniero de Mejora Continua",
    "Ingeniero de Proceso",
    "Excelencia Operacional",
]
DEFAULT_SEARCH_LIMIT = 5
MAX_SEARCH_LIMIT = 100

WRITER_PROVIDERS = (
    "openrouter", "groq", "gemini", "mistral", "anthropic", "claude", "ollama",
)
REVIEW_PROVIDERS = WRITER_PROVIDERS + ("same",)
DEFAULT_CV_SETTINGS = {
    "writer_provider": "gemini",
    "writer_model": "gemini-3.5-flash-lite",
    "review_provider": "anthropic",
    "review_model": "claude-haiku-5-5",
}

LEGACY_DATA_ENTRIES = (
    "cv_base.md",
    "contacto.app.json",
    "contacto.secret.json",
    "empleos_santiago.db",
    "empleos_santiago.db-wal",
    "empleos_santiago.db-shm",
    "empleos_santiago.csv",
    "empleos_santiago.json",
    "postulaciones.json",
    "output",
)

NEW_PROFILE_CV_TEMPLATE = """Perfil Profesional
Ingeniero [Civil Industrial / Industrial] con [X] años de experiencia en gestión de operaciones, excelencia operacional y mejora continua en el sector [minería / retail / manufactura / logística / servicios]. Especializado en Lean Manufacturing, Six Sigma, optimización de procesos y gestión por indicadores (KPI). Experiencia liderando proyectos que lograron [reducción de costos del X%, aumento de productividad del X%, disminución de tiempos de ciclo del X%]. Actualmente cursando Magíster en Ingeniería Industrial en [Universidad]. Busco aportar en [tipo de cargo: Ingeniero de Excelencia Operacional / Ingeniero de Operaciones / Analista de Mejora Continua].
Competencias Clave
Lean Manufacturing | Six Sigma | Mejora Continua (Kaizen) | Gestión de Operaciones | Optimización de Procesos | Value Stream Mapping (VSM) | 5S | TPM | OEE | Análisis de Causa Raíz | DMAIC | Gestión de Proyectos | Gestión de KPI | Control Estadístico de Procesos (SPC) | Gestión de Cadena de Suministro | Reducción de Costos | Estandarización de Procesos
Experiencia Profesional
[Cargo: Ingeniero de Excelencia Operacional]
[Nombre de la Empresa] | [Ciudad, País] | [Mes Año] – Presente
• Lideré [N] proyectos de mejora continua utilizando metodología DMAIC y Lean, logrando una reducción de costos operacionales de [X]% (USD [monto]) en [período].
• Diseñé e implementé tableros de control con [Power BI / Excel / Tableau] para monitorear [OEE, productividad, cumplimiento de plan, tiempos de ciclo], mejorando la toma de decisiones del equipo de [N] personas.
• Mapeé y rediseñé procesos mediante Value Stream Mapping, eliminando [X] actividades sin valor agregado y reduciendo el lead time en [X]%.
• Estandaricé [N] procesos críticos mediante procedimientos operativos (SOP) y capacitación a [N] operadores y supervisores.
• Facilité talleres Kaizen y análisis de causa raíz (5 Porqués, Ishikawa, Pareto) con equipos multidisciplinarios, disminuyendo [defectos / reprocesos / paradas] en [X]%.
[Cargo: Ingeniero de Operaciones / Analista de Procesos]
[Nombre de la Empresa] | [Ciudad, País] | [Mes Año] – [Mes Año]
• Gestioné las operaciones diarias de [área / planta / centro de distribución] con [N] colaboradores a cargo, cumpliendo [X]% del plan de producción / despacho.
• Analicé datos operacionales con [Excel avanzado / SQL / Python] para identificar cuellos de botella, aumentando la productividad en [X]%.
• Implementé metodología 5S en [N] áreas, mejorando indicadores de orden, seguridad y eficiencia en [X]%.
• Coordiné con áreas de Mantenimiento, Calidad, Logística y Seguridad para asegurar la continuidad operacional y el cumplimiento de KPI.
[Cargo: Practicante / Ingeniero Junior]
[Nombre de la Empresa] | [Ciudad, País] | [Mes Año] – [Mes Año]
• Apoyé la medición de tiempos y movimientos y la elaboración de [estudios de capacidad / balanceo de línea], contribuyendo a una mejora de [X]% en [indicador].
• Elaboré reportes semanales de desempeño operacional para gerencia con análisis de desviaciones y plan de acción.
Educación
Magíster en Ingeniería Industrial (en curso)
[Universidad] | [Ciudad, País] | [Año inicio] – [Año estimado de término]
• Cursos relevantes: [Optimización y Simulación de Procesos / Gestión de Operaciones / Gestión de la Cadena de Suministro / Analítica de Datos / Gestión de Proyectos].
• Tema de tesis (opcional): [título o área de investigación].
Ingeniería Civil Industrial / Ingeniería Industrial
[Universidad] | [Ciudad, País] | [Año inicio] – [Año término]
• [Distinción, promedio destacado o mención, si aplica.]
Certificaciones
• Lean Six Sigma Green Belt / Black Belt – [Institución], [Año]
• Project Management Professional (PMP) o Certified Associate in Project Management (CAPM) – PMI, [Año] (si aplica)
• [Otra certificación: Lean Manufacturing, TPM, ISO 9001, Scrum, etc.] – [Institución], [Año]
Herramientas y Habilidades Técnicas
• Software y análisis de datos: Microsoft Excel (tablas dinámicas, macros), Power BI, SQL, Python, Minitab
• Sistemas y gestión: SAP, ERP, WMS, MES
• Metodologías: Lean, Six Sigma, DMAIC, Kaizen, 5S, TPM, SMED, Gestión Visual, A3
• Modelación y simulación: [Arena / FlexSim / AnyLogic / Solver], si aplica
Idiomas
• Español: nativo
• Inglés: [básico / intermedio / avanzado / certificación TOEFL, IELTS, etc.]
Guía de uso (eliminar esta sección antes de enviar)
Reglas para pasar los filtros ATS
• Mantén una sola columna, sin tablas, cuadros de texto, íconos, gráficos ni fotos. Los ATS suelen leerlos mal.
• Usa títulos de sección estándar (Experiencia Profesional, Educación, Competencias Clave) tal como están aquí.
• Usa fuentes simples (Arial, Calibri, Times New Roman) de 10 a 12 pt. Guarda en .docx o PDF con texto seleccionable, no como imagen.
• No pongas información importante en encabezados o pies de página.
• Escribe las fechas de forma consistente (Mes Año – Mes Año).
Cómo adaptarlo a cada oferta
• Copia las palabras clave exactas de la oferta (por ejemplo “OEE”, “Lean”, “S&OP”, “gestión de indicadores”) en Perfil, Competencias y Experiencia, siempre que sean verdad en tu caso.
• Incluye tanto el término completo como la sigla la primera vez (Value Stream Mapping (VSM), Overall Equipment Effectiveness (OEE)).
• Adapta el título bajo tu nombre al cargo al que postulas.
Cómo redactar cada logro
• Fórmula: verbo de acción + qué hiciste + herramienta o método + resultado cuantificado.
• Ejemplo: “Reduje el tiempo de ciclo en 18% aplicando SMED en la línea de envasado, equivalente a USD 120.000 anuales de ahorro.”
• Si no tienes cifras exactas, usa estimaciones razonables (porcentajes, volumen, tamaño del equipo, número de procesos).
Sobre tu magíster en curso
• Indica siempre “(en curso)” y el año estimado de término. Los ATS reconocen el grado y los reclutadores valoran que sigas formándote.
• Menciona proyectos o cursos del magíster que se relacionen con el cargo.
Largo recomendado
• 1 página si tienes menos de 5 años de experiencia, máximo 2 páginas si tienes más.
"""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return data


def _atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _slugify_id(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    raw = re.sub(r"[^a-zA-Z0-9]+", "-", raw).strip("-").lower()
    raw = raw[:40].strip("-")
    return raw or "perfil"


def _unique_id(base: str, taken: set[str]) -> str:
    base = _slugify_id(base)
    if base and base not in taken:
        return base
    for n in range(2, 1000):
        suffix = f"-{n}"
        candidate = (base[: 40 - len(suffix)].rstrip("-") + suffix).strip("-")
        if candidate and candidate not in taken:
            return candidate
    raise ValueError("No se pudo generar un identificador de perfil único")


def validate_profile_id(pid: str) -> str:
    pid = str(pid or "").strip()
    if not PROFILE_ID_RE.match(pid):
        raise ValueError("Identificador de perfil inválido")
    return pid


def profile_dir(pid: str) -> Path:
    pid = validate_profile_id(pid)
    path = (PROFILES_DIR / pid).resolve()
    if path.parent != PROFILES_DIR.resolve():
        raise ValueError("Ruta de perfil no permitida")
    return path


def paths_for(pid: str) -> dict[str, Path]:
    """Rutas de datos del perfil indicado."""
    d = profile_dir(pid)
    return {
        "dir": d,
        "db": d / "empleos_santiago.db",
        "output": d / "output",
        "cv_base": d / "cv_base.md",
        "contact_app": d / "contacto.app.json",
        "contact_secret": d / "contacto.secret.json",
        "applications": d / "postulaciones.json",
        "csv": d / "empleos_santiago.csv",
        "json": d / "empleos_santiago.json",
        "logs": d / "logs",
        "tokens": d / "logs" / "tokens.jsonl",
    }


def init_empty_db(db_path: Path) -> None:
    """Crea la base SQLite de un perfil nuevo con el esquema de empleos."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS empleos (
                identificador TEXT PRIMARY KEY,
                empleo TEXT NOT NULL,
                empresa TEXT,
                ubicacion TEXT,
                url TEXT,
                fecha_creacion TEXT,
                fecha_publicacion_texto TEXT,
                nivel_experiencia TEXT,
                tipo_empleo TEXT,
                funcion_laboral TEXT,
                industrias TEXT,
                num_postulantes TEXT,
                criterio_busqueda TEXT,
                fecha_extraccion TEXT,
                responsabilidades TEXT,
                requisitos TEXT,
                descripcion TEXT
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def _default_record(pid: str, nombre: str) -> dict:
    return {
        "id": pid,
        "nombre": nombre.strip(),
        "creado": _now_iso(),
        "busqueda": {
            "location": DEFAULT_LOCATION,
            "keywords": list(DEFAULT_KEYWORDS),
            "limit": DEFAULT_SEARCH_LIMIT,
        },
        "cv": dict(DEFAULT_CV_SETTINGS),
    }


def _normalize_record(rec: dict, pid: str) -> dict:
    """Completa campos faltantes de un registro del índice."""
    out = _default_record(pid, str(rec.get("nombre") or pid))
    out["creado"] = str(rec.get("creado") or out["creado"])
    bus = rec.get("busqueda") if isinstance(rec.get("busqueda"), dict) else {}
    if isinstance(bus.get("location"), str) and bus["location"].strip():
        out["busqueda"]["location"] = bus["location"].strip()
    if isinstance(bus.get("keywords"), list):
        kws = [str(k).strip() for k in bus["keywords"] if str(k).strip()]
        if kws:
            out["busqueda"]["keywords"] = kws[:20]
    try:
        lim = int(bus.get("limit", out["busqueda"]["limit"]))
        if 1 <= lim <= MAX_SEARCH_LIMIT:
            out["busqueda"]["limit"] = lim
    except (TypeError, ValueError):
        pass
    cv = rec.get("cv") if isinstance(rec.get("cv"), dict) else {}
    if cv.get("writer_provider") in WRITER_PROVIDERS:
        out["cv"]["writer_provider"] = cv["writer_provider"]
    if isinstance(cv.get("writer_model"), str) and cv["writer_model"].strip():
        out["cv"]["writer_model"] = cv["writer_model"].strip()
    if cv.get("review_provider") in REVIEW_PROVIDERS:
        out["cv"]["review_provider"] = cv["review_provider"]
    if isinstance(cv.get("review_model"), str) and cv["review_model"].strip():
        out["cv"]["review_model"] = cv["review_model"].strip()
    return out


def _load_index_unlocked() -> dict:
    raw = _read_json(INDEX_FILE, {})
    if not isinstance(raw, dict):
        raw = {}
    records = []
    seen: set[str] = set()
    for item in raw.get("perfiles") or []:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        if not PROFILE_ID_RE.match(pid) or pid in seen:
            continue
        seen.add(pid)
        records.append(_normalize_record(item, pid))
    active = str(raw.get("activo") or "").strip()
    if not any(r["id"] == active for r in records):
        active = records[0]["id"] if records else ""
    return {"activo": active, "perfiles": records}


def _save_index_unlocked(index: dict) -> None:
    _atomic_write_json(INDEX_FILE, index)


def _legacy_profile() -> tuple[str, str]:
    """Nombre e id tentativos para migrar los datos sueltos de la raíz."""
    nombre = ""
    for fname in ("contacto.app.json", "contacto.secret.json"):
        data = _read_json(BASE_DIR / fname, {})
        if isinstance(data, dict):
            val = str(data.get("nombre") or "").strip()
            if val:
                nombre = val
                break
    if nombre:
        first = nombre.split()[0]
        pid = _slugify_id(first)
    else:
        pid = "principal"
        nombre = "Principal"
    return pid, nombre


def _migrate_legacy_unlocked() -> dict:
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    pid, nombre = _legacy_profile()
    pid = _unique_id(pid, set())
    rec = _default_record(pid, nombre)
    dest = PROFILES_DIR / pid
    dest.mkdir(parents=True, exist_ok=True)

    for entry in LEGACY_DATA_ENTRIES:
        src = BASE_DIR / entry
        if src.exists():
            shutil.move(str(src), str(dest / entry))

    (dest / "output").mkdir(exist_ok=True)
    (dest / "logs").mkdir(exist_ok=True)
    old_tokens = BASE_DIR / "logs" / "tokens.jsonl"
    if old_tokens.is_file():
        shutil.move(str(old_tokens), str(dest / "logs" / "tokens.jsonl"))

    if not (dest / "cv_base.md").is_file():
        (dest / "cv_base.md").write_text(NEW_PROFILE_CV_TEMPLATE, encoding="utf-8")
    if not (dest / "empleos_santiago.db").is_file():
        init_empty_db(dest / "empleos_santiago.db")
    for fname in ("contacto.app.json", "contacto.secret.json"):
        p = dest / fname
        if p.is_file():
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass

    index = {"activo": pid, "perfiles": [rec]}
    _save_index_unlocked(index)
    return index


def ensure_profiles() -> dict:
    """Carga el índice; la primera vez migra los datos antiguos o crea un perfil vacío."""
    with _LOCK:
        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        if INDEX_FILE.is_file():
            index = _load_index_unlocked()
            if index["perfiles"]:
                # Asegura carpetas básicas de cada perfil
                for rec in index["perfiles"]:
                    d = profile_dir(rec["id"])
                    (d / "output").mkdir(parents=True, exist_ok=True)
                    (d / "logs").mkdir(parents=True, exist_ok=True)
                _save_index_unlocked(index)
                return index
        has_legacy = any((BASE_DIR / name).exists() for name in LEGACY_DATA_ENTRIES)
        if has_legacy:
            return _migrate_legacy_unlocked()
        # Sin datos: crear perfil principal vacío
        pid = "principal"
        rec = _default_record(pid, "Principal")
        create_profile("Principal", profile_id=pid, record=rec, index_empty=True)
        return _load_index_unlocked()


def _copy_db(src: Path, dst: Path) -> None:
    src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        src_conn.close()
        dst_conn.close()


def _populate_profile_dir(dest: Path, duplicate_from: str | None, copy_data: bool) -> None:
    (dest / "output").mkdir(parents=True, exist_ok=True)
    (dest / "logs").mkdir(parents=True, exist_ok=True)
    if duplicate_from:
        src_paths = paths_for(duplicate_from)
        src_dir = src_paths["dir"]
        for fname in ("cv_base.md", "contacto.app.json", "contacto.secret.json"):
            src = src_dir / fname
            if src.is_file():
                shutil.copy2(src, dest / fname)
        if copy_data:
            if src_paths["db"].is_file():
                _copy_db(src_paths["db"], dest / "empleos_santiago.db")
            for key in ("csv", "json", "applications"):
                src = src_paths[key]
                if src.is_file():
                    shutil.copy2(src, dest / src.name)
            src_out = src_paths["output"]
            if src_out.is_dir():
                for item in src_out.iterdir():
                    if item.is_file():
                        shutil.copy2(item, dest / "output" / item.name)
                    elif item.is_dir():
                        shutil.copytree(item, dest / "output" / item.name, dirs_exist_ok=True)
            if src_paths["tokens"].is_file():
                shutil.copy2(src_paths["tokens"], dest / "logs" / "tokens.jsonl")
        if not (dest / "empleos_santiago.db").is_file():
            init_empty_db(dest / "empleos_santiago.db")
    else:
        (dest / "cv_base.md").write_text(NEW_PROFILE_CV_TEMPLATE, encoding="utf-8")
        init_empty_db(dest / "empleos_santiago.db")
    for fname in ("contacto.app.json", "contacto.secret.json"):
        p = dest / fname
        if p.is_file():
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass


def create_profile(
    nombre: str,
    duplicate_from: str | None = None,
    copy_data: bool = False,
    profile_id: str | None = None,
    record: dict | None = None,
    index_empty: bool = False,
) -> dict:
    """Crea un perfil nuevo (vacío o duplicado) y lo agrega al índice."""
    nombre = str(nombre or "").strip()
    if not nombre:
        raise ValueError("El nombre del perfil es obligatorio")
    if len(nombre) > 80:
        raise ValueError("El nombre del perfil es demasiado largo (máx. 80)")
    with _LOCK:
        if index_empty or not INDEX_FILE.is_file():
            index = {"activo": "", "perfiles": []}
        else:
            index = _load_index_unlocked()
            if not index["perfiles"] and any(
                (BASE_DIR / name).exists() for name in LEGACY_DATA_ENTRIES
            ):
                index = _migrate_legacy_unlocked()
        taken = {r["id"] for r in index["perfiles"]}
        if profile_id:
            validate_profile_id(profile_id)
            if profile_id in taken:
                raise ValueError("Ya existe un perfil con ese identificador")
            pid = profile_id
        else:
            pid = _unique_id(_slugify_id(nombre), taken)
        if duplicate_from:
            validate_profile_id(duplicate_from)
            if duplicate_from not in taken:
                raise ValueError("El perfil de origen no existe")
            src_rec = next(r for r in index["perfiles"] if r["id"] == duplicate_from)
            rec = _default_record(pid, nombre)
            rec["busqueda"] = json.loads(json.dumps(src_rec["busqueda"]))
            rec["cv"] = json.loads(json.dumps(src_rec["cv"]))
        else:
            rec = _default_record(pid, nombre)
        if record:
            rec = _normalize_record({**rec, **record, "id": pid, "nombre": nombre}, pid)

        dest = profile_dir(pid)
        _populate_profile_dir(dest, duplicate_from, copy_data)
        index["perfiles"].append(rec)
        if not index.get("activo"):
            index["activo"] = pid
        _save_index_unlocked(index)
        return rec


def list_profiles() -> list[dict]:
    with _LOCK:
        return _load_index_unlocked()["perfiles"]


def get_active_id() -> str:
    with _LOCK:
        index = _load_index_unlocked()
        if not index["perfiles"]:
            index = ensure_profiles()
        return index["activo"]


def get_active() -> dict:
    with _LOCK:
        index = _load_index_unlocked()
        if not index["perfiles"]:
            index = ensure_profiles()
        active = index["activo"]
        for rec in index["perfiles"]:
            if rec["id"] == active:
                return rec
        return index["perfiles"][0]


def get_profile(pid: str) -> dict:
    pid = validate_profile_id(pid)
    with _LOCK:
        index = _load_index_unlocked()
        for rec in index["perfiles"]:
            if rec["id"] == pid:
                return rec
    raise ValueError("Perfil no encontrado")


def get_active_paths() -> dict[str, Path]:
    return paths_for(get_active()["id"])


def set_active(pid: str) -> dict:
    pid = validate_profile_id(pid)
    with _LOCK:
        index = _load_index_unlocked()
        if not any(r["id"] == pid for r in index["perfiles"]):
            raise ValueError("Perfil no encontrado")
        index["activo"] = pid
        _save_index_unlocked(index)
        return next(r for r in index["perfiles"] if r["id"] == pid)


def _validate_search(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Configuración de búsqueda inválida")
    out: dict = {}
    if "location" in payload:
        loc = str(payload.get("location") or "").strip()
        if not loc:
            raise ValueError("La ubicación no puede estar vacía")
        if len(loc) > 200:
            raise ValueError("La ubicación es demasiado larga")
        out["location"] = loc
    if "keywords" in payload:
        raw = payload.get("keywords")
        if isinstance(raw, str):
            raw = raw.splitlines()
        if not isinstance(raw, list):
            raise ValueError("Las palabras clave deben ser una lista")
        kws: list[str] = []
        seen: set[str] = set()
        for item in raw:
            kw = str(item).strip()
            if not kw:
                continue
            if len(kw) > 120:
                raise ValueError("Una palabra clave es demasiado larga")
            key = kw.casefold()
            if key not in seen:
                seen.add(key)
                kws.append(kw)
        if not kws:
            raise ValueError("Agrega al menos una palabra clave")
        if len(kws) > 20:
            raise ValueError("Máximo 20 palabras clave")
        out["keywords"] = kws
    if "limit" in payload:
        raw = payload.get("limit")
        if isinstance(raw, bool):
            raise ValueError("El límite debe ser un entero entre 1 y 100")
        try:
            lim = int(raw)
        except (TypeError, ValueError):
            raise ValueError("El límite debe ser un entero entre 1 y 100")
        if lim < 1 or lim > MAX_SEARCH_LIMIT:
            raise ValueError("El límite debe ser un entero entre 1 y 100")
        out["limit"] = lim
    return out


def _validate_cv(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Configuración de CV inválida")
    out: dict = {}
    if "writer_provider" in payload:
        val = str(payload.get("writer_provider") or "").strip()
        if val not in WRITER_PROVIDERS:
            raise ValueError("Proveedor del redactor inválido")
        out["writer_provider"] = val
    if "writer_model" in payload:
        val = str(payload.get("writer_model") or "").strip()
        if not val or len(val) > 120:
            raise ValueError("Modelo del redactor inválido")
        out["writer_model"] = val
    if "review_provider" in payload:
        val = str(payload.get("review_provider") or "").strip()
        if val not in REVIEW_PROVIDERS:
            raise ValueError("Proveedor del auditor inválido")
        out["review_provider"] = val
    if "review_model" in payload:
        val = str(payload.get("review_model") or "").strip()
        if not val or len(val) > 120:
            raise ValueError("Modelo del auditor inválido")
        out["review_model"] = val
    return out


def update_profile(pid: str, payload: dict) -> dict:
    """Actualiza nombre y/o configuración de un perfil."""
    pid = validate_profile_id(pid)
    if not isinstance(payload, dict):
        raise ValueError("Datos inválidos")
    with _LOCK:
        index = _load_index_unlocked()
        rec = next((r for r in index["perfiles"] if r["id"] == pid), None)
        if rec is None:
            raise ValueError("Perfil no encontrado")
        if "nombre" in payload:
            nombre = str(payload.get("nombre") or "").strip()
            if not nombre:
                raise ValueError("El nombre del perfil es obligatorio")
            if len(nombre) > 80:
                raise ValueError("El nombre del perfil es demasiado largo (máx. 80)")
            rec["nombre"] = nombre
        if "busqueda" in payload:
            rec["busqueda"].update(_validate_search(payload.get("busqueda")))
        if "cv" in payload:
            rec["cv"].update(_validate_cv(payload.get("cv")))
        _save_index_unlocked(index)
        return rec


def duplicate_profile(source_id: str, nombre: str | None = None, copy_data: bool = False) -> dict:
    src = get_profile(source_id)
    nombre = str(nombre or "").strip() or f"Copia de {src['nombre']}"
    return create_profile(nombre, duplicate_from=source_id, copy_data=bool(copy_data))


def delete_profile(pid: str) -> dict:
    """Elimina un perfil (no el último). Si era el activo, activa otro."""
    pid = validate_profile_id(pid)
    with _LOCK:
        index = _load_index_unlocked()
        if not any(r["id"] == pid for r in index["perfiles"]):
            raise ValueError("Perfil no encontrado")
        if len(index["perfiles"]) <= 1:
            raise ValueError("No se puede eliminar el único perfil")
        dest = profile_dir(pid)
        index["perfiles"] = [r for r in index["perfiles"] if r["id"] != pid]
        if index["activo"] == pid:
            index["activo"] = index["perfiles"][0]["id"]
        _save_index_unlocked(index)
        if dest.is_dir():
            shutil.rmtree(dest)
        return {"deleted": pid, "activo": index["activo"]}


def public_state(active: dict | None = None) -> dict:
    """Estado para la API de configuración."""
    with _LOCK:
        index = _load_index_unlocked()
        if not index["perfiles"]:
            index = ensure_profiles()
        active = active or get_active()
        profiles = index["perfiles"]
        return {
            "activo": active,
            "perfiles": profiles,
            "proveedores": {
                "writer": list(WRITER_PROVIDERS),
                "review": list(REVIEW_PROVIDERS),
            },
        }
