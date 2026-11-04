#!/usr/bin/env python3
"""
AGENTE GENERADOR DE CVs PERSONALIZADOS
======================================

Qué hace, en una frase:
    Lee ofertas de empleo desde una base SQLite y, para CADA oferta, usa dos
    LLM para escribir un CV adaptado a esa oferta usando únicamente tu
    experiencia real (archivo cv_base.md): uno REDACTOR (Nemotron Ultra 550B
    gratis vía OpenRouter por defecto) y otro AUDITOR (Gemini por defecto).
    También admite Claude Haiku, las APIs directas de Gemini, Mistral y Claude,
    y modelos locales con Ollama.

Flujo por cada oferta (grafo de LangGraph):

    START -> analizar_oferta -> redactar_cv -> revisar --(hay problemas y quedan
                                   ^                       reintentos)--+
                                   |                                    |
                                   +------------------------------------+
                                                       |
                                        (sin problemas o sin reintentos)
                                                       v
                                                      END

Ver DOCUMENTACION.md para la explicación completa.
"""

# ----------------------------------------------------------------------------
# IMPORTS
# ----------------------------------------------------------------------------
import argparse   # Lee los parámetros que escribes en la terminal (--provider, --db, ...)
import json       # Convierte texto JSON en diccionarios de Python (para la respuesta del auditor)
import os         # Acceso a variables de entorno (claves de los proveedores)
import re         # Expresiones regulares: buscar/limpiar patrones dentro de textos
import sqlite3    # Librería estándar para leer bases de datos SQLite
import sys        # sys.exit() para terminar el programa con un mensaje de error
from pathlib import Path          # Manejo cómodo de rutas de archivos y carpetas
from typing import List, TypedDict  # Tipos para describir la forma del "estado" del grafo

# Mensajes que se envían al LLM: SystemMessage = instrucciones/rol, HumanMessage = el pedido.
from langchain_core.messages import HumanMessage, SystemMessage
# StateGraph = constructor del grafo; START y END = nodos especiales de inicio y fin.
from langgraph.graph import END, START, StateGraph

import render  # diseño HTML/PDF (archivo render.py)

# ----------------------------------------------------------------------------
# CABECERA DE CONTACTO (SECRETA)
# ----------------------------------------------------------------------------
# Los datos reales viven en "contacto.secret.json" (ignorado por Git porque
# .gitignore excluye *.json). Se leen y se pegan al CV DESPUÉS de que el grafo
# termina su revisión: el LLM nunca los ve ni los puede modificar.
CONTACT_FILE = "contacto.secret.json"
CONTACT_PLACEHOLDERS = {
    "nombre": "[NOMBRE COMPLETO]",
    "email": "[EMAIL]",
    "telefono": "[TELÉFONO]",
    "linkedin": "[LINKEDIN]",
    "github": "[GITHUB / PORTAFOLIO]",
}

# ----------------------------------------------------------------------------
# PROMPTS (las instrucciones que se le dan al LLM en cada paso)
# ----------------------------------------------------------------------------

# Prompt del PASO 1 (analizar_oferta): le pide al LLM que "desarme" la oferta
# en requisitos, palabras clave y responsabilidades.
ANALYZE_SYSTEM = """Eres un analista de reclutamiento experto en sistemas ATS.
Lee la oferta de empleo y extrae, de forma concisa:
1. Título del cargo y seniority esperado.
2. Requisitos imprescindibles (hard skills, herramientas, años de experiencia).
   Para cada herramienta o tecnología pedida, indica entre paréntesis su categoría
   (ej.: nube, BI, framework de deep learning, orquestación, base de datos).
3. Requisitos deseables.
4. Palabras clave exactas que un ATS buscaría (tal como aparecen en la oferta).
5. Responsabilidades principales y qué problema de negocio resuelve el rol.
6. Idioma de la oferta.
Responde en lista breve, sin inventar nada que no esté en la oferta."""

# Reglas del PASO 2 (redactar_cv). Se inyectan dentro del prompt de sistema.
WRITE_RULES = """REGLAS ESTRICTAS PARA REDACTAR EL CV:

VERACIDAD (lo más importante)
- Usa ÚNICAMENTE hechos presentes en el CV base. Prohibido inventar empleos, fechas,
  títulos, certificaciones, herramientas, cifras o logros.
- NO agregues niveles de dominio ("Advanced", "Expert", "avanzado") ni años de
  experiencia con una herramienta que el CV base no respalde.
- Puedes reordenar, priorizar, reformular, omitir lo irrelevante y usar la terminología
  de la oferta SOLO para describir algo que el CV base ya demuestra.

FLEXIBILIDAD CON REQUISITOS TÉCNICOS (equivalencias)
- Si la oferta pide una tecnología que el CV base no menciona, pero el CV base SÍ tiene
  una alternativa equivalente (misma categoría y función), inclúyela en la sección
  Tecnologías con su nombre real seguido de la palabra clave de la oferta, con el
  formato "[Tecnología real] (alternativa a [tecnología de la oferta])".
  Ejemplos, siempre que el CV base respalde la tecnología real:
  oferta pide AWS → "GCP (alternativa a AWS)" o "Azure (alternativa a AWS)";
  oferta pide Tableau → "Power BI (alternativa a Tableau)";
  oferta pide SageMaker → "Vertex AI (alternativa a SageMaker)".
- Usa SOLO equivalentes que estén en el CV base. Nunca presentes la tecnología de la
  oferta como experiencia directa ni le asignes años o nivel de dominio.
- La palabra clave de la oferta aparece únicamente dentro de ese paréntesis (y, si
  aporta, una vez en el Perfil Profesional con la misma fórmula). En las viñetas de
  Experiencia usa siempre la herramienta real.
- Si la oferta pide algo sin equivalente en el CV base, NO lo incluyas.
- No satures: máximo 5-6 equivalencias, solo las más relevantes para la oferta.

CONTENIDO (que no se vea plano)
- Perfil Profesional: 2-3 párrafos cortos, ALREDEDOR DE 200 PALABRAS (entre 170 y 230).
  (1) Quién eres + años + sectores, y lo más relevante PARA ESTA OFERTA con su evidencia
  (proyecto o cifra del CV base). (2) Cómo trabajas (colaboración con stakeholders,
  comunicación de resultados), solo si el CV base lo dice. (3) Qué rol buscas, alineado
  con el cargo de la oferta. Sin frases vacías como "apasionado", "orientado a resultados",
  "drive innovation".
- Experiencia: cada viñeta debe narrar un logro con la estructura
  Reto → Acción → Resultado (sin escribir esas etiquetas): (1) la situación o
  problema de partida, (2) qué se hizo y con qué técnica o herramienta, y
  (3) el resultado o impacto medible. Empieza con un verbo de acción fuerte y
  usa 1-3 líneas. Los resultados deben ser concretos y verificables, no
  genéricos. Más viñetas en los cargos más recientes o relevantes (hasta 4-5),
  menos en los antiguos. Cada viñeta debe aportar algo distinto; evita repetir
  la misma idea o verbos iguales seguidos.
- Mantén las cifras del CV base exactamente como están.
- Ordena tecnologías y viñetas por relevancia para la oferta, lo más relevante primero.
- El CV completo debe caber en ~2 páginas.

FORMATO MARKDOWN EXACTO (un programa lo convierte en diseño; no cambies la estructura)
- Secciones con "# Título" (un solo "#"), en este orden: Perfil Profesional,
  Tecnologías, Experiencia Laboral, Formación Académica, Idiomas. Separa cada sección
  con una línea "---".
- Tecnologías: UNA sola línea, con los ítems separados por " · ", ordenados por
  relevancia para la oferta, incluyendo las equivalencias según las reglas anteriores.
- Experiencia Laboral, cada cargo con esta estructura (líneas en blanco entre bloques):
  "## [Fechas]: [EMPRESA] ([cliente o contexto, solo si el CV base lo indica])"
  "**[CARGO EN MAYÚSCULAS]**"
  un párrafo de 1-2 líneas con la responsabilidad general del cargo
  "**Logros:**"
  y luego las viñetas "- ...".
  Fechas con el formato "Mes AAAA – Mes AAAA", tal como están en el CV base. Para el
  cargo actual usa "a la fecha" (o su equivalente en el idioma de la oferta). No incluyas
  ciudad. Orden cronológico inverso: primero el cargo más reciente y al final el más
  antiguo, sin reordenar por relevancia. Si los periodos se solapan, usa de forma
  consistente la fecha de inicio o la de término.
- Proyectos personales: si el CV base los incluye, ponlos como una entrada más dentro de
  Experiencia Laboral, con "(Proyecto personal)" en el encabezado y solo con los datos
  del CV base. NO crees una sección aparte de "Proyectos personales" ni de "Independiente".
  Si no da fechas, no las inventes.
- Formación Académica, cada título con esta estructura:
  "**[Título]**" en una línea,
  "[Institución], [años]" en la siguiente,
  y "[Distinción o mención]" en otra línea, solo si el CV base la indica.
- Idiomas: una viñeta por idioma, "- [Idioma]: [nivel]".
- Sin tablas, imágenes, emojis ni HTML. Máximo ~2 páginas.

EJEMPLO DE LA ESTRUCTURA (lo que hay entre corchetes es solo un marcador: NO copies su
contenido, rellénalo con hechos del CV base):
# [Perfil Profesional]
[párrafo 1]

[párrafo 2]

---

# [Tecnologías]
[Tecnología 1] · [Tecnología 2] · [Tecnología real] (alternativa a [Tecnología oferta])

---

# [Experiencia Laboral]

## [Fechas]: [EMPRESA] ([cliente])
**[CARGO]**

[Descripción breve del cargo]

**Logros:**

- [Reto → Acción → Resultado: situación, qué se hizo y cómo, impacto medible]

---

# [Formación Académica]
**[Título]**
[Institución], [años]
[Distinción]

---

# [Idiomas]
- [Idioma]: [nivel]

- NO incluyas nombre ni datos de contacto: se agregan aparte. Empieza por
  "# Perfil Profesional" (o su equivalente en el idioma de la oferta).
- Escribe en el mismo idioma que la oferta (y los títulos de sección también).
- Devuelve SOLO el CV en Markdown, sin comentarios ni bloques de código."""

