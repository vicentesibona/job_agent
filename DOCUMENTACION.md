# Documentación del Sistema de Postulación Asistida

## 1. ¿Qué hace?

El sistema automatiza la preparación de postulaciones: **busca ofertas, las
guarda y genera un CV adaptado a cada una**. Después, un segundo modelo revisa
que el CV no invente nada y lo devuelve al redactor para corregirlo.

### 1.1 Flujo completo del sistema

```mermaid
flowchart LR
    A["linkedin_scraper.py<br/>ofertas públicas"] --> B[("empleos_santiago.db<br/>SQLite + CSV + JSON")]
    B --> C["agent.py<br/>redactor + auditor"]
    C --> D["output/<br/>cv_ID_titulo.md/.html/.pdf"]
    D --> E["app.py<br/>visor oferta vs CV"]
```

| Etapa | Archivo | Resultado |
|---|---|---|
| Buscar y guardar ofertas | `linkedin_scraper.py` | Base SQLite, CSV y JSON incrementales. |
| Adaptar el CV | `agent.py` (redactor) | Un CV por oferta, en el idioma de la oferta. |
| Auditar y corregir | `agent.py` (auditor) | Lista de problemas y reescritura si hace falta. |
| Agregar contacto y diseño | `agent.py` + `render.py` | `.md`, `.html` y opcionalmente `.pdf`. |
| Revisar y exportar | `app.py` | Comparación lado a lado y descarga. |

### 1.2 El agente generador de CVs

Por cada fila de la base, el agente genera un CV nuevo en Markdown adaptado a esa
oferta. El CV se escribe con **dos LLM**: uno **redactor** (Nemotron Ultra 550B
gratis vía OpenRouter por defecto) y otro **auditor** (Gemini por defecto), y se
construye **solo con tu experiencia real**, definida en `cv_base.md`. También
admite las APIs directas de Gemini, Mistral y Claude, y modelos locales con
Ollama.

> Para una explicación sin tecnicismos, ver [DESCRIPCION.md](DESCRIPCION.md).

## 2. Archivos del proyecto

| Archivo | Para qué sirve |
|---|---|
| `linkedin_scraper.py` | Busca ofertas públicas en LinkedIn y las guarda en SQLite, CSV y JSON. |
| `agent.py` | Todo el programa del agente: LLM, grafo, lectura de la base de datos y bucle principal. |
| `perfiles/<id>/cv_base.md` | Experiencia real del perfil. Es la **única fuente de verdad**: el agente no puede usar nada que no esté aquí. |
| `app.py` + `web/index.html` | Visor local que compara oferta original y CV generado, con exportación HTML/PDF. |
| `render.py` | Convierte el CV en Markdown a HTML/PDF con diseño (una columna, compatible con ATS). Cambia `ACCENT` para otro color. |
| `md2html.py` | Conversor independiente de Markdown o `.docx` a HTML autónomo. |
| `md2docx.py` | Conversor independiente de Markdown a Word (`.docx`). |
| `contador_tokens.py` | Mide tokens por oferta y por modelo sin modificar `agent.py`. |
| `diagrama_grafo.py` | Genera el diagrama PNG/Mermaid del grafo real. |
| `run.sh` / `run_app.sh` | Lanzadores que crean `venv/` e instalan dependencias si falta. |
| `requirements.txt` | Librerías a instalar con `pip install -r requirements.txt`. |
| `.env.example` | Plantilla versionada con los nombres de las claves de API (sin valores). |
| `.env` | Claves de API reales (ignorado por Git; se crea copiando `.env.example`). |
| `README.md` | Guía de instalación, ejecución y referencia rápida. |
| `DESCRIPCION.md` | Explicación no técnica del sistema. |
| `DOCUMENTACION.md` | Este documento. |
| `output/` | Carpeta que se crea sola; contiene un `.md` por oferta y sus versiones HTML/PDF. |

## 3. Conceptos clave (para un primer agente)

