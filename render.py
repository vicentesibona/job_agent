"""
RENDER: convierte el CV en Markdown a un documento con diseño (HTML y/o PDF).

Idea: el LLM escribe contenido con una estructura Markdown fija y este módulo le
da el diseño. Así el modelo se concentra en el texto y el diseño es siempre
consistente. El diseño es de UNA columna, sin tablas ni imágenes (compatible con ATS).

Estructura Markdown esperada (la exige WRITE_RULES en agent.py):
    # Nombre
    línea de contacto
    ---
    # Sección
    ## Mes AAAA – Mes AAAA: Empresa
    **[Cargo]**
    Descripción breve del rol
    **Logros:**
    - Reto → Acción → Resultado
    - **Categoría:** habilidad 1, habilidad 2     (se muestra como tabla de habilidades)
"""
import re
import unicodedata
from pathlib import Path

import markdown

ACCENT = "#000000"   # todo el texto y las líneas en negro
INK = "#000000"      # color del texto principal
MUTED = "#000000"    # color de textos secundarios (fechas, contacto)

CSS = f"""
@page {{ size: A4; margin: 13mm 16mm; }}
* {{ box-sizing: border-box; }}
body {{
  font-family: "Inter", "Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 9pt; line-height: 1.42; color: {INK}; margin: 0;
}}
@media screen {{ body {{ max-width: 820px; margin: 0 auto; padding: 28px 32px; }} }}
h1, h2, h3, h4, h5, h6 {{ font-family: inherit; font-weight: 700; }}

/* Nombre y contacto */
h1 {{ font-size: 18pt; line-height: 1.1; margin: 0; letter-spacing: .01em; color: {ACCENT}; font-weight: 700; }}
h1 + p {{ margin: 5pt 0 0; font-size: 9pt; color: {MUTED}; }}
hr {{ border: 0; border-top: .8pt solid {ACCENT}; margin: 9pt 0 2pt; }}

/* Títulos de sección tal como están en el Markdown (sin mayúsculas forzadas) */
h2 {{
  font-size: 10pt; color: {ACCENT};
  margin: 13pt 0 4pt; font-weight: 700;
  page-break-after: avoid;
}}
h2 + p {{ margin: 0; font-size: 9pt; }}

/* Subtítulo en dos líneas, ambas en negrita y sin sangría izquierda */
.entry {{ margin: 8pt 0 0; padding: 0; page-break-after: avoid; }}
.entry-head, .entry-role {{
  margin: 0; padding: 0; text-indent: 0;
  font-size: 9pt; font-weight: 700; color: {INK};
}}
.entry-sub {{ margin: 1pt 0 0; font-size: 9pt; color: {MUTED}; font-style: italic; }}
.sub {{ font-size: 9pt; color: {MUTED}; margin: 1pt 0 0; page-break-after: avoid; }}
h3 {{ font-size: 9pt; margin: 8pt 0 0; font-weight: 700; }}

/* Subtítulos en negrita: cargo, título académico, "Logros:" */
p > strong:only-child {{ font-size: 9pt; }}

/* Viñetas */
ul {{ margin: 3pt 0 0; padding-left: 13pt; }}
li {{ margin: 0 0 2.2pt; page-break-inside: avoid; }}
li::marker {{ color: {ACCENT}; }}

/* Habilidades: etiqueta | lista */
ul.skills {{ list-style: none; padding-left: 0; }}
ul.skills li {{ display: flex; margin-bottom: 3pt; }}
ul.skills li strong {{ flex: 0 0 41mm; color: {ACCENT}; font-weight: 700; }}
ul.skills li span {{ flex: 1; }}

p {{ margin: 3pt 0; }}
a {{ color: {INK}; }}
em {{ font-style: italic; }}
"""