# Prompt del PASO 3 (revisar): un "auditor" que compara CV generado vs CV base.
# Debe responder SOLO con JSON para que el código pueda leerlo.
REVIEW_SYSTEM = """Eres un auditor de veracidad de CVs. Compara el CV generado contra el CV base.
Marca como problema cualquier dato del CV generado que NO esté respaldado por el CV base
(empleos, fechas, cifras, herramientas, habilidades, títulos, certificaciones inventados o
exagerados). Marca también: niveles de dominio ("Advanced", "Expert") que el CV base no
indique, habilidades o técnicas que el CV base no mencione (ej. "feature engineering" si no
aparece), cifras modificadas, y cualquier dato de contacto.

NO marques como problema (están permitidos por las reglas de redacción):
- Las equivalencias con el formato "[Tecnología real] (alternativa a [tecnología de la
  oferta])", cuando la tecnología real SÍ aparece en el CV base y no se le atribuyen años
  ni nivel de dominio. La tecnología de la oferta (la que va entre paréntesis) NO necesita
  aparecer en el CV base: es justamente la que se está equivaliendo. Ejemplo válido:
  "GCP (alternativa a AWS)" o "Power BI (alternativa a Tableau)" si el CV base menciona GCP
  y Power BI, aunque no mencione AWS ni Tableau.
- El Perfil Profesional y el objetivo laboral alineados al cargo de la oferta (por ejemplo,
  decir que busca un rol de "Analytics Consultant" aunque el CV base nombre otro rol),
  siempre que no se inventen empleos, fechas, experiencias ni cifras.

SÍ debes marcar: presentar la tecnología de la oferta como experiencia directa (ej. "5 años
de AWS" si el CV base no lo respalda), equivalencias cuya tecnología real NO está en el CV
base, o cualquier nivel de dominio que el CV base no indique.

Responde EXCLUSIVAMENTE con JSON válido, sin texto extra:
{"ok": true|false, "issues": ["problema 1", "problema 2"]}"""


# ----------------------------------------------------------------------------
# FÁBRICA DE LLMs  (aquí se eligen redactor y auditor)
# ----------------------------------------------------------------------------
# Modelos por defecto de cada proveedor: versiones ligeras y de bajo coste.
DEFAULT_MODELS = {
    "openrouter": "anthropic/claude-haiku-5.5",
    "groq": "openai/gpt-oss-120b",
    "gemini": "gemini-3.5-flash-lite",
    "mistral": "mistral-small-2603",
    "anthropic": "claude-haiku-5-5",
    "ollama": "gemma4",
}

# Variables de entorno donde se busca la clave de cada proveedor (en orden).
PROVIDER_KEY_VARS = {
    "openrouter": ("OPENROUTER_API_KEY", "OPENROUTER_API"),
    "groq": ("GROQ_API_KEY", "GROQ_API"),
    "gemini": ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GEMINI_API", "API_KEY"),
    "mistral": ("MISTRAL_API_KEY", "MISTRAL_API"),
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_API", "CLAUDE_API_KEY", "CLAUDE_API"),
}

PROVIDER_LABELS = {
    "openrouter": "OpenRouter",
    "groq": "Groq",
    "gemini": "Gemini (Google)",
    "mistral": "Mistral",
    "anthropic": "Claude (Anthropic)",
    "ollama": "Ollama (local)",
}

# Combinaciones listas para usar con --preset. Los flags explícitos mandan.
PRESETS = {
    "nemotron": {  # por defecto: Nemotron Ultra 550B (gratis en OpenRouter) redacta, Gemini audita
        "provider": "openrouter", "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
        "review_provider": "gemini", "review_model": "gemini-3.5-flash-lite",
    },
    "openrouter": {  # Claude Haiku 5.5 vía OpenRouter (requiere créditos), Gemini audita
        "provider": "openrouter", "model": "anthropic/claude-haiku-5.5",
        "review_provider": "gemini", "review_model": "gemini-3.5-flash-lite",
    },
    "groq": {  # gpt-oss-120b en Groq (1000 peticiones/día gratis), Gemini audita
        "provider": "groq", "model": "openai/gpt-oss-120b",
        "review_provider": "gemini", "review_model": "gemini-3.5-flash-lite",
    },
    "cheap": {   # redacta Gemini Lite, audita Mistral Small
        "provider": "gemini", "model": "gemini-3.5-flash-lite",
        "review_provider": "mistral", "review_model": "mistral-small-2603",
    },
    "local": {   # todo con Ollama, sin coste por token
        "provider": "ollama", "model": "gemma4",
        "review_provider": "ollama", "review_model": "gemma4",
    },
    "quality": {  # redacción más fuerte y auditoría con Claude Haiku
        "provider": "gemini", "model": "gemini-3.5-flash",
        "review_provider": "anthropic", "review_model": "claude-haiku-5-5",
    },
    "claude": {  # ambos roles con Claude Haiku
        "provider": "anthropic", "model": "claude-haiku-5-5",
        "review_provider": "anthropic", "review_model": "claude-haiku-5-5",
    },
}