- **LLM (modelo de lenguaje):** el "cerebro" que escribe texto. Aquí se usan dos: uno que **redacta** (Nemotron Ultra 550B gratis vía OpenRouter por defecto) y otro que **audita** (Gemini por defecto); también puedes usar las APIs directas de Mistral/Claude o Gemma vía Ollama.
- **LangChain:** librería que da una interfaz común a distintos LLM. Gracias a ella, `llm.invoke(mensajes)` funciona igual con Gemini y con Ollama.
- **LangGraph:** librería para organizar un agente como un **grafo**: pasos (nodos) conectados por flechas (aristas). Permite ciclos, como "redactar → revisar → volver a redactar".
- **Nodo:** una función que hace un paso del trabajo.
- **Arista:** la flecha que dice qué nodo sigue. Puede ser fija o **condicional** (decide según el estado).
- **Estado (`CVState`):** un diccionario compartido que viaja por el grafo. Cada nodo lee lo que necesita y devuelve solo lo que cambia.
- **Prompt:** las instrucciones que se envían al LLM. Hay un prompt de *sistema* (rol y reglas) y uno de *usuario* (los datos concretos).

## 4. Flujo completo

### 4.1 Visión general (programa completo)

```mermaid
flowchart TD
    A[Ejecutas: python agent.py --db empleos.db ...] --> B[Leer parámetros de la terminal]
    B --> C[Leer cv_base.md]
    C --> D{¿Quedan marcas CONFIRMAR?}
    D -- Sí --> X[Detener con mensaje de error]
    D -- No --> E[Crear 2 LLM: redactor y auditor]
    E --> F[Compilar grafo LangGraph]
    F --> G[Abrir SQLite y leer fila siguiente]
    G --> H{¿Existe ya el CV de esa fila?}
    H -- Sí y sin --overwrite --> G
    H -- No --> I[Ejecutar el grafo con esa oferta]
    I --> J[Pegar cabecera de contacto + cuerpo del CV]
    J --> K[Guardar output/cv_ID_titulo.md]
    K --> L{¿Hay más filas?}
    L -- Sí --> G
    L -- No --> M[Mostrar resumen final]
```

### 4.2 El grafo (lo que ocurre dentro de cada oferta)

```mermaid
flowchart LR
    S((START)) --> N1[analizar_oferta · redactor]
    N1 --> N2[redactar_cv · redactor]
    N2 --> N3[revisar · auditor]
    N3 -->|issues y attempts <= max_revisions| N2
    N3 -->|sin issues o sin reintentos| E((END))
```

### 4.3 Qué hace cada nodo

El **redactor** (Nemotron Ultra 550B gratis vía OpenRouter por defecto) ejecuta `analizar_oferta` y `redactar_cv`; el **auditor** (Gemini 3.5 Flash Lite por defecto) ejecuta `revisar`.

| Nodo | Modelo | Entrada (lee del estado) | Qué hace el LLM | Salida (escribe al estado) |
|---|---|---|---|---|
| `analizar_oferta` | Redactor | `job_text` | Extrae cargo, requisitos, palabras clave ATS, responsabilidades e idioma. | `analysis` |
| `redactar_cv` | Redactor | `base_cv`, `job_text`, `analysis`, y si hay reintento: `issues` + `cv_body` previo | Escribe el CV usando solo el CV base y las reglas anti-invención. | `cv_body`, `attempts + 1` |
| `revisar` | Auditor | `base_cv`, `cv_body` | Actúa de auditor: compara y responde en JSON `{"ok": ..., "issues": [...]}`. | `issues` (vacía si todo OK) |

### 4.4 Cómo evoluciona el estado (ejemplo con un reintento)