# ----------------------------------------------------------------------------
# NORMALIZADOR: repara la estructura cuando el LLM no respeta el formato Markdown
# ----------------------------------------------------------------------------
# Títulos de sección conocidos (inglés y español) -> tipo de sección.
SECTION_TITLES = {
    "summary": ["professional summary", "professional profile", "about me", "about", "summary", "profile", "resumen profesional", "resumen", "perfil profesional", "perfil"],
    "achievements": ["selected achievements", "key achievements", "achievements", "highlights", "logros destacados", "logros"],
    "skills": ["key skills", "skills", "technical skills", "core skills", "skills & technologies", "tools & technologies", "technologies", "technology", "tech stack", "habilidades clave", "habilidades técnicas", "habilidades", "tecnologías", "tecnologias"],
    "experience": ["professional experience", "work experience", "experience", "experiencia profesional", "experiencia laboral", "experiencia"],
    "projects": ["personal projects", "projects", "proyectos personales", "proyectos"],
    "education": ["education", "educación", "educacion", "formación académica", "formación"],
    "languages": ["languages", "idiomas"],
    "certifications": ["certifications", "certificaciones"],
}
_TITLE_TO_KIND = {t: k for k, ts in SECTION_TITLES.items() for t in ts}
# Una línea con estas pistas se considera "fechas" (años, presente, proyectos puntuales...).
_DATE_HINT = re.compile(r"(19|20)\d{2}|present|presente|actualidad|project-based|proyectos? puntuales|varias fechas", re.I)

# Secciones que se fusionan dentro de Experiencia Laboral.
_EXPERIENCE_HEADING = re.compile(
    r"^(#{1,2})\s*(?:experiencia laboral|experiencia profesional|professional experience|work experience|experience)\s*$",
    re.I | re.M)
_PROJECTS_HEADING = re.compile(
    r"^(#{1,2})\s*(?:proyectos personales|proyecto personal|personal projects|proyectos)\s*$",
    re.I | re.M)
# Encabezado de "logros" que algunos modelos ponen dentro de cada cargo.
_ACHIEVEMENTS_HEADING = re.compile(
    r"^#{2,6}\s*(logros?(?:\s+destacados)?|achievements|key achievements|selected achievements)\s*:?\s*$",
    re.I,
)
# Encabezado de un cargo dentro de Experiencia: "## Octubre 2024 – 2026: EMPRESA".
# Se aceptan "##" y "###" porque algunos modelos usan un nivel más.
_ROLE_HEADING = re.compile(r"^#{2,3}\s+.*\b(?:19|20)\d{2}\b.*:")


def _clean_title(line: str) -> str:
    return re.sub(r"^[#*\s]+|[*:\s]+$", "", line).strip().lower()


def normalize_achievements(md_text: str) -> str:
    """
    Convierte el encabezado "## Logros" (o "## Key Achievements") que algunos
    modelos escriben dentro de cada cargo en la línea en negrita "**Logros:**".

    Solo actúa cuando ya se entró a una entrada de Experiencia (bajo un título
    de cargo con fechas y dos puntos), para no tocar secciones legítimas como
    "## Logros destacados" al inicio de un CV.
    """
    out, inside_role = [], False
    for line in md_text.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        m = _ACHIEVEMENTS_HEADING.match(s)
        if m and inside_role:
            label = m.group(1).strip()
            out.append(f"**{label[0].upper()}{label[1:]}:**")
            continue
        if s.startswith("# "):
            inside_role = False
        elif s.startswith("##"):
            inside_role = bool(_ROLE_HEADING.match(s))
        out.append(line)
    return "\n".join(out)


def _next_heading(text: str, start: int, level: int) -> int:
    """Posición del siguiente título de nivel igual o superior (o el final)."""
    m = re.search(rf"^#{{1,{level}}}\s+\S", text[start:], re.M)
    return start + m.start() if m else len(text)