def normalize_provider(provider: str) -> str:
    """
    Unifica el nombre del proveedor: acepta "claude" como alias de "anthropic"
    y devuelve siempre el nombre interno en minúsculas.

    Parámetros:
        provider : nombre escrito por el usuario (ej: "Claude", "gemini").

    Devuelve:
        "gemini", "mistral", "anthropic" u "ollama".
    """
    provider = (provider or "").strip().lower()
    return {"claude": "anthropic"}.get(provider, provider)


# Aviso único si todavía se leen claves del antiguo archivo ".venv".
_LEGACY_VENV_WARNED = False


def _read_key_file(path: Path, names: tuple[str, ...]) -> str | None:
    """
    Lee una clave desde un archivo de texto con líneas `NOMBRE = "valor"`.

    Acepta comentarios, líneas vacías, el prefijo `export` y variantes del
    nombre como "MISTRAL_API-KEY" o "Mistral API Key". Devuelve None si el
    archivo no existe o no contiene ninguna de las variables buscadas.
    """
    if not path.is_file():
        return None
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            name, _, value = line.partition("=")
            name = re.sub(r"[\s\-]+", "_", name.strip().upper())
            if name in names:
                value = value.strip().strip("'\"")
                if value:
                    return value
    except OSError:
        pass
    return None


def load_api_key(provider: str) -> str | None:
    """
    Busca la clave del proveedor indicado, en este orden:
        1. Variables de entorno propias de ese proveedor (ver PROVIDER_KEY_VARS).
        2. Archivo ".env" del proyecto (ignorado por Git), con una línea tipo
           MISTRAL_API_KEY = "...". Es la forma recomendada para uso local.
        3. Archivo ".venv" del proyecto, solo por compatibilidad con versiones
           anteriores. Se recomienda migrar esas claves a ".env".

    Parámetros:
        provider : "gemini", "mistral" o "anthropic". Ollama no usa clave.

    Devuelve:
        La clave (str) o None si no se encuentra en ningún lado.
    """
    global _LEGACY_VENV_WARNED

    provider = normalize_provider(provider)
    names = PROVIDER_KEY_VARS.get(provider)
    if not names:                       # ollama: modelo local, sin clave
        return None

    for var in names:
        val = os.getenv(var)
        if val:
            return val.strip()

    base = Path(__file__).resolve().parent
    # Formato recomendado: .env (está en .gitignore).
    key = _read_key_file(base / ".env", names)
    if key:
        return key

    # Compatibilidad: versiones anteriores guardaban las claves en un archivo
    # llamado ".venv". Se mantiene la lectura, pero se avisa una sola vez.
    key = _read_key_file(base / ".venv", names)
    if key:
        if not _LEGACY_VENV_WARNED:
            _LEGACY_VENV_WARNED = True
            print(
                "⚠ Las claves se leyeron desde el archivo .venv. "
                "Muévelas a .env (ignorado por Git); .venv quedará obsoleto.",
                file=sys.stderr,
            )
        return key
    return None


def load_contact(path: str | Path) -> dict:
    """
    Lee los datos de contacto desde un JSON local (por defecto
    "contacto.secret.json"). Ese archivo está ignorado por Git y NUNCA se
    envía al LLM: solo se usa al final, después de la revisión.

    Claves aceptadas: nombre/name, email/correo, telefono/teléfono/phone,
    linkedin, github/portafolio y ciudad/city (opcional).
    Devuelve un diccionario con las claves normalizadas y los valores no vacíos.
    """
    p = Path(path)
    if not p.is_absolute() and not p.is_file():
        p = Path(__file__).resolve().parent / p   # también busca junto a agent.py
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"⚠ No se pudo leer {p}: {e}")
        return {}
    if not isinstance(data, dict):
        print(f"⚠ {p} debe contener un objeto JSON.")
        return {}

    aliases = {
        "nombre": "nombre", "name": "nombre",
        "email": "email", "correo": "email", "e-mail": "email",
        "telefono": "telefono", "teléfono": "telefono", "phone": "telefono",
        "linkedin": "linkedin", "linkedin url": "linkedin",
        "github": "github", "github url": "github",
        "portafolio": "github", "portfolio": "github",
        "ciudad": "ciudad", "city": "ciudad", "ubicacion": "ciudad",
    }
    contact = {}
    for key, value in data.items():
        norm = re.sub(r"\s+", " ", str(key).strip().lower())
        dest = aliases.get(norm)
        if not dest:
            continue
        text = str(value).strip() if value is not None else ""
        if text:
            contact[dest] = text
    return contact


def _contact_url(value: str, kind: str) -> str:
    """
    Normaliza LinkedIn/GitHub a una URL absoluta. Acepta una URL completa,
    un dominio (linkedin.com/in/usuario) o solo el usuario.
    """
    v = value.strip()
    if not v:
        return ""
    if v.startswith(("http://", "https://")):
        return v
    if v.startswith("www.") or "linkedin.com" in v or "github.com" in v:
        return "https://" + v.lstrip("/")
    if kind == "linkedin":
        if v.startswith("in/"):
            return "https://www.linkedin.com/" + v
        return "https://www.linkedin.com/in/" + v.lstrip("/")
    return "https://github.com/" + v.lstrip("/")


def _contact_link(value: str, kind: str) -> str:
    """Devuelve un enlace Markdown [LinkedIn](url) o [GitHub](url)."""
    url = _contact_url(value, kind)
    if not url:
        return ""
    label = "LinkedIn" if kind == "linkedin" else "GitHub"
    return f"[{label}]({url})"


def build_contact_header(contact: dict) -> str:
    """
    Construye la cabecera final del CV con los datos de contacto.
    Se llama después de graph.invoke(), así que el auditor ya terminó y el
    LLM no vio estos datos en ningún momento.
    """
    c = {**CONTACT_PLACEHOLDERS, **contact}
    linkedin = _contact_link(contact.get("linkedin", ""), "linkedin") or CONTACT_PLACEHOLDERS["linkedin"]
    github = _contact_link(contact.get("github", ""), "github") or CONTACT_PLACEHOLDERS["github"]
    parts = [c.get("email", ""), c.get("telefono", "")]
    if c.get("ciudad"):
        parts.append(c["ciudad"])
    parts += [linkedin, github]
    line = " | ".join(p for p in parts if p)
    return f"# {c.get('nombre', '')}\n\n{line}\n\n---\n"