| Momento | `analysis` | `cv_body` | `issues` | `attempts` |
|---|---|---|---|---|
| Estado inicial | vacío | vacío | `[]` | 0 |
| Tras `analizar_oferta` | análisis de la oferta | vacío | `[]` | 0 |
| Tras `redactar_cv` (1.ª vez) | igual | borrador 1 | `[]` | 1 |
| Tras `revisar` (falla) | igual | borrador 1 | `["inventó una certificación"]` | 1 |
| `decidir`: hay issues y `1 <= max_revisions(1)` | vuelve a `redactar_cv` | | | |
| Tras `redactar_cv` (2.ª vez) | igual | borrador 2 (corregido) | `["inventó..."]` | 2 |
| Tras `revisar` (OK) | igual | borrador 2 | `[]` | 2 |
| `decidir`: sin issues | **END** | | | |

Si tras agotar los reintentos el auditor aún ve problemas, el flujo termina igual y el archivo incluye al final un comentario `<!-- REVISAR MANUALMENTE ... -->`.

### 4.5 Por qué dos modelos distintos

El redactor y el auditor pueden usar modelos de proveedores diferentes. La razón
principal es **evitar el sesgo de autoevaluación**: si un modelo revisa el texto
que acaba de escribir, tiende a validar sus propias decisiones, incluso cuando
inventó una cifra o exageró una habilidad. Un segundo modelo, entrenado con otros
datos y con otro criterio, detecta mejor esos errores.

La separación también permite optimizar coste y calidad:

- redactar con un modelo creativo y barato;
- auditar con un modelo más estricto, determinista y bueno devolviendo JSON.

Se puede usar el mismo modelo en ambos roles con `--review-provider same`, o
trabajar completamente en local con Ollama cuando la privacidad o el coste sean
prioritarios.

### 4.6 Reglas de redacción del CV

Las reglas viven en `WRITE_RULES` (`agent.py`) y el auditor las conoce en
`REVIEW_SYSTEM`. En resumen:

**Fechas y estructura de cada cargo**

```markdown
## Octubre 2024 – Octubre 2026: ACCENTURE (CODELCO)
**DATA SCIENTIST SENIOR**

Descripción breve del rol y su responsabilidad general.

**Logros:**

- Reto → Acción → Resultado.
```

- **Fecha en formato mes-año** (`Mes AAAA – Mes AAAA`); para el cargo actual,
  `a la fecha`.
- **Empresa** en el encabezado del cargo y **puesto** en mayúsculas debajo.
- **Descripción** de una o dos líneas con la responsabilidad general.
- **Logros** en formato **Reto → Acción → Resultado**: cuál era la situación o
  problema de partida, qué se hizo y con qué técnica o herramienta, y qué
  resultado o impacto medible se obtuvo. Las cifras se copian exactamente del
  CV base.

**Otras reglas**

- Orden cronológico inverso: primero el cargo más reciente.
- Mismo idioma que la oferta, incluidos los títulos de sección.
- Todo el CV en **primera persona** ("Implementé", "Gestioné", "Me encuentro"):
  el redactor convierte a primera persona lo que en el CV base esté en tercera
  persona, y el auditor marca cualquier resto de tercera persona para que se corrija.
- Perfil Profesional de unas 200 palabras, con evidencia concreta para la oferta.
- Formación Académica: cada título con título, institución y años; si el CV base
  trae áreas, contenidos, cursos, proyectos, tesis o distinciones, se amplía con
  1-3 viñetas breves debajo (los diplomados y cursos de formación complementaria
  van dentro de esta misma sección).
- Máximo aproximado de dos páginas, sin tablas, imágenes ni HTML.
- Solo hechos del CV base; se permite reformular, priorizar y omitir, pero no
  inventar.
- Sin niveles de dominio ("Advanced", "Expert") que el CV base no respalde.
- Las tecnologías equivalentes se muestran como
  `GCP (alternativa a AWS)`, nunca como experiencia directa. No se permiten
  equivalencias redundantes o genéricas (p. ej. `SQL (alternativa a SQL)` o
  `Python (alternativa a herramientas de IA generativa)`): el código las elimina
  automáticamente y el auditor también las marca.

## 5. Referencia de funciones