def _merge_projects_once(text: str) -> str:
    """Mueve una sección de proyectos al final de Experiencia Laboral."""
    m = _PROJECTS_HEADING.search(text)
    if not m:
        return text
    level = len(m.group(1))
    start, content_start = m.start(), m.end()
    end = _next_heading(text, content_start, level)
    block = re.sub(r"\s*---\s*$", "", text[content_start:end].strip("\n")).strip("\n")
    if not block:
        return text

    # Quita la sección de proyectos y busca Experiencia Laboral.
    without = (text[:start] + text[end:]).strip("\n") + "\n"
    exp = _EXPERIENCE_HEADING.search(without)
    if not exp:
        return text
    exp_start = exp.end()
    exp_end = _next_heading(without, exp_start, len(exp.group(1)))
    exp_body = without[exp_start:exp_end]

    # Si hay una entrada de trabajo independiente, los proyectos van justo
    # después de ella; si no, al final de Experiencia Laboral.
    insert_at = exp_end
    indep = re.search(
        r"^###\s+.*(?:independiente|independent|freelance|proyecto personal|personal project).*$",
        exp_body, re.I | re.M)
    if indep:
        nxt = re.search(r"^###\s+\S", exp_body[indep.end():], re.M)
        insert_at = exp_start + (indep.end() + nxt.start() if nxt else len(exp_body))

    before = without[:insert_at].rstrip()
    after = without[insert_at:].lstrip("\n")

    # Cada proyecto pasa a ser una entrada más de experiencia (###).
    block = re.sub(r"^#{2,3}\s+", "### ", block, flags=re.M)
    if before.endswith("---"):
        before = before[:-3].rstrip()
        sep = "\n\n---\n\n"
    else:
        sep = "\n\n"
    return (before + "\n\n" + block + sep + after).strip("\n") + "\n"


def merge_personal_projects(md_text: str) -> str:
    """
    Mueve las secciones de "Proyectos personales" dentro de Experiencia Laboral,
    como una entrada más. Es idempotente y conserva el resto del CV.
    """
    text = md_text.replace("\r\n", "\n")
    while True:
        merged = _merge_projects_once(text)
        if merged == text:
            return merged
        text = merged


def normalize_markdown(md_text: str) -> str:
    """
    Deja el Markdown en la estructura que espera el diseño, aunque el LLM no la respete:
      - títulos conocidos ("Professional Summary", "Habilidades"...) -> "## Título"
      - línea de cargo + línea de fechas -> "### Cargo" + "*fechas*"
      - viñetas "Etiqueta: a, b" en Habilidades/Idiomas -> "- **Etiqueta:** a, b"
      - "## Logros" dentro de un cargo -> "**Logros:**"
    Es idempotente: si el texto ya está bien estructurado, no lo cambia.
    """
    lines = normalize_achievements(md_text).replace("\r\n", "\n").split("\n")
    out, kind, i = [], None, 0

    def blank():
        if out and out[-1] != "":
            out.append("")

    while i < len(lines):
        s = lines[i].strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if not s:
            blank(); i += 1; continue
        # Separador entre secciones: se deja tal cual.
        if s == "---":
            blank(); out.append(s); blank(); i += 1; continue
        # "# ..." puede ser el nombre (h1) o un título de sección. Si el texto es
        # una sección conocida, se baja a "##" para que el diseño la trate como
        # título de sección y no como el nombre.
        if re.match(r"^#\s", s):
            key = _clean_title(s)
            if key in _TITLE_TO_KIND:
                kind = _TITLE_TO_KIND[key]
                blank(); out.append("## " + s[2:].strip()); blank(); i += 1; continue
            blank(); out.append(s); blank(); i += 1; continue
        # Título de sección (con o sin "##"). Una etiqueta en negrita como
        # "**Logros:**" es parte del cargo, no un título de sección.
        key = _clean_title(s)
        bold_label = (s.startswith("**") and _TITLE_TO_KIND.get(key) == "achievements")
        if not s.startswith("-") and not bold_label and len(s) < 60 and (key in _TITLE_TO_KIND):
            kind = _TITLE_TO_KIND[key]
            blank(); out.append("## " + re.sub(r"^[#*\s]+|[*:\s]+$", "", s)); blank(); i += 1; continue
        # Un cargo con fechas ("## Octubre 2024 – 2026: EMPRESA") es un subtítulo:
        # se pasa a "###" para que quede por debajo de los títulos de sección.
        if s.startswith("## "):
            kind = _TITLE_TO_KIND.get(_clean_title(s))
            if kind is None and _ROLE_HEADING.match(s):
                s = "### " + s[3:].strip()
            blank(); out.append(s); blank(); i += 1; continue
        # "### Cargo" ya marcado: asegurar que la línea siguiente de fechas quede en cursiva
        if s.startswith("### "):
            blank(); out.append(s); i += 1
            n = lines[i].strip() if i < len(lines) else ""
            if n.startswith("*") and n.endswith("*") and not n.startswith("**"):
                out.append(n); i += 1                    # fechas ya en cursiva
            elif n and not n.startswith(("-", "*", "#")) and _DATE_HINT.search(n):
                out.append("*" + n + "*"); i += 1
            blank(); continue
        # Cargo/título sin marcar seguido de línea de fechas
        if (not s.startswith(("-", "*", "#")) and nxt and not nxt.startswith(("-", "#"))
                and _DATE_HINT.search(nxt) and not _DATE_HINT.fullmatch(s) and len(s) < 160):
            blank(); out.append("### " + s); out.append("*" + nxt.strip("* ") + "*"); blank(); i += 2; continue
        # Viñetas
        if s.startswith("- "):
            text = s[2:].strip()
            if kind in ("skills", "languages") and ":" in text and not text.startswith("**"):
                label, rest = text.split(":", 1)
                text = f"**{label.strip()}:** {rest.strip()}"
            if out and out[-1] != "" and not out[-1].startswith("- "):
                blank()
            out.append("- " + text); i += 1; continue
        out.append(s); i += 1
    normalized = "\n".join(out).strip() + "\n"
    return merge_personal_projects(normalized)