def build_llm(provider: str, model: str | None, temperature: float,
              base_url: str | None = None, num_ctx: int | None = None):
    """
    Crea y devuelve el objeto "chat model" de LangChain según el proveedor elegido.
    Es el único lugar del programa que conoce las diferencias entre proveedores;
    el resto del código los trata igual (todos exponen el método .invoke()).

    Parámetros:
        provider    : "openrouter", "groq", "gemini", "mistral", "anthropic"
                      (alias "claude") u "ollama".
        model       : nombre del modelo. Si es None se usa el modelo ligero por
                      defecto de ese proveedor (ver DEFAULT_MODELS):
                        openrouter -> anthropic/claude-haiku-5.5
                        groq       -> openai/gpt-oss-120b
                        gemini     -> gemini-3.5-flash-lite
                        mistral    -> mistral-small-2603
                        anthropic  -> claude-haiku-5-5
                        ollama     -> gemma4
        temperature : creatividad del modelo. 0 = muy determinista y literal;
                      valores altos = más variado/creativo. Para CVs conviene bajo
                      (0.2-0.4) para que no "invente"; para auditar, 0.
        base_url    : dirección del servidor Ollama (solo aplica a Ollama).
                      Por defecto http://localhost:11434.
        num_ctx     : tamaño de la "memoria" (contexto, en tokens) que Ollama reserva
                      para cada petición. Si es muy pequeño, Ollama CORTA en silencio
                      el inicio del prompt (tu CV base) y el resultado sale mal.
                      Solo aplica a Ollama. Recomendado: 16384 o más.

    Devuelve:
        Un objeto de LangChain con método .invoke(mensajes) -> respuesta.
    """
    provider = normalize_provider(provider)
    if provider not in DEFAULT_MODELS:
        sys.exit(f"Proveedor no soportado: {provider}. "
                 "Usa openrouter, groq, gemini, mistral, anthropic (claude) u ollama.")

    model = model or DEFAULT_MODELS[provider]

    if provider == "openrouter":
        # OpenRouter habla el protocolo de OpenAI: un solo cliente sirve para
        # cientos de modelos de distintos fabricantes (Claude, Gemini, Mistral...).
        from langchain_openai import ChatOpenAI

        api_key = load_api_key(provider)
        if not api_key:
            sys.exit("No se encontró la clave de OpenRouter: define OPENROUTER_API_KEY "
                     "o escríbela en el archivo .env (copia .env.example).")
        # Claude 5.x rechaza "temperature"; se omite solo para esos modelos.
        temp = None if model.startswith(("anthropic/", "claude")) else temperature
        return ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=temp,
            max_completion_tokens=4096,
            default_headers={"X-Title": "job_agent"},
        )

    if provider == "groq":
        # Groq también habla el protocolo de OpenAI. Su plan gratuito limita los
        # tokens por minuto (TPM), así que se reintenta con espera (retry-after)
        # cuando responde 429 en vez de fallar la oferta.
        from langchain_openai import ChatOpenAI

        api_key = load_api_key(provider)
        if not api_key:
            sys.exit("No se encontró la clave de Groq: define GROQ_API_KEY "
                     "o escríbela en el archivo .env (copia .env.example).")
        return ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
            temperature=temperature,
            max_completion_tokens=4096,
            max_retries=8,
        )

    if provider == "gemini":
        # Import dentro del if: así no necesitas tener instalada la librería de
        # un proveedor que no usas.
        from langchain_google_genai import ChatGoogleGenerativeAI

        # La clave de la API se lee del entorno o del archivo .env, nunca del código.
        api_key = load_api_key(provider)
        if not api_key:
            sys.exit("No se encontró la clave de Gemini: define GOOGLE_API_KEY "
                     "(o GEMINI_API_KEY) o escríbela en el archivo .env (copia .env.example).")
        return ChatGoogleGenerativeAI(
            model=model, temperature=temperature, api_key=api_key
        )

    if provider == "mistral":
        from langchain_mistralai import ChatMistralAI

        api_key = load_api_key(provider)
        if not api_key:
            sys.exit("No se encontró la clave de Mistral: define MISTRAL_API_KEY "
                     "o escríbela en el archivo .env (copia .env.example).")
        # max_tokens: un CV ocupa ~1-2k tokens; 4096 deja margen sin disparar coste.
        return ChatMistralAI(
            model=model, temperature=temperature, api_key=api_key,
            max_tokens=4096, max_retries=2,
        )

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        api_key = load_api_key(provider)
        if not api_key:
            sys.exit("No se encontró la clave de Claude: define ANTHROPIC_API_KEY "
                     "(o CLAUDE_API_KEY) o escríbela en el archivo .env (copia .env.example).")
        # max_tokens explícito: el valor por defecto (1024) cortaría el CV.
        # Ojo: los Claude 5.x (p. ej. claude-haiku-5-5) rechazan "temperature"
        # (usan el parámetro "effort"), así que no se lo enviamos.
        return ChatAnthropic(model=model, api_key=api_key, max_tokens=8192)

    # ollama (modelo local)
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=model,
        temperature=temperature,
        base_url=base_url or "http://localhost:11434",
        num_ctx=num_ctx,
    )


# ----------------------------------------------------------------------------
# FUNCIONES AUXILIARES PARA TRATAR LAS RESPUESTAS DEL LLM
# ----------------------------------------------------------------------------
def msg_text(msg) -> str:
    """
    Extrae el texto de la respuesta del LLM como un string limpio.

    Por qué existe: según el proveedor/versión, `msg.content` puede ser un string
    simple o una lista de "bloques" (texto, imágenes, etc.). Esta función unifica
    ambos casos para que el resto del código siempre reciba texto.

    Parámetros:
        msg : el mensaje que devuelve llm.invoke(...).

    Devuelve:
        Texto de la respuesta, sin espacios sobrantes al inicio/final.
    """
    content = msg.content
    if isinstance(content, str):          # caso simple: ya es texto
        return content.strip()
    parts = []
    for block in content:                 # caso lista de bloques
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts).strip()


def strip_fences(text: str) -> str:
    """
    Quita las "vallas" de código Markdown (```markdown ... ```) que algunos
    modelos añaden aunque se les pida que no. Así el CV queda limpio.

    Parámetros:
        text : texto devuelto por el LLM.

    Devuelve:
        El mismo texto sin la valla de apertura ni la de cierre.
    """
    text = re.sub(r"^```(?:markdown|md)?\s*", "", text.strip())  # valla de apertura
    return re.sub(r"\s*```$", "", text).strip()                  # valla de cierre


def parse_review(text: str) -> dict:
    """
    Convierte la respuesta del auditor (texto con JSON) en un diccionario Python.

    Es "tolerante a fallos": los modelos pequeños/locales a veces devuelven JSON
    roto o con texto extra. Si no se puede interpretar, se asume que todo está bien
    (ok=True) para no bloquear el proceso.

    Parámetros:
        text : respuesta cruda del auditor. Se espera algo como
               {"ok": false, "issues": ["inventó una certificación"]}

    Devuelve:
        dict con dos claves:
            "ok"     : bool, True si el CV es fiel al CV base.
            "issues" : lista de strings con los problemas detectados.
    """
    # Busca el primer bloque que empiece con { y termine con } (el JSON dentro del texto).
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return {"ok": True, "issues": []}
    try:
        data = json.loads(match.group(0))
        return {"ok": bool(data.get("ok", True)), "issues": list(data.get("issues", []))}
    except (json.JSONDecodeError, TypeError):
        return {"ok": True, "issues": []}


# ----------------------------------------------------------------------------
# VERIFICACIONES POR CÓDIGO (deterministas; no dependen de que el LLM obedezca)
# ----------------------------------------------------------------------------
# Niveles de dominio que el modelo tiende a agregar: "(Advanced)", "Expert in", etc.
LEVEL_RE = re.compile(
    r"\((?:advanced|expert|intermediate|beginner|avanzado|experto|intermedio|b[aá]sico)\)"
    r"|\bexpert in\b|\bexperto en\b|\bexpert\b(?!ise)|\bexperto\b(?!s)", re.I)
# Porcentajes: "15%", "15 %", "7,5 %"
PCT_RE = re.compile(r"\d+(?:[.,]\d+)?\s?%")

# Perfil Profesional: ~200 palabras con ±15% de margen (170-230).
PROFILE_TARGET_WORDS = 200
PROFILE_WORD_TOLERANCE = 0.15

# Encabezados de sección que se revisan (español e inglés, con variantes).
_PROFILE_HEADING_RE = re.compile(
    r"^(#{1,2})\s*.*\b(?:perfil|resumen|profile|summary|about)\b.*$",
    re.I | re.M)
_EXPERIENCE_HEADING_RE = re.compile(
    r"^(#{1,2})\s*.*\b(?:experiencia|experience)\b.*$",
    re.I | re.M)