| Función | Qué hace | Parámetros | Devuelve |
|---|---|---|---|
| `build_llm` | Crea el modelo según el proveedor. Único lugar que distingue OpenRouter, Groq, Gemini, Mistral, Claude y Ollama. | `provider`, `model`, `temperature`, `base_url`, `num_ctx` | Objeto chat de LangChain |
| `load_api_key` | Busca la clave del proveedor en variables de entorno, en `.env` y (por compatibilidad) en `.venv`. | `provider` | `str` o `None` |
| `resolve_llm_configs` | Traduce flags y preset a la pareja redactor/auditor. | `args` | `dict` con `writer` y `reviewer` |
| `msg_text` | Extrae el texto de la respuesta del LLM (sea string o lista de bloques). | `msg` | `str` |
| `strip_fences` | Quita las vallas ```` ``` ```` que el modelo a veces añade. | `text` | `str` |
| `parse_review` | Interpreta el JSON del auditor; si falla, asume `ok=True`. | `text` | `dict` con `ok` e `issues` |
| `CVState` | Define la forma del estado compartido del grafo. | , | , |
| `build_graph` | Define nodos, aristas y la decisión; compila el grafo. | `writer_llm`, `reviewer_llm`, `max_revisions` | Grafo ejecutable |
| `analizar_oferta` / `redactar_cv` / `revisar` | Los tres nodos (definidos dentro de `build_graph`). | `state` | `dict` con claves a actualizar |
| `decidir` | Arista condicional: reintentar o terminar. | `state` | `"redactar_cv"` o `END` |
| `fetch_rows` | Lee la base SQLite y entrega una fila a la vez. | `db_path`, `table`, `query` | Generador de `dict` |
| `row_to_text` | Convierte una fila en texto `columna: valor`. | `row` | `str` |
| `slugify` | Limpia un texto para usarlo en un nombre de archivo. | `text`, `max_len` | `str` |
| `main` | Orquesta todo el programa. | (lee la terminal) | , |

## 6. Referencia de parámetros de la terminal

| Parámetro | Obligatorio | Por defecto | Qué hace |
|---|---|---|---|
| `--db` | **Sí** | , | Ruta a la base SQLite con las ofertas. |
| `--preset` | No | `nemotron` | Combinación de modelos: `nemotron` (Nemotron Ultra 550B gratis vía OpenRouter + Gemini Lite), `groq` (gpt-oss-120b en Groq + Gemini Lite), `openrouter` (Claude Haiku 5.5 vía OpenRouter, requiere créditos, + Gemini Lite), `cheap` (Gemini Lite + Mistral Small), `local` (todo Ollama), `quality` (Gemini Flash + Claude Haiku), `claude` (Claude Haiku en ambos roles). |
| `--provider` | No | `openrouter` | Proveedor del **redactor**: `openrouter`, `groq`, `gemini`, `mistral`, `anthropic` (alias `claude`) u `ollama`. |
| `--model` | No | según proveedor | Modelo del **redactor** (`nvidia/nemotron-3-ultra-550b-a55b:free`, `anthropic/claude-haiku-5.5`, `gemini-3.5-flash-lite`, `mistral-small-2603`, `claude-haiku-5-5` o `gemma4`). |
| `--review-provider` | No | `gemini` | Proveedor del **auditor**; `same` = el mismo del redactor. |
| `--review-model` | No | según proveedor | Modelo del **auditor**. |
| `--review-temperature` | No | `0.0` | Creatividad del auditor (0 = lo más determinista; recomendado). Claude 5.x no lo admite: se ignora. |
| `--ollama-url` | No | `http://localhost:11434` | Dirección del servidor Ollama (para el rol que lo use). |
| `--num-ctx` | No | `16384` | Contexto (tokens) que Ollama reserva por petición. Si es muy bajo, recorta tu CV base en silencio. Solo Ollama. |
| `--formats` | No | `md,html` | Formatos de salida: `md`, `html`, `pdf` (separados por coma). `html` se abre en el navegador y se guarda como PDF con Ctrl+P. `pdf` directo requiere WeasyPrint. |
| `--temperature` | No | `0.3` | Creatividad del **redactor**: 0 literal, 1 muy creativo. Para CVs, 0.2 a 0.4. Claude 5.x no lo admite: se ignora. |
| `--cv` | No | `cv_base.md` | Archivo con tu experiencia real. |
| `--contact` | No | `contacto.secret.json` | JSON local con nombre, email, teléfono, LinkedIn y ciudad; GitHub es opcional. Se agrega **después** de la revisión y nunca se envía al LLM. |
| `--table` | No | `jobs` | Tabla con las ofertas. |
| `--query` | No | , | SQL propio (reemplaza a `--table`); sirve para filtrar. |
| `--id-col` | No | `id` | Columna para identificar la oferta en el nombre del archivo. |
| `--title-col` | No | `title` | Columna con el cargo, también para el nombre del archivo. |
| `--out` | No | `output` | Carpeta de salida. |
| `--max-revisions` | No | `1` | Reescrituras permitidas si el auditor encuentra problemas. |
| `--overwrite` | No | desactivado | Sobrescribe el CV base existente (sin sufijo de versión). |
| `--new-version` | No | desactivado | Si ya existe un CV para la oferta, guarda una versión nueva (`_v2`, `_v3`, …) sin borrar las anteriores. |
| `--profile-dir` | No | carpeta del script | Carpeta del perfil: lee `contacto.app.json`, `contacto.secret.json` y (por defecto) `cv_base.md` de ahí. |