def _style_skills(html: str) -> str:
    """Si todas las viñetas de una lista son '**Etiqueta:** texto', la muestra como tabla de habilidades."""
    def repl(m):
        block = m.group(1)
        items = re.findall(r"<li>(.*?)</li>", block, flags=re.S)
        if items and all(re.match(r"<strong>[^<]*:</strong>", i) for i in items):
            rows = "".join(
                "<li>" + re.sub(r"^(<strong>[^<]*</strong>)\s*(.*)$", r"\1<span>\2</span>", i, flags=re.S) + "</li>"
                for i in items
            )
            return f'<ul class="skills">{rows}</ul>'
        return m.group(0)
    return re.sub(r"<ul>(.*?)</ul>", repl, html, flags=re.S)


def md_to_html(md_text: str, title: str = "CV") -> str:
    """Markdown -> HTML completo con estilos incrustados (un solo archivo)."""
    body = markdown.markdown(normalize_markdown(md_text), extensions=["sane_lists"])

    def _split_cargo_company(text: str) -> tuple[str, str]:
        """Separa 'Cargo — Empresa' en (cargo, empresa)."""
        parts = re.split(r"\s+[—–-]\s+", text, maxsplit=1)
        if len(parts) == 2:
            return parts[0].strip(), parts[1].strip()
        return "", text.strip()

    def _entry_parts(heading: str, cargo: str | None, meta: str | None):
        """
        Extrae (fechas, empresa, cargo, sub) de un encabezado de experiencia,
        aceptando el formato nuevo ("Fechas: Empresa" + "**Cargo**") y el
        antiguo ("Cargo — Empresa" + "*Fechas | Ciudad*").
        """
        heading = heading.strip()
        if ":" in heading:
            left, right = heading.split(":", 1)
            if _DATE_HINT.search(left):
                return left.strip(), right.strip(), (cargo or "").strip(), ""

        if meta:
            parts = [p.strip() for p in meta.split("|")]
            if parts and _DATE_HINT.search(parts[0]):
                cargo2, company = _split_cargo_company(heading)
                if not cargo2:                       # sin separador: todo es el cargo
                    cargo2, company = heading, ""
                return parts[0], company, cargo2, ""
            return "", heading, "", meta.strip()     # proyecto sin fechas: meta como subtítulo

        return "", heading, (cargo or "").strip(), ""

    def _entry_html(heading: str, cargo: str | None = None, meta: str | None = None) -> str:
        """Genera el subtítulo en dos líneas: fechas + empresa / cargo."""
        dates, company, role, sub = _entry_parts(heading, cargo, meta)
        first = f"{dates}: {company}" if dates and company else " ".join(
            x for x in (dates, company) if x).strip()
        html = ['<div class="entry">']
        if first:
            html.append(f'<p class="entry-head"><strong>{first}</strong></p>')
        if role:
            html.append(f'<p class="entry-role"><strong>{role}</strong></p>')
        if sub:
            html.append(f'<p class="entry-sub">{sub}</p>')
        html.append("</div>")
        return "".join(html)

    def _replace_dated_cargo(m):
        heading = m.group(1).strip()
        if ":" not in heading or not _DATE_HINT.search(heading.split(":", 1)[0]):
            return m.group(0)
        return _entry_html(heading, cargo=m.group(2))

    def _replace_dated_meta(m):
        heading, meta = m.group(1).strip(), m.group(2).strip()
        first = meta.split("|", 1)[0]
        if not (_DATE_HINT.search(first) or _DATE_HINT.search(heading.split(":", 1)[0])):
            return m.group(0)
        return _entry_html(heading, meta=meta)

    body = re.sub(r"<h3>(.*?)</h3>\s*<p><strong>(.*?)</strong></p>",
                  _replace_dated_cargo, body, flags=re.S)
    body = re.sub(r"<h3>(.*?)</h3>\s*<p><em>(.*?)</em></p>",
                  _replace_dated_meta, body, flags=re.S)
    body = re.sub(r"<h3>(.*?)</h3>", lambda m: _entry_html(m.group(1)), body, flags=re.S)
    body = _style_skills(body)
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>'
        f"<style>{CSS}</style></head><body>{body}</body></html>"
    )