_TECH_HEADING_RE = re.compile(
    r"^(#{1,2})\s*.*\b(?:tecnolog\w*|habilidad\w*|herramienta\w*|skill\w*|tech\w*)\b.*$",
    re.I | re.M)
_EDUCATION_HEADING_RE = re.compile(
    r"^(#{1,2})\s*.*\b(?:formaci[oó]n|educaci[oó]n|education)\b.*$",
    re.I | re.M)
_LANGUAGES_HEADING_RE = re.compile(
    r"^(#{1,2})\s*.*\b(?:idiomas?|languages?)\b.*$", re.I | re.M)

# Meses en español e inglés, completos y abreviados, para leer las fechas de cada cargo.
_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "jun": 6, "jul": 7, "ago": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12,
    "jan": 1, "apr": 4, "aug": 8, "dec": 12,
}
_MONTH_YEAR_RE = re.compile(
    r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\s+((?:19|20)\d{2})\b",
    re.I)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_PRESENT_RE = re.compile(
    r"\b(?:a la fecha|actualidad|presente|present|current|now|to date)\b", re.I)
_PRESENT = (9999, 12)   # fecha de término para el cargo actual


def _norm_pct(p: str) -> str:
    return p.replace(" ", "").replace(",", ".")


def _profile_text(cv_body: str) -> str:
    """Devuelve el texto del Perfil Profesional (sin su encabezado)."""
    m = _PROFILE_HEADING_RE.search(cv_body)
    if not m:
        return ""
    rest = cv_body[m.end():]
    stop = re.search(r"^(?:#{1,2}\s+\S|---\s*$)", rest, re.M)
    return rest[:stop.start()] if stop else rest


def _experience_text(cv_body: str) -> str:
    """Devuelve el texto de la sección Experiencia Laboral (sin su encabezado)."""
    m = _EXPERIENCE_HEADING_RE.search(cv_body)
    if not m:
        return ""
    level = len(m.group(1))
    rest = cv_body[m.end():]
    stop = re.search(rf"^#{{1,{level}}}\s+\S", rest, re.M)
    return rest[:stop.start()] if stop else rest


def looks_like_cv(text: str) -> bool:
    """
    Comprueba que el texto sea un CV completo y no el razonamiento del modelo
    ni una respuesta truncada. Exige las secciones obligatorias (Perfil,
    Tecnologías, Experiencia, Formación e Idiomas) y al menos un cargo.
    """
    required = (
        _PROFILE_HEADING_RE, _TECH_HEADING_RE, _EXPERIENCE_HEADING_RE,
        _EDUCATION_HEADING_RE, _LANGUAGES_HEADING_RE,
    )
    if not all(r.search(text) for r in required):
        return False
    experience = _experience_text(text)
    return bool(re.search(r"^#{2,3}\s+\S", experience, re.M))


def _parse_date_range(heading: str) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """
    Extrae (inicio, término) de un encabezado de cargo, como ((año, mes), (año, mes)).
    Acepta "Octubre 2024 – Octubre 2026: EMPRESA", "2018 – 2021: EMPRESA",
    "Octubre 2026 a la fecha: EMPRESA" y equivalentes en inglés.
    """
    date_part = heading.split(":", 1)[0]          # ignora años que aparezcan en la empresa
    dates = [
        (int(m.group(2)), _MONTHS[m.group(1).lower().rstrip(".")])
        for m in _MONTH_YEAR_RE.finditer(date_part)
    ]
    if not dates:                                 # encabezados con solo años
        dates = [(int(y), 1) for y in _YEAR_RE.findall(date_part)]
    if not dates:
        return None
    start = dates[0]
    end = dates[1] if len(dates) > 1 else (_PRESENT if _PRESENT_RE.search(date_part) else start)
    return start, end


def profile_word_issues(cv_body: str) -> List[str]:
    """Avisa si el Perfil Profesional se aleja de las ~200 palabras esperadas."""
    text = _profile_text(cv_body)
    if not text.strip():
        return ["Falta la sección Perfil Profesional (o su título no es reconocible)."]
    words = len(re.findall(r"\w+", text, flags=re.UNICODE))
    low = round(PROFILE_TARGET_WORDS * (1 - PROFILE_WORD_TOLERANCE))
    high = round(PROFILE_TARGET_WORDS * (1 + PROFILE_WORD_TOLERANCE))
    if low <= words <= high:
        return []
    return [
        f"El Perfil Profesional tiene {words} palabras; debe tener alrededor de "
        f"{PROFILE_TARGET_WORDS} (entre {low} y {high}). Ajusta su extensión sin "
        "inventar datos."
    ]


def experience_order_issues(cv_body: str) -> List[str]:
    """
    Avisa si los cargos no van del más reciente al más antiguo.

    Los cargos pueden solaparse, así que se acepta cualquiera de los dos criterios
    habituales, siempre que se use de forma consistente en todo el CV:
      - ordenados por fecha de INICIO descendente, o
      - ordenados por fecha de TÉRMINO descendente.
    """
    text = _experience_text(cv_body)
    if not text.strip():
        return ["Falta la sección Experiencia Laboral (o su título no es reconocible)."]
    entries = []
    for m in re.finditer(r"^#{2,3}\s+(.+?)\s*$", text, re.M):
        heading = m.group(1).strip()
        dates = _parse_date_range(heading)
        if dates is not None:
            entries.append((dates[0], dates[1], heading))
    if len(entries) < 2:
        return []
    by_start = all(cur[0] <= prev[0] for prev, cur in zip(entries, entries[1:]))
    by_end = all(cur[1] <= prev[1] for prev, cur in zip(entries, entries[1:]))
    if by_start or by_end:
        return []
    return [
        "La Experiencia Laboral no está en orden cronológico inverso. Ordena los cargos "
        "del más reciente al más antiguo, por fecha de INICIO o de TÉRMINO, y usa el "
        "mismo criterio en todo el CV."
    ]


def scrub_levels(cv_body: str, base_cv: str) -> str:
    """
    Quita los niveles de dominio que el CV base no respalda:
    "Python (Advanced)" -> "Python", "Expert in building..." -> "building...".
    """
    base_l = base_cv.lower()

    def repl(m):
        txt = m.group(0)
        term = txt.strip("() ").lower()
        # Si el CV base sí usa ese nivel, se deja; si no, se elimina.
        return txt if term in base_l else ""

    cleaned = LEVEL_RE.sub(repl, cv_body)
    return re.sub(r"[ \t]+([,.;:])", r"\1", re.sub(r"[ \t]{2,}", " ", cleaned))


def rule_based_issues(base_cv: str, cv_body: str) -> List[str]:
    """
    Problemas detectables sin LLM:
      - niveles de dominio ("Expert in", "(Advanced)") que el CV base no menciona
      - porcentajes que no aparecen en el CV base (cifras alteradas o inventadas)
      - Perfil Profesional fuera del rango de ~200 palabras
      - Experiencia Laboral que no va en orden cronológico inverso
    """
    issues, base_l = [], base_cv.lower()
    for m in LEVEL_RE.finditer(cv_body):
        term = m.group(0).strip("() ").lower()
        if term not in base_l:
            issues.append(f"Nivel de dominio no respaldado por el CV base: \"{m.group(0)}\". Elimínalo.")
    base_pcts = {_norm_pct(p) for p in PCT_RE.findall(base_cv)}
    for p in sorted({_norm_pct(x) for x in PCT_RE.findall(cv_body)}):
        if p not in base_pcts:
            issues.append(f"La cifra {p} no aparece en el CV base. Usa solo cifras del CV base, tal cual.")
    issues += profile_word_issues(cv_body)
    issues += experience_order_issues(cv_body)
    return issues