Otros ajustes (no son parámetros de la terminal):
- **Perfiles**: la app web maneja perfiles en `perfiles/<id>/` (CV base, contacto, base SQLite, postulaciones, `output/` y `logs/`). El índice `perfiles/perfiles.json` guarda el perfil activo global y la configuración de cada uno (keywords/ubicación/límite de búsqueda y modelos de CV). Se gestionan desde **Configuración** (`/configuracion`); `agent.py` recibe `--profile-dir` para leer contacto y CV base del perfil. La primera vez que arranca la app, si encuentra los datos sueltos de la raíz, los migra automáticamente a un perfil.
- Variables de entorno `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `GOOGLE_API_KEY`, `MISTRAL_API_KEY` y `ANTHROPIC_API_KEY` (o `CLAUDE_API_KEY`): claves de cada proveedor. También puedes escribirla en `.env` (copia `.env.example`); ese archivo está ignorado por Git. El antiguo archivo `.venv` se sigue leyendo por compatibilidad, pero está obsoleto.
- Archivo `contacto.secret.json` (ignorado por Git): tus datos de contacto. Ejemplo:
  ```json
  {
    "nombre": "Tu Nombre",
    "email": "tu@email.com",
    "telefono": "+56 9 1234 5678",
    "linkedin": "linkedin.com/in/tu-usuario",
    "github": "github.com/tu-usuario",
    "ciudad": "Santiago, Chile"
  }
  ```
  LinkedIn y GitHub se convierten en enlaces clicables. Aceptan la URL completa
  (`https://...`), el dominio (`linkedin.com/in/usuario`) o solo el usuario
  (`usuario`).
- Constantes `ANALYZE_SYSTEM`, `WRITE_RULES`, `REVIEW_SYSTEM`: los prompts. Aquí cambias el "comportamiento" del agente.

## 7. Mecanismos de seguridad y secretos

