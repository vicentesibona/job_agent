#!/usr/bin/env python3
"""
Utilidades para el perfil de contacto y el CV base.

Precedencia de contacto:
    1. Datos guardados desde la app en `contacto.app.json`.
    2. Si el campo está vacío, se usa `contacto.secret.json`.
    3. Si ambos están vacíos, se usa un placeholder.

`contacto.app.json` y `contacto.secret.json` están ignorados por Git.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

CONTACT_FIELDS = ("nombre", "email", "telefono", "ciudad", "linkedin", "github")
# Campos que pueden quedarse vacíos sin mostrar placeholder en el CV.
OPTIONAL_FIELDS = ("github",)
PLACEHOLDERS = {
    "nombre": "[NOMBRE COMPLETO]",
    "email": "[EMAIL]",
    "telefono": "[TELÉFONO]",
    "ciudad": "[CIUDAD, PAÍS]",
    "linkedin": "[LINKEDIN]",
}


def _clean(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def app_contact_path(base_dir: Path) -> Path:
    return base_dir / "contacto.app.json"


def load_app_contact(base_dir: Path) -> dict:
    raw = _read_json_dict(app_contact_path(base_dir))
    return {field: _clean(raw.get(field)) for field in CONTACT_FIELDS}


def load_secret_contact(base_dir: Path, secret_path: Path | None = None) -> dict:
    path = secret_path or (base_dir / "contacto.secret.json")
    raw = _read_json_dict(path)
    return {field: _clean(raw.get(field)) for field in CONTACT_FIELDS}


def resolve_contact(
    base_dir: Path, secret_path: Path | None = None, with_sources: bool = False
):
    """
    Devuelve el contacto efectivo: app primero, secreto solo para campos vacíos.
    Si with_sources=True devuelve (contacto, fuentes), con fuente
    'app', 'secret' o 'vacio' por campo.
    """
    app_raw = _read_json_dict(app_contact_path(base_dir))
    app_data = {field: _clean(app_raw.get(field)) for field in CONTACT_FIELDS}
    secret_data = load_secret_contact(base_dir, secret_path)
    contact: dict[str, str] = {}
    sources: dict[str, str] = {}
    for field in CONTACT_FIELDS:
        if app_data.get(field):
            contact[field] = app_data[field]
            sources[field] = "app"
        elif field in OPTIONAL_FIELDS and field in app_raw:
            # Campo opcional guardado vacío a propósito desde la app:
            # no se hereda del contacto secreto (p. ej. GitHub de otro perfil).
            contact[field] = ""
            sources[field] = "vacio"
        elif secret_data.get(field):
            contact[field] = secret_data[field]
            sources[field] = "secret"
        else:
            contact[field] = ""
            sources[field] = "vacio"
    if with_sources:
        return contact, sources
    return contact


def write_app_contact(base_dir: Path, updates: dict) -> dict:
    """Guarda los campos de contacto recibidos desde la app (sin tocar el secreto)."""
    path = app_contact_path(base_dir)
    data = _read_json_dict(path)
    for field in CONTACT_FIELDS:
        if field in updates:
            data[field] = _clean(updates.get(field))
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return data


def cv_base_path(base_dir: Path) -> Path:
    return base_dir / "cv_base.md"


def read_cv_base(base_dir: Path) -> str:
    path = cv_base_path(base_dir)
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def write_cv_base(base_dir: Path, text: str) -> None:
    _atomic_write_text(cv_base_path(base_dir), text)


def build_contact_header(contact: dict) -> str:
    """Construye la cabecera Markdown del CV con los datos de contacto resueltos.

    Los campos opcionales (p. ej. GitHub) se omiten si están vacíos, en vez de
    mostrar un placeholder.
    """
    def val(field: str) -> str:
        if field in OPTIONAL_FIELDS:
            return _clean(contact.get(field))
        return _clean(contact.get(field)) or PLACEHOLDERS[field]

    line_fields = ["email", "telefono", "ciudad", "linkedin", "github"]
    line = " | ".join(v for v in (val(f) for f in line_fields) if v)
    lines = [
        f"# {val('nombre')}",
        "",
        line,
        "",
        "---",
        "",
    ]
    return "\n".join(lines)