def html_to_pdf(html: str, pdf_path: Path) -> None:
    """HTML -> PDF con WeasyPrint. En Windows requiere GTK (ver DOCUMENTACION.md)."""
    try:
        from weasyprint import HTML
    except Exception as e:  # ImportError u OSError por librerías del sistema
        raise RuntimeError(
            "No se pudo cargar WeasyPrint. Usa --formats md,html y abre el HTML en el "
            "navegador -> Imprimir -> Guardar como PDF. Detalle: " + str(e)
        )
    HTML(string=html).write_pdf(str(pdf_path))


def pdf_filename(title: str, company: str = "", fallback: str = "CV") -> str:
    """
    Devuelve el nombre de archivo para un PDF exportado: "cargo-empresa.pdf".

    Limpia acentos, espacios y caracteres no válidos para que el nombre funcione
    igual en Linux, macOS y Windows. Si no hay datos, usa `fallback`.
    """
    raw = "-".join(
        str(value).strip()
        for value in (title, company)
        if value and str(value).strip()
    )
    ascii_name = (
        unicodedata.normalize("NFKD", raw)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    clean = re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-")
    clean = re.sub(r"-{2,}", "-", clean)[:150].strip("-")
    return f"{clean or fallback}.pdf"


def render(md_text: str, base_path: Path, formats: set) -> list:
    """
    Genera los formatos pedidos junto al .md.

    Parámetros:
        md_text   : CV completo en Markdown (cabecera de contacto incluida).
        base_path : ruta SIN extensión (ej: output/cv_1_Data_Scientist).
        formats   : subconjunto de {"html", "pdf"} ("md" lo guarda agent.py).

    Devuelve: lista de rutas creadas.
    """
    created = []
    if not formats & {"html", "pdf"}:
        return created
    html = md_to_html(md_text, title=base_path.name)
    if "html" in formats:
        p = base_path.with_suffix(".html")
        p.write_text(html, encoding="utf-8")
        created.append(p)
    if "pdf" in formats:
        p = base_path.with_suffix(".pdf")
        html_to_pdf(html, p)
        created.append(p)
    return created