1. **Marcas `[CONFIRMAR ...]`:** si quedan en `cv_base.md`, el programa no arranca. Evita enviar cifras sin validar.
2. **Reglas anti-invención** en `WRITE_RULES`: el redactor solo puede usar hechos del CV base.
3. **Auditor (`revisar`):** segundo paso que compara el CV con el CV base y pide correcciones. Suma reglas automáticas por código (porcentajes no respaldados, extensión del perfil, orden cronológico y niveles de dominio).
4. **Contacto secreto y fuera del LLM:** `contacto.secret.json` está en `.gitignore`; el agente lo lee y pega la cabecera **después** de `graph.invoke()` (incluida la revisión), así que el modelo nunca ve ni modifica nombre, email, teléfono, LinkedIn o ciudad.
5. **Claves de API fuera del prompt:** las claves de OpenRouter, Groq, Gemini, Mistral, Anthropic o Claude viven en variables de entorno o en `.env` (ignorado por Git). El programa las usa para autenticarse, pero **nunca forman parte del texto que se envía al modelo**. El archivo `.venv` se acepta solo por compatibilidad.
6. **Aviso manual:** si persisten problemas, el archivo los deja anotados al final.
7. **Tolerancia a fallos:** un error en una oferta no detiene el lote, y las ofertas ya generadas se omiten al relanzar.
8. **Opción local:** con `--preset local` (Ollama), ni la oferta ni el CV base salen del computador.
9. **Sin envío automático:** el sistema no postula ni envía correos; solo prepara el CV para revisión humana.
10. **Permisos locales:** en máquinas compartidas, restringe el acceso con `chmod 600 .env contacto.secret.json` y evita compartir la carpeta `output/`.

## 8. Cómo ejecutarlo

`venv/` es local y no se versiona. Los scripts `./run.sh` y `./run_app.sh` crean
el entorno e instalan `requirements.txt` automáticamente si no existe. Para
hacerlo a mano:

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Copia `.env.example` a `.env` o exporta las claves. Ejemplos:

```bash
# Por defecto (preset nemotron): Nemotron Ultra 550B gratis redacta + Gemini Lite audita
export OPENROUTER_API_KEY="sk-or-v1-..."
export GOOGLE_API_KEY="tu_clave"
python agent.py --db empleos.db --table jobs

# gpt-oss-120b en Groq (plan gratuito, 1000 peticiones/día)
export GROQ_API_KEY="gsk_..."
python agent.py --preset groq --db empleos.db --table jobs

# Claude Haiku 5.5 vía OpenRouter (requiere créditos comprados)
python agent.py --preset openrouter --db empleos.db --table jobs

# Alternativa sin OpenRouter (preset cheap): Gemini Lite + Mistral Small
export MISTRAL_API_KEY="tu_clave"
python agent.py --preset cheap --db empleos.db --table jobs

# Todo local con Ollama (sin claves ni coste por token)
ollama pull gemma4
python agent.py --preset local --db empleos.db --table jobs

# Claude Haiku en ambos roles (o solo como auditor con --preset quality)
export ANTHROPIC_API_KEY="tu_clave"
python agent.py --preset claude --db empleos.db --table jobs

# Mezclas puntuales
python agent.py --review-provider same --db empleos.db --table jobs   # mismo modelo en ambos roles
python agent.py --provider gemini --review-provider ollama --db empleos.db --table jobs

# Con nombres de columna propios y filtro
python agent.py --db empleos.db --query "SELECT * FROM ofertas WHERE pais='CL'" \
    --id-col oferta_id --title-col cargo
```