# ----------------------------------------------------------------------------
# GRAFO LANGGRAPH  (el "cerebro" del agente)
# ----------------------------------------------------------------------------
class CVState(TypedDict):
    """
    ESTADO del grafo: la "libreta compartida" que viaja por todos los pasos.
    Cada nodo lee de aquí lo que necesita y devuelve solo las claves que modifica.

    Claves:
        base_cv  : texto completo de tu cv_base.md (fuente de verdad). No cambia.
        job_text : texto de la oferta actual (todas las columnas de la fila). No cambia.
        analysis : resumen estructurado de la oferta, lo escribe analizar_oferta.
        cv_body  : cuerpo del CV (sin contacto), lo escribe/reescribe redactar_cv.
        issues   : lista de problemas del auditor. Vacía = CV aprobado.
        attempts : cuántas veces se ha redactado el CV (para limitar los reintentos).
    """
    base_cv: str
    job_text: str
    analysis: str
    cv_body: str
    issues: List[str]
    attempts: int


def build_graph(writer_llm, reviewer_llm, max_revisions: int):
    """
    Construye y compila el grafo con los tres nodos y sus conexiones.

    Se usan DOS modelos distintos (ambos creados con build_llm):
        writer_llm   -> REDACTOR: analiza la oferta y escribe el CV.
                        Por defecto, Nemotron Ultra 550B vía OpenRouter (gratis).
        reviewer_llm -> AUDITOR: revisa que el CV no invente nada.
                        Por defecto, Gemini 3.5 Flash Lite.

    Parámetros:
        writer_llm    : modelo que usan los nodos analizar_oferta y redactar_cv.
        reviewer_llm  : modelo que usa el nodo revisar.
        max_revisions : cuántas reescrituras extra se permiten si el auditor
                        encuentra problemas. 0 = nunca reescribir; 1 = una vez.

    Devuelve:
        Un grafo compilado; se ejecuta con graph.invoke(estado_inicial).
    """

    # ---- NODO 1 ------------------------------------------------------------
    def analizar_oferta(state: CVState) -> dict:
        """
        Pide al LLM un análisis estructurado de la oferta (requisitos, palabras
        clave ATS, responsabilidades). Ese análisis guía la redacción del CV.

        Lee del estado  : job_text
        Escribe al estado: analysis
        Modelo          : writer_llm (redactor)
        """
        resp = writer_llm.invoke(
            [SystemMessage(content=ANALYZE_SYSTEM), HumanMessage(content=state["job_text"])]
        )
        return {"analysis": msg_text(resp)}

    # ---- NODO 2 ------------------------------------------------------------
    def redactar_cv(state: CVState) -> dict:
        """
        Escribe el CV adaptado a la oferta usando SOLO el CV base.
        Si el auditor ya marcó problemas (state["issues"]), se los entrega junto
        con el borrador anterior para que los corrija (ciclo de mejora).

        Lee del estado  : base_cv, job_text, analysis, issues, cv_body, attempts
        Escribe al estado: cv_body (nuevo borrador), attempts (+1)
        Modelo          : writer_llm (redactor)
        """
        # Prompt de sistema: rol + CV base (la única fuente de verdad) + reglas.
        system = f"""Eres un redactor experto de CVs que maximiza las probabilidades de
entrevista sin faltar jamás a la verdad.

=== CV BASE DEL CANDIDATO (única fuente de verdad) ===
{state['base_cv']}

{WRITE_RULES}"""
        # Mensaje del usuario: la oferta y su análisis.
        user = f"""=== OFERTA DE EMPLEO ===
{state['job_text']}

=== ANÁLISIS DE LA OFERTA ===
{state['analysis']}
"""
        # Si venimos de una revisión fallida, se agregan los problemas y el borrador previo.
        if state["issues"]:
            user += (
                "\n=== CORRIGE ESTOS PROBLEMAS DETECTADOS EN TU BORRADOR ANTERIOR ===\n"
                + "\n".join(f"- {i}" for i in state["issues"])
                + f"\n\n=== BORRADOR ANTERIOR ===\n{state['cv_body']}\n"
            )
        # El LLM (sobre todo los modelos locales o gratuitos) a veces devuelve una
        # respuesta vacía, truncada o su razonamiento interno en vez del CV.
        # Se reintenta hasta 4 veces y, si aun así no hay un CV con la estructura
        # esperada, se conserva el borrador anterior (si existe) en vez de
        # guardar un archivo inválido.
        body = ""
        for _ in range(4):
            resp = writer_llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
            candidate = strip_fences(msg_text(resp))
            if candidate.strip():
                body = candidate
            if candidate.strip() and looks_like_cv(candidate):
                break
        if not looks_like_cv(body):
            if state["cv_body"].strip() and looks_like_cv(state["cv_body"]):
                # Había un borrador válido: se conserva y se avisa para revisión manual.
                return {
                    "cv_body": state["cv_body"],
                    "issues": list(state["issues"]) + [
                        "La reescritura no devolvió un CV con la estructura esperada; "
                        "se conservó el borrador anterior."
                    ],
                    "attempts": state["attempts"] + 1,
                }
            raise RuntimeError(
                "El LLM no devolvió un CV con la estructura esperada (Perfil Profesional "
                "y Experiencia Laboral); no se guardó el archivo."
            )
        body = scrub_levels(body, state["base_cv"])        # quita "(Advanced)" no respaldados
        body = render.normalize_markdown(body)              # repara la estructura si el LLM la ignoró
        return {"cv_body": body, "attempts": state["attempts"] + 1}

    # ---- NODO 3 ------------------------------------------------------------
    def revisar(state: CVState) -> dict:
        """
        Auditor en dos capas: (1) reglas por código (niveles de dominio, porcentajes,
        extensión del Perfil Profesional y orden cronológico de la Experiencia) y
        (2) auditor LLM que compara el CV generado con el CV base.

        Lee del estado  : base_cv, cv_body
        Escribe al estado: issues (lista vacía si todo está bien)
        Modelo          : reviewer_llm (auditor)
        """
        user = (
            f"=== CV BASE ===\n{state['base_cv']}\n\n"
            f"=== CV GENERADO ===\n{state['cv_body']}"
        )
        resp = reviewer_llm.invoke(
            [SystemMessage(content=REVIEW_SYSTEM), HumanMessage(content=user)]
        )
        review = parse_review(msg_text(resp))
        llm_issues = [] if review["ok"] else review["issues"]
        # Las reglas por código se suman al auditor LLM (el LLM local suele fallar al auditar)
        return {"issues": rule_based_issues(state["base_cv"], state["cv_body"]) + llm_issues}

    # ---- DECISIÓN (arista condicional) -------------------------------------
    def decidir(state: CVState) -> str:
        """
        Función de enrutamiento: decide a qué nodo ir después de "revisar".

        Regla: si hay problemas Y todavía quedan reintentos -> volver a
        "redactar_cv". En cualquier otro caso -> terminar (END).
        `attempts` ya cuenta la redacción inicial, por eso se compara con <=.

        Devuelve:
            El nombre del siguiente nodo ("redactar_cv") o END.
        """
        if state["issues"] and state["attempts"] <= max_revisions:
            return "redactar_cv"
        return END

    # ---- ENSAMBLAJE DEL GRAFO ---------------------------------------------
    g = StateGraph(CVState)                        # grafo que usa CVState como estado
    g.add_node("analizar_oferta", analizar_oferta) # registra cada nodo con un nombre
    g.add_node("redactar_cv", redactar_cv)
    g.add_node("revisar", revisar)
    g.add_edge(START, "analizar_oferta")           # inicio -> análisis
    g.add_edge("analizar_oferta", "redactar_cv")   # análisis -> redacción
    g.add_edge("redactar_cv", "revisar")           # redacción -> revisión
    # Tras revisar, decidir() elige: volver a redactar_cv o terminar.
    g.add_conditional_edges("revisar", decidir, {"redactar_cv": "redactar_cv", END: END})
    return g.compile()                             # congela el grafo para poder ejecutarlo