## 9. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| "cifras sin confirmar" | Quedan marcas `[CONFIRMAR ...]` en `cv_base.md`. | Confirma, corrige o elimina cada una. |
| "venv/bin/python: No such file or directory" | `venv/` es local y no se comparte. | Ejecuta `./run.sh` o `./run_app.sh` (lo crean solo), o crea el entorno a mano con `python3 -m venv venv`. |
| "No se encontró la clave de Gemini" | Falta `GOOGLE_API_KEY`. | Expórtala o escríbela en `.env`. |
| "No se encontró la clave de Groq" | Falta `GROQ_API_KEY` (el preset `groq` la usa para redactar). | Expórtala o escríbela en `.env`; o usa `--preset nemotron`/`cheap`. |
| "No se encontró la clave de OpenRouter" | Falta `OPENROUTER_API_KEY` (el preset por defecto lo usa para redactar). | Expórtala o escríbela en `.env`; o usa `--preset cheap`/`local`. |
| "No se encontró la clave de Mistral" | Falta `MISTRAL_API_KEY` (el preset `cheap` usa Mistral para auditar). | Expórtala, escríbela en `.env`, usa `--preset local` o `--review-provider same`. |
| "No se encontró la clave de Claude" | Falta `ANTHROPIC_API_KEY`. | Expórtala o escríbela en `.env`. |
| OpenRouter responde **402 Insufficient credits** | La cuenta no tiene créditos comprados (los modelos de pago no están disponibles). | Compra créditos en https://openrouter.ai/settings/credits o usa `--preset cheap` / modelos `:free`. |
| Mistral responde **429 rate_limited** | La cuenta no tiene cupo: `x-ratelimit-limit-req-minute: 0`. | Activa el plan gratuito (Experiment) o añade facturación en console.mistral.ai. Mientras tanto: `--preset claude` o `--review-provider same`. |
| Aviso "temperature will be ignored" con Gemini 3.5 Lite | Ese modelo usa parámetros de muestreo fijos. | Es normal; el CV se genera igual y no afecta al resultado. |
| Error de conexión con Ollama | Ollama no está corriendo o el modelo no está descargado. | Abre Ollama y ejecuta `ollama pull <modelo>`. |
| Los nombres de archivo salen `cv_1_sin_titulo` | La columna del título no se llama `title`. | Usa `--title-col`. |
| El CV ignora partes de tu experiencia (Ollama) | El contexto es muy pequeño y Ollama cortó el prompt. | Sube `--num-ctx` (ej. 32768) si tu GPU/RAM lo permite. |
| CV genérico o con poco detalle | `cv_base.md` es escaso. | Agrega más detalle y logros reales. |
| Siempre aparece el aviso del auditor con Gemma | El modelo local es débil para auditar o devuelve JSON malo. | Usa un preset con modelos distintos (por ejemplo `nemotron` o `cheap`) para el lote final, o revisa a mano. |

## 10. Ideas para ampliar el agente (siguientes pasos de aprendizaje)

- Agregar un nodo que puntúe la compatibilidad CV–oferta (0 a 100) y descarte las ofertas con baja coincidencia.
- Generar también una carta de presentación como un cuarto nodo.
- Integrar `md2docx.py` en el flujo de `agent.py` para exportar Word automáticamente (hoy existe como conversor independiente).
- Usar `with_structured_output` (con Gemini) para que el auditor devuelva JSON garantizado.
- Guardar en SQLite el estado de cada oferta (generada, revisada, postulada).

## 11. Diseño y contenido del CV (módulo `render.py`)

**Cómo funciona:** el LLM escribe Markdown con una estructura fija (`WRITE_RULES`) y `render.py` le aplica el diseño. Por eso no hay que cambiar el diseño en cada CV. `render.normalize_markdown()` repara la estructura cuando el modelo no respeta exactamente el formato.

La estructura que el redactor debe respetar:

| Markdown | Se ve como |
|---|---|
| `# Sección` | Título de sección en mayúsculas, con línea inferior. |
| `## Mes AAAA – Mes AAAA: EMPRESA` | Encabezado del cargo con la empresa. |
| `**[CARGO]**` | Puesto en mayúsculas, debajo de la empresa. |
| Párrafo breve + `**Logros:**` + viñetas | Descripción del rol y logros en formato Reto → Acción → Resultado. |
| `# [NOMBRE]` + línea de contacto | Cabecera agregada después de la revisión (nunca por el LLM). |

Las viñetas de logros siguen la fórmula **Reto → Acción → Resultado**: situación
o problema de partida, qué se hizo y con qué técnica, y resultado o impacto
medible. Las cifras se mantienen exactamente como están en `cv_base.md`. También
se prohíben niveles de dominio ("Advanced", "Expert") y habilidades que no estén
en el CV base; el auditor y las reglas automáticas los marcan.

**PDF directo:** `pip install weasyprint`. En Windows exige instalar GTK; si te da problemas, usa `--formats md,html` y guarda el HTML como PDF desde el navegador (Ctrl+P). El diseño es de una columna, sin tablas ni imágenes, para que los sistemas ATS lo lean bien. Para Word está `md2docx.py`.