# ----------------------------------------------------------------------------
# BASE DE DATOS SQLITE
# ----------------------------------------------------------------------------
def fetch_rows(db_path: str, table: str, query: str | None):
    """
    Lee las ofertas de la base de datos y las entrega UNA POR UNA (generador).

    Parámetros:
        db_path : ruta al archivo .db de SQLite.
        table   : nombre de la tabla a leer (se usa si no das `query`).
        query   : consulta SQL opcional (ej: "SELECT * FROM jobs WHERE country='CL'").
                  Si se entrega, reemplaza a `table`. Útil para filtrar ofertas.

    Devuelve (con yield):
        Un diccionario por fila: {nombre_columna: valor, ...}.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row   # permite convertir cada fila a diccionario
    try:
        sql = query or f'SELECT * FROM "{table}"'
        for row in conn.execute(sql):
            yield dict(row)          # entrega una fila y "pausa" hasta que se pida la siguiente
    finally:
        conn.close()                 # siempre cierra la conexión, aunque haya errores


def row_to_text(row: dict) -> str:
    """
    Convierte una fila (diccionario) en texto plano legible para el LLM,
    una línea por columna con formato "columna: valor". Omite valores vacíos.

    Parámetros:
        row : fila de la base de datos como diccionario.

    Devuelve:
        Texto multilínea, por ejemplo:
            title: Data Scientist
            company: Acme
            description: Buscamos...
    """
    return "\n".join(f"{k}: {v}" for k, v in row.items() if v not in (None, ""))


def slugify(text: str, max_len: int = 40) -> str:
    """
    Convierte un texto en algo seguro para usar como nombre de archivo:
    reemplaza espacios y símbolos por "_" y lo recorta.

    Parámetros:
        text    : texto original (ej: "Data Scientist Sr. (Remoto)").
        max_len : largo máximo del resultado (por defecto 40 caracteres).

    Devuelve:
        Texto limpio (ej: "Data_Scientist_Sr_Remoto") o "sin_titulo" si queda vacío.
    """
    text = re.sub(r"[^\w\-]+", "_", str(text), flags=re.UNICODE).strip("_")
    return text[:max_len] or "sin_titulo"


# ----------------------------------------------------------------------------
# RESOLUCIÓN DE MODELOS (preset + flags)
# ----------------------------------------------------------------------------
def pick_model(explicit: str | None, provider: str, preset_provider: str,
               preset_model: str) -> str:
    """
    Decide qué modelo usar, en orden de prioridad:
        1. El nombre dado a mano (--model / --review-model).
        2. El modelo del preset, si el proveedor coincide con el del preset.
        3. El modelo ligero por defecto del proveedor (DEFAULT_MODELS).

    Parámetros:
        explicit         : modelo escrito por el usuario, o None.
        provider         : proveedor ya normalizado que se va a usar.
        preset_provider  : proveedor que propone el preset (normalizado).
        preset_model     : modelo que propone el preset.

    Devuelve:
        El nombre del modelo a usar.
    """
    if explicit:
        return explicit
    if provider == preset_provider:
        return preset_model
    return DEFAULT_MODELS[provider]


def resolve_llm_configs(args) -> dict:
    """
    Traduce los flags de la terminal a la pareja concreta de modelos.
    Regla: flag explícito > preset > modelo ligero por defecto del proveedor.

    Parámetros:
        args : el resultado de argparse (necesita preset, provider, model,
               review_provider, review_model, temperature y review_temperature).

    Devuelve:
        dict con:
            "preset"   : nombre del preset aplicado.
            "writer"   : {"provider", "model", "temperature"} del REDACTOR.
            "reviewer" : {"provider", "model", "temperature"} del AUDITOR.
    """
    preset_name = args.preset or "nemotron"
    preset = PRESETS[preset_name]

    # --- Redactor -----------------------------------------------------------
    w_provider = normalize_provider(args.provider or preset["provider"])
    w_model = pick_model(args.model, w_provider,
                         normalize_provider(preset["provider"]), preset["model"])

    # --- Auditor ------------------------------------------------------------
    # "same" = usar el mismo proveedor y modelo que el redactor.
    if (args.review_provider or "").strip().lower() == "same":
        r_provider = w_provider
        r_model = args.review_model or w_model
    else:
        r_provider = normalize_provider(args.review_provider or preset["review_provider"])
        r_model = pick_model(args.review_model, r_provider,
                             normalize_provider(preset["review_provider"]),
                             preset["review_model"])

    return {
        "preset": preset_name,
        "writer": {"provider": w_provider, "model": w_model,
                   "temperature": args.temperature},
        "reviewer": {"provider": r_provider, "model": r_model,
                     "temperature": args.review_temperature},
    }


# ----------------------------------------------------------------------------
# PROGRAMA PRINCIPAL
# ----------------------------------------------------------------------------
def main():
    """
    Orquesta todo: lee parámetros, valida el CV base, crea los dos LLM
    (redactor y auditor) y el grafo, y recorre la base de datos generando
    un archivo de CV por cada oferta.
    """

    # ---- 1. PARÁMETROS DE LÍNEA DE COMANDOS -------------------------------
    p = argparse.ArgumentParser(description="Genera un CV adaptado por cada oferta en SQLite.")

    # Elección de los modelos: REDACTOR (analiza + escribe) y AUDITOR (revisa)
    p.add_argument("--preset", choices=list(PRESETS), default=None,
                   help="Combinación predefinida de modelos. 'nemotron' (por defecto) = Nemotron "
                        "Ultra 550B gratis vía OpenRouter + Gemini Lite; 'openrouter' = Claude Haiku "
                        "5.5 vía OpenRouter (requiere créditos) + Gemini Lite; 'groq' = gpt-oss-120b "
                        "en Groq + Gemini Lite; 'cheap' = Gemini Lite "
                        "+ Mistral Small; 'local' = todo con Ollama; 'quality' = Gemini Flash + "
                        "Claude Haiku; 'claude' = ambos roles con Claude Haiku.")
    p.add_argument("--provider",
                   choices=["openrouter", "groq", "gemini", "mistral", "anthropic", "claude",
                            "ollama"],
                   default=None,
                   help="Proveedor del REDACTOR (analiza la oferta y escribe el CV). "
                        "Por defecto: openrouter (preset nemotron).")
    p.add_argument("--model", default=None,
                   help="Modelo del REDACTOR. Si se omite, se usa el modelo por defecto del "
                        "proveedor (anthropic/claude-haiku-5.5 vía openrouter, gemini-3.5-flash-lite, "
                        "mistral-small-2603, claude-haiku-5-5 o gemma4).")
    p.add_argument("--review-provider",
                   choices=["openrouter", "groq", "gemini", "mistral", "anthropic", "claude",
                            "ollama", "same"],
                   default=None,
                   help="Proveedor del AUDITOR (revisa el CV). 'same' = el mismo del redactor. "
                        "Por defecto: gemini (preset openrouter).")
    p.add_argument("--review-model", default=None,
                   help="Modelo del AUDITOR. Si se omite, se usa el modelo ligero del proveedor.")
    p.add_argument("--review-temperature", type=float, default=0.0,
                   help="Creatividad del AUDITOR (0 = lo más determinista; recomendado). "
                        "Claude 5.x no admite este parámetro: se ignora.")
    p.add_argument("--ollama-url", default="http://localhost:11434",
                   help="Dirección del servidor Ollama (aplica al rol que use Ollama).")
    p.add_argument("--num-ctx", type=int, default=16384,
                   help="Contexto en tokens para Ollama (aplica al rol que use Ollama). "
                        "Debe alcanzar para CV base + oferta + prompts; 16384 suele bastar.")
    p.add_argument("--temperature", type=float, default=0.3,
                   help="Creatividad del REDACTOR (0 = literal, 1 = muy creativo). "
                        "Se recomienda 0.2-0.4 para CVs. Claude 5.x no admite este "
                        "parámetro: se ignora.")

    # Entradas
    p.add_argument("--cv", default="cv_base.md",
                   help="Archivo con tu experiencia real (fuente de verdad del agente).")
    p.add_argument("--contact", default=CONTACT_FILE,
                   help="JSON local con tus datos de contacto (nombre, email, teléfono, "
                        "LinkedIn, GitHub). Se agrega al CV después de la revisión y "
                        "nunca se envía al LLM. Por defecto: contacto.secret.json.")
    p.add_argument("--db", required=True,
                   help="OBLIGATORIO. Ruta a la base SQLite con las ofertas.")
    p.add_argument("--table", default="jobs",
                   help="Tabla de la base de datos donde están las ofertas.")
    p.add_argument("--query",
                   help="Consulta SQL personalizada; reemplaza a --table (para filtrar filas).")

    # Nombres de columnas (solo se usan para nombrar los archivos de salida)
    p.add_argument("--id-col", default="id",
                   help="Columna con el identificador único de la oferta.")
    p.add_argument("--title-col", default="title",
                   help="Columna con el título del cargo.")

    # Salida y comportamiento
    p.add_argument("--out", default="output",
                   help="Carpeta donde se guardan los CVs generados.")
    p.add_argument("--max-revisions", type=int, default=1,
                   help="Cuántas veces puede reescribirse un CV si el auditor "
                        "detecta datos inventados (0 = ninguna).")
    p.add_argument("--formats", default="md,html",
                   help="Formatos de salida separados por coma: md, html, pdf. "
                        "html se abre en el navegador (Ctrl+P -> PDF); pdf requiere WeasyPrint.")
    p.add_argument("--overwrite", action="store_true",
                   help="Si se incluye, regenera CVs que ya existen. Si no, los omite.")
    args = p.parse_args()

    # ---- 2. CARGA Y VALIDACIÓN DEL CV BASE --------------------------------
    base_cv = Path(args.cv).read_text(encoding="utf-8")

    # Seguro anti-invención: si quedan marcas [CONFIRMAR ...] (cifras sin validar),
    # el programa se detiene para que no lleguen a un CV real.
    pendientes = re.findall(r"\[CONFIRMAR[^\]]*\]", base_cv)
    if pendientes:
        sys.exit(
            f"Tu CV base tiene {len(pendientes)} cifras sin confirmar ({', '.join(pendientes[:3])}...). "
            "Confirma, ajusta o elimina cada marca [CONFIRMAR ...] antes de generar CVs."
        )

    # ---- 3. PREPARACIÓN ----------------------------------------------------
    formats = {f.strip().lower() for f in args.formats.split(",") if f.strip()}
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)   # crea la carpeta de salida si no existe

    # Datos de contacto: se leen ahora, pero solo se usan al final del CV,
    # después de que el grafo termina su revisión (el LLM nunca los ve).
    contact = load_contact(args.contact)
    if contact:
        print(f"Contacto : cargado desde {args.contact}")
    else:
        print(f"Contacto : no se encontró {args.contact}; se usarán placeholders.")

    # Resuelve qué modelo redacta y cuál audita (flags > preset > por defecto).
    cfg = resolve_llm_configs(args)
    w, r = cfg["writer"], cfg["reviewer"]
    print(f"Preset   : {cfg['preset']}")
    print(f"Redactor : {PROVIDER_LABELS[w['provider']]} / {w['model']}")
    print(f"Auditor  : {PROVIDER_LABELS[r['provider']]} / {r['model']}")

    # Si a algún proveedor le falta la clave, build_llm aborta aquí con un
    # mensaje claro, antes de procesar ninguna oferta.
    writer_llm = build_llm(w["provider"], w["model"], w["temperature"],
                           args.ollama_url, args.num_ctx)
    reviewer_llm = build_llm(r["provider"], r["model"], r["temperature"],
                             args.ollama_url, args.num_ctx)
    graph = build_graph(writer_llm, reviewer_llm, args.max_revisions)

    # Contadores para el resumen final
    ok = failed = skipped = 0

    # ---- 4. BUCLE PRINCIPAL: UNA OFERTA = UN CV ---------------------------
    for idx, row in enumerate(fetch_rows(args.db, args.table, args.query), start=1):
        job_id = row.get(args.id_col, idx)   # si no existe la columna id, usa el nº de fila
        title = row.get(args.title_col, "")
        path = out_dir / f"cv_{job_id}_{slugify(title)}.md"

        # Reanudación: si el archivo ya existe y no pediste --overwrite, se salta.
        if path.exists() and not args.overwrite:
            print(f"[{idx}] omitido (ya existe): {path.name}")
            skipped += 1
            continue

        print(f"[{idx}] generando CV para: {title or job_id} ...")
        try:
            # Ejecuta el grafo completo (analizar -> redactar -> revisar [-> redactar...])
            # pasando el estado inicial. Devuelve el estado final.
            result = graph.invoke(
                {
                    "base_cv": base_cv,
                    "job_text": row_to_text(row),
                    "analysis": "",
                    "cv_body": "",
                    "issues": [],
                    "attempts": 0,
                }
            )
            # Si el LLM devolvió un cuerpo vacío (pasa con modelos locales cuando la
            # petición se corta), NO se guarda un CV "vacío" como si fuera válido.
            if not result["cv_body"].strip():
                raise RuntimeError("El LLM devolvió un CV vacío; no se guardó el archivo.")

            # Formato: "## Logros" dentro de un cargo -> "**Logros:**" (el redactor
            # a veces lo escribe como subtítulo aunque el prompt lo prohíbe).
            body = render.normalize_achievements(result["cv_body"])

            # Cabecera de contacto (fija) + cuerpo generado por el LLM.
            # La cabecera se agrega AQUÍ, después de graph.invoke() (que incluye
            # la revisión). El LLM no vio estos datos en ningún momento.
            content = build_contact_header(contact) + "\n" + body + "\n"

            # Si tras los reintentos el auditor aún ve problemas, se deja un
            # comentario HTML al final del archivo para que lo revises a mano.
            if result["issues"]:
                content += (
                    "\n<!-- REVISAR MANUALMENTE: el auditor detectó posibles problemas:\n"
                    + "\n".join(f"- {i}" for i in result["issues"]) + "\n-->\n"
                )
                print("     ⚠ con advertencias del auditor (ver comentario al final)")
            path.write_text(content, encoding="utf-8")
            # Formatos con diseño (html / pdf) junto al .md
            for extra in render.render(content, path.with_suffix(""), formats):
                print(f"     ✓ {extra}")
            print(f"     ✓ {path}")
            ok += 1
        except Exception as e:  # un fallo en una oferta no detiene el resto del lote
            print(f"     ✗ error: {e}")
            failed += 1

    # ---- 5. RESUMEN FINAL --------------------------------------------------
    print(f"\nListo. Generados: {ok} | Omitidos: {skipped} | Errores: {failed}")


# Este bloque hace que main() solo se ejecute al correr `python agent.py`,
# y no cuando otro archivo importe este módulo.
if __name__ == "__main__":
    main()
