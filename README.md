# Sistema de postulación asistida por IA

Este proyecto automatiza la parte repetitiva de buscar trabajo: **rastrea ofertas
públicas de LinkedIn, las guarda en una base local y genera un CV adaptado a cada
una con dos modelos de lenguaje**. Uno redacta y otro audita; si el auditor
encuentra invenciones o exageraciones, el redactor corrige y se repite el ciclo.
El resultado se revisa y se exporta a HTML o PDF desde una app local.

El sistema está pensado para roles de **Ciencia de Datos, Data Science, Business
Intelligence e Inteligencia de Negocios** en Santiago de Chile, aunque los
criterios de búsqueda y las columnas de la base son configurables.

> ¿Buscas una explicación sin tecnicismos? Lee **[DESCRIPCION.md](DESCRIPCION.md)**.
> Para el detalle del agente, el grafo y todos los parámetros, ver
> **[DOCUMENTACION.md](DOCUMENTACION.md)**.

---

## 🧭 Cómo funciona

```mermaid
flowchart LR
    A[LinkedIn] -->|scraping| B[(SQLite<br/>empleos)]
    B --> C[Agente redactor<br/>analiza + adapta el CV]
    C --> D[Agente auditor<br/>revisa veracidad y formato]
    D -->|hay problemas| C
    D -->|aprobado| E[CV en output/<br/>.md + .html + .pdf]
    E --> F[Visor local<br/>oferta vs CV]
```

1. **Buscar y guardar** (`linkedin_scraper.py`): recorre ofertas públicas sin
   credenciales y las guarda de forma incremental en SQLite, CSV y JSON.
2. **Adaptar** (`agent.py`): por cada oferta, el redactor analiza el cargo y
   reescribe el CV usando solo la experiencia real del `cv_base.md` del perfil activo.
3. **Auditar y corregir** (`agent.py`): un segundo modelo compara el CV con el
   CV base, marca problemas y devuelve el borrador al redactor.
4. **Revisar y exportar** (`app.py`): compara oferta y CV lado a lado y permite
   descargar HTML o PDF.

---

## ⚙️ Requisitos e instalación

`venv/` es un entorno **local**: está ignorado por Git y no se comparte.
`requirements.txt` es la fuente de verdad de las dependencias. Los scripts
`run.sh` y `run_app.sh` crean el entorno automáticamente si no existe.

Creación manual:

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Dependencias principales: `langchain-core`, `langgraph`, los conectores de
LangChain para cada proveedor, `requests`, `beautifulsoup4`, `markdown`,
`python-docx` y, opcionalmente, `weasyprint` para generar PDF directo.

> No subas `venv/`, `.env`, `.venv` ni `contacto.secret.json` al repositorio.
> Ya están excluidos por `.gitignore`.

---

## 1. 🔎 Buscar y guardar ofertas (`linkedin_scraper.py`)

Busca y extrae automáticamente ofertas de empleo desde LinkedIn **sin requerir
credenciales ni iniciar sesión**, enfocado en el mercado laboral de Santiago de
Chile para las áreas de:

- **Científico de Datos**
- **Data Scientist**
- **Business Intelligence (BI)**
- **Inteligencia de Negocios**

Los datos se guardan de forma **incremental en una base de datos local SQLite**
y, adicionalmente, se exportan a **CSV** y **JSON**.

### Datos extraídos por cada empleo

| Campo | Tipo | Descripción |
| :--- | :--- | :--- |
| `identificador` | `TEXT (PK)` | ID único de la vacante en LinkedIn (ej. `4479227139`). |
| `empleo` | `TEXT` | Título del cargo o publicación. |
| `empresa` | `TEXT` | Nombre de la empresa u organización contratante. |
| `ubicacion` | `TEXT` | Ubicación geográfica (ej. *Gran Santiago, Región Metropolitana*). |
| `url` | `TEXT` | Enlace directo a la oferta de trabajo en LinkedIn. |
| `fecha_creacion` | `TEXT (ISO)` | Fecha de publicación o creación del empleo en formato `YYYY-MM-DD` (ej. `2026-10-14`). |
| `fecha_publicacion_texto` | `TEXT` | Texto original relativo mostrado por LinkedIn (ej. *Hace 16 horas* o *1 week ago*). |
| `responsabilidades` | `TEXT` | Funciones, tareas y responsabilidades detectadas automáticamente. |
| `requisitos` | `TEXT` | Calificaciones, tecnologías y requisitos detectados. |
| `descripcion` | `TEXT` | Texto completo y limpio de la oferta laboral. |
| `nivel_experiencia` | `TEXT` | Nivel de experiencia (*Sin experiencia*, *Entry level*, *Mid-Senior*, etc.). |
| `tipo_empleo` | `TEXT` | Tipo de contrato o jornada (*Jornada completa*, *Contrato*, etc.). |
| `funcion_laboral` | `TEXT` | Área o función laboral declarada. |
| `industrias` | `TEXT` | Sector industrial de la empresa. |
| `num_postulantes` | `TEXT` | Número aproximado de solicitudes registradas. |
| `criterio_busqueda` | `TEXT` | Palabra clave con la que fue localizado el puesto. |
| `fecha_extraccion` | `TEXT` | Timestamp del momento de extracción (`YYYY-MM-DD HH:MM:SS`). |

### Base de datos local (SQLite)

El scraper usa SQLite (incluido por defecto en Python) y guarda en
`empleos_santiago.db`:

- **Guardado incremental e inmediato**: cada empleo se guarda al momento de ser
  descargado. Si detienes el script (`Ctrl+C`) o hay un fallo de red, no pierdes
  nada.
- **Deduplicación automática (UPSERT)**: `identificador` es clave primaria, así
  que ejecutar el script varias veces no duplica ofertas; solo actualiza los
  datos más recientes.
- **Consultas SQL directas**: puedes consultar la base desde Python, DBeaver,
  SQLite Viewer o la terminal:

```bash
sqlite3 empleos_santiago.db \
  "SELECT fecha_creacion, empleo, empresa FROM empleos ORDER BY fecha_creacion DESC LIMIT 10;"
```

### Formas de ejecución

**Opción 1: script lanzador (recomendado).** Usa el entorno virtual sin
activarlo a mano. Si `venv/` no existe, lo crea e instala las dependencias:

```bash
./run.sh                  # ejecución por defecto (100 ofertas)
./run.sh --limit 50
./run.sh --stats
```

**Opción 2: activar el entorno virtual:**

```bash
source venv/bin/activate
python linkedin_scraper.py
```

Esto crea automáticamente:

1. `empleos_santiago.db` — base de datos SQLite local.
2. `empleos_santiago.csv` — CSV con UTF-8 BOM para Excel.
3. `empleos_santiago.json` — JSON estructurado.

### Ver estadísticas

Para inspeccionar rápidamente las ofertas ya almacenadas sin volver a scrapear:

```bash
python3 linkedin_scraper.py --stats
```

### Opciones de línea de comandos

```bash
# Recolectar 50 empleos
python3 linkedin_scraper.py --limit 50

# Cambiar nombre base de los archivos generados
python3 linkedin_scraper.py --limit 100 --output mis_empleos

# Especificar una ruta o nombre personalizado para la base SQLite
python3 linkedin_scraper.py --db mi_base_datos.db

# Guardar ÚNICAMENTE en la base de datos (sin generar CSV ni JSON)
python3 linkedin_scraper.py --no-csv --no-json

# Ajustar el retardo entre peticiones
python3 linkedin_scraper.py --delay 2.0
```

| Parámetro | Abreviatura | Valor por defecto | Descripción |
| :--- | :--- | :--- | :--- |
| `--limit` | `-l` | `100` | Número total de ofertas únicas a recopilar. |
| `--output` | `-o` | `"empleos_santiago"` | Nombre base de los archivos generados (.db, .csv, .json). |
| `--db` | | `"<output>.db"` | Ruta específica para el archivo SQLite. |
| `--location` | | `"Santiago, Chile"` | Ubicación geográfica de la búsqueda. |
| `--delay` | `-d` | `1.5` | Segundos base de pausa entre peticiones. |
| `--keywords` | `-k` | 4 términos solicitados | Lista de palabras clave a consultar. |
| `--stats` | | `False` | Muestra un resumen de la base de datos y finaliza. |
| `--no-csv` | | `False` | Desactiva la exportación a CSV. |
| `--no-json` | | `False` | Desactiva la exportación a JSON. |

También hay un ejemplo con parámetros explícitos en `ejemplo_scraper.sh`.

---

## 2. ✍️ Generar CVs adaptados (`agent.py`)

El agente lee las ofertas desde SQLite y, **por cada fila**, genera un CV en
Markdown adaptado a esa oferta. El CV se construye **solo con la experiencia
real** definida en el `cv_base.md` del perfil activo (`perfiles/<id>/cv_base.md`), que
es la única fuente de verdad.

### El CV base

`perfiles/<id>/cv_base.md` contiene cargos, fechas, empresas, logros, formación, tecnologías
e idiomas. El agente puede reordenar, priorizar, reformular y omitir, pero no
inventar. Si el archivo conserva marcas `[CONFIRMAR ...]`, el programa se detiene
antes de generar nada.

Las reglas de redacción exigen:

- Fechas en formato **mes-año** (`Octubre 2024 – Octubre 2026`).
- Cada experiencia con **empresa, puesto, descripción breve y logros**.
- Logros narrados como **Reto → Acción → Resultado**.
- Orden cronológico inverso, mismo idioma que la oferta y unas dos páginas.
- Todo el CV en **primera persona** (p. ej. "Implementé", "Gestioné"), aunque el
  CV base esté redactado en tercera persona.
- Sin tablas, imágenes ni niveles de dominio no respaldados.

### Dos modelos: redactor y auditor

El flujo es un grafo de LangGraph con tres pasos:

1. `analizar_oferta` — el **redactor** extrae cargo, requisitos, palabras clave
   ATS, responsabilidades e idioma.
2. `redactar_cv` — el **redactor** escribe el CV usando solo el CV base.
3. `revisar` — el **auditor**, con otro modelo, compara el CV contra el CV base
   y responde en JSON con los problemas encontrados.

Si hay problemas y quedan reintentos, se vuelve a `redactar_cv` con la lista de
correcciones. Si se agotan los intentos, el CV se guarda igual y se deja un
comentario `<!-- REVISAR MANUALMENTE ... -->` al final.

Usar modelos distintos para redactar y auditar reduce el sesgo de que un modelo
valide su propio trabajo. También puedes usar el mismo modelo en ambos roles
(`--review-provider same`) o trabajar todo en local con Ollama.

### Presets de modelos

| `--preset` | Redactor | Auditor |
| :--- | :--- | :--- |
| `nemotron` (por defecto) | `nvidia/nemotron-3-ultra-550b-a55b:free` (OpenRouter) | `gemini-3.5-flash-lite` |
| `groq` | `openai/gpt-oss-120b` (Groq, 1000 peticiones/día gratis) | `gemini-3.5-flash-lite` |
| `openrouter` | `anthropic/claude-haiku-5.5` (OpenRouter, requiere créditos) | `gemini-3.5-flash-lite` |
| `cheap` | `gemini-3.5-flash-lite` | `mistral-small-2603` |
| `local` | `gemma4` (Ollama) | `gemma4` (Ollama) |
| `quality` | `gemini-3.5-flash` | `claude-haiku-5-5` |
| `claude` | `claude-haiku-5-5` | `claude-haiku-5-5` |

> Si usas `--preset cheap` y Mistral responde **429 rate_limited**
> (`x-ratelimit-limit-req-minute: 0`), activa el plan gratuito (Experiment) o
> añade facturación en console.mistral.ai. Mientras tanto usa `--preset claude`
> o `--review-provider same`.

### Claves de API y secretos

Copia `.env.example` a `.env` y rellena tus claves. El archivo `.env` está
ignorado por Git y nunca se comparte. También puedes exportar las variables en
tu terminal:

```bash
cp .env.example .env
# edita .env y completa los valores
```

Contenido típico de `.env`:

```bash
OPENROUTER_API_KEY="sk-or-v1-..."
GROQ_API_KEY="gsk_..."
GOOGLE_API_KEY="AIza..."
MISTRAL_API_KEY="..."
ANTHROPIC_API_KEY="sk-ant-..."
```

> Si ya tenías las claves en un archivo llamado `.venv`, el agente las sigue
> leyendo por compatibilidad, pero conviene moverlas a `.env`. El nombre `.venv`
> se confunde con el directorio del entorno virtual.

Los datos de contacto (`contacto.secret.json`, también ignorado por Git) se
agregan **después** de la revisión, así que el modelo nunca los ve. Ejemplo:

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

> OpenRouter cobra los modelos de pago con créditos comprados. Sin saldo,
> Claude Haiku responde **402 Insufficient credits**; los modelos `:free` sí
> funcionan (con límites de uso).

### Ejemplos de ejecución

```bash
# Argumentos comunes para esta base (columnas del scraper)
ARGS="--db empleos_santiago.db --table empleos --id-col identificador --title-col empleo --out output"

# Por defecto: Nemotron Ultra 550B (gratis) redacta + Gemini Lite audita
python agent.py $ARGS

# gpt-oss-120b en Groq (plan gratuito) redacta + Gemini Lite audita
python agent.py --preset groq $ARGS

# Claude Haiku 5.5 vía OpenRouter (requiere créditos)
python agent.py --preset openrouter $ARGS

# Alternativa sin OpenRouter: Gemini Lite redacta + Mistral Small audita
python agent.py --preset cheap $ARGS

# Todo local con Ollama (sin coste por token ni claves)
python agent.py --preset local --num-ctx 32768 $ARGS

# Cambiar solo el auditor, o usar el mismo modelo en ambos roles
python agent.py --review-provider ollama $ARGS
python agent.py --review-provider same $ARGS
```

Para que la app encuentre los CVs, `agent.py` debe usar los nombres de columna
de esta base:

```bash
python agent.py --db empleos_santiago.db --table empleos \
  --id-col identificador --title-col empleo --out output
```

### Parámetros de `agent.py`

| Parámetro | Por defecto | Descripción |
| :--- | :--- | :--- |
| `--db` | *(obligatorio)* | Ruta a la base SQLite con las ofertas. |
| `--preset` | `nemotron` | Combinación de modelos (ver tabla anterior). |
| `--provider` | `openrouter` | Proveedor del **redactor**. |
| `--model` | según proveedor | Modelo del **redactor**. |
| `--review-provider` | `gemini` | Proveedor del **auditor**; `same` = el del redactor. |
| `--review-model` | según proveedor | Modelo del **auditor**. |
| `--temperature` | `0.3` | Creatividad del redactor (0 literal, 1 creativo). |
| `--review-temperature` | `0.0` | Creatividad del auditor (0 = determinista). |
| `--cv` | `cv_base.md` | Archivo con la experiencia real. |
| `--contact` | `contacto.secret.json` | Datos de contacto; nunca se envían al LLM. |
| `--table` | `jobs` | Tabla con las ofertas. |
| `--query` | — | SQL propio que reemplaza a `--table`. |
| `--ids` | — | Lista de identificadores concretos a procesar. |
| `--id-col` | `id` | Columna identificadora para el nombre del archivo. |
| `--title-col` | `title` | Columna con el cargo para el nombre del archivo. |
| `--out` | `output` | Carpeta de salida. |
| `--formats` | `md,html` | Formatos de salida: `md`, `html`, `pdf`. |
| `--max-revisions` | `1` | Reescrituras permitidas si el auditor encuentra problemas. |
| `--overwrite` | desactivado | Sobrescribe el CV base existente (sin sufijo de versión). |
| `--new-version` | desactivado | Si ya existe un CV para la oferta, crea una versión nueva (`_v2`, `_v3`, …) y conserva las anteriores. |
| `--profile-dir` | — | Carpeta del perfil desde donde leer contacto y CV base (la app lo pasa automáticamente). |
| `--ollama-url` | `http://localhost:11434` | Dirección de Ollama. |
| `--num-ctx` | `16384` | Contexto en tokens para Ollama. |

El detalle del grafo, del estado y de cada nodo está en
[DOCUMENTACION.md](DOCUMENTACION.md).

---

## 3. 🖥️ Revisar y exportar CVs (`app.py`)

App web local para revisar **en una misma pantalla** la oferta original (desde
`empleos_santiago.db`) y el **CV generado** por el agente (carpeta `output/`),
emparejados por `identificador`.

```bash
./run_app.sh                  # http://localhost:8000 (usa el venv)
./run_app.sh --port 8080 --open

python app.py                 # también funciona con el Python del sistema
```

- **Panel izquierdo**: lista de ofertas con búsqueda por cargo/empresa/id,
  filtros "solo con CV" / "ocultar sin CV", aviso `CV ✓` / `sin CV`, un tick
  **postulé** por oferta (se guarda en `postulaciones.json`) y orden por fecha de
  publicación (más recientes o más antiguas).
- **Editar perfil / CV base** (`/perfil`): formulario para los datos de contacto
  (se guardan en `contacto.app.json`, ignorado por Git) y editor de `cv_base.md`, ambos
  por perfil.
  Si un campo de contacto queda vacío, se completa desde `contacto.secret.json`;
  `agent.py` usa esos datos para armar la cabecera real de los CVs.
- **Acciones en la app**:
  - **Buscar ofertas**: ejecuta `linkedin_scraper.py` con cantidad configurable
    (por defecto **5**, máximo **100**) para Santiago de Chile y los términos
    Ingeniero de Mejora Continua / Ingeniero de Proceso / Excelencia Operacional.
  - **Generar CV seleccionados**: genera los CV de las ofertas marcadas con su
    checkbox, usando Gemini Lite como redactor y Claude Haiku 5.5 como auditor.
    Las ofertas que ya tienen CV se omiten; para regenerarlas hay que borrar sus
    archivos de `output/`.
  - Ambas tareas corren en segundo plano y muestran su estado en la barra lateral.
  - La app carga automáticamente las claves de `.env` para lanzar estas tareas.
- **Panel derecho**: dos columnas — *Oferta original* (empresa, ubicación,
  fechas, seniority, tipo de empleo, link; más responsabilidades, requisitos y
  descripción) y *CV generado* (Markdown renderizado, con el aviso del auditor
  destacado si lo hay).
- **Perfiles de usuario**: cada perfil tiene su propio CV base, contacto, base de
  empleos, postulaciones, CVs generados y configuración (palabras clave, ubicación,
  límite y modelos). Hay un único perfil activo global; se crea/duplica/elimina y
  se cambia desde **Configuración → Perfiles** (`/configuracion`). Sin autenticación:
  cualquiera con acceso a la app puede cambiar de perfil. Los datos viven en
  `perfiles/<id>/` (ignorado por Git) y el índice en `perfiles/perfiles.json`.
- **Versiones de CV**: cada vez que generas un CV para una oferta que ya tenía uno,
  se guarda una versión nueva (`cv_<id>_<slug>_v2.md`, `_v3`, …) sin borrar las
  anteriores. El selector de versión en el panel del CV permite elegir cuál ver y
  descargar; el botón **+ Nueva versión** regenera el CV de la oferta actual.
- **Vistas del CV**: conmutador `Markdown` / `HTML`. La vista HTML usa el diseño
  de `render.py` (A4, una columna) y funciona con `.md` y `.docx`. Botones:
  *Abrir HTML ↗*, *Descargar HTML*, *PDF* (si WeasyPrint está instalado) y
  *Original*. El PDF se descarga con el nombre `cargo-empresa.pdf`.
- **Teclas**: `/` busca, `j`/`k` navegan entre ofertas, `Esc` sale de la búsqueda.
- No modifica `agent.py` ni `linkedin_scraper.py`: solo los lee.
- Si `render.py` o `markdown` no están disponibles, usa `md2html`, que solo
  requiere la biblioteca estándar.

### Parámetros de `app.py`

Los datos (`db`, `output`, `postulaciones`) ya no se eligen por parámetro: se resuelven
desde el **perfil activo** en `perfiles/perfiles.json`. `--db`, `--output` y
`--applications` se aceptan por compatibilidad pero se ignoran.

| Parámetro | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `--host` | `127.0.0.1` | `0.0.0.0` para exponer en la red local. |
| `--port` | `8000` | Puerto HTTP (si está ocupado se usa el siguiente libre). |
| `--open` | `False` | Abre el navegador automáticamente. |

### API interna

| Endpoint | Devuelve |
| :--- | :--- |
| `GET /api/jobs?q=&only_cv=` | Lista de ofertas + estadísticas. |
| `GET /api/job/<id>` | Oferta completa (metadatos, secciones, CVs, si hay PDF). |
| `POST /api/apply` | Marca o desmarca una oferta como postulada (`{"id":"...","applied":true}`). |
| `POST /api/scrape` | Lanza el scraper con `{"limit": 1..100}` (por defecto 5). |
| `GET /api/scrape/status` | Estado, log reciente y total de ofertas tras la búsqueda. |
| `POST /api/generate-cv` | Genera CV de las ofertas seleccionadas (`{"ids":["..."]}`); omite las que ya tienen CV. |
| `GET /api/generate-cv/status` | Estado, log reciente, CV generados/omitidos/fallidos. |
| `GET /api/perfil` | Datos de contacto resueltos (app → secreto) y contenido de `cv_base.md`. |
| `POST /api/perfil/contacto` | Guarda los datos de contacto en `contacto.app.json`. |
| `POST /api/perfil/cv-base` | Guarda el contenido de `cv_base.md`. |
| `GET /api/cv/<id>/<archivo>` | El CV en texto crudo. |
| `GET /api/cv/<id>/<archivo>?view=html` | El CV como documento HTML. |
| `GET /api/cv/<id>/<archivo>?view=pdf` | El CV como PDF (requiere WeasyPrint). |
| `GET /api/cv/<id>/<archivo>?download=1` | Descarga el archivo original. |

---

## 4. 🧰 Utilidades

### Contar tokens del LLM (`contador_tokens.py`)

Mide los tokens de **cada oferta**, sin modificar `agent.py`, e intercepta
`build_llm` y `fetch_rows` para registrar por separado el modelo del redactor y
el del auditor.

```bash
./venv/bin/python contador_tokens.py --preset cheap \
  --db empleos_santiago.db --table empleos \
  --id-col identificador --title-col empleo --out output --overwrite

./venv/bin/python contador_tokens.py --reporte     # historial acumulado
```

Salida al terminar:

```
📊 RESUMEN DE TOKENS
Modelo(s)     : gemini-3.5-flash-lite + mistral-small-2603
Llamadas LLM  : 5
Tokens entrada: 16,381
Tokens salida : 42,204
Tokens TOTALES: 58,585
```

El historial queda en `logs/tokens.jsonl` y la app muestra una pastilla 🧮 con
los tokens de cada CV y el total en la barra superior.

Para medir el uso total de Ollama en la máquina:

```bash
./ver_tokens_ollama.sh              # desde que arrancó el servicio
./ver_tokens_ollama.sh --since today
```

### Convertir CVs a HTML (`md2html.py`)

Conversor independiente (solo biblioteca estándar) que transforma un CV en
Markdown o `.docx` a un **documento HTML autónomo**, con estilos listos para
imprimir (A4) o guardar como PDF.

```bash
python md2html.py salida.docx -o salida.html      # un archivo
python md2html.py output/ --outdir output_html/    # toda la carpeta
python md2html.py output/cv_1234_Python.md --title "Data Scientist" --subtitle "Acme"
```

- `.md` → HTML con encabezados, listas anidadas, negrita/cursiva, código, tablas,
  enlaces e imágenes.
- `.docx` → HTML con párrafos, negrita/cursiva, listas ordenadas y tablas (lee
  `word/document.xml` con `zipfile` + `xml`, sin `python-docx`).
- La app usa este mismo módulo para servir la vista HTML de cada CV.

### Convertir CVs a Word (`md2docx.py`)

Convierte Markdown a `.docx` conservando títulos, listas, tablas, enlaces e
imágenes.

```bash
python md2docx.py output/cv_1234_Python.md -o cv.docx
```

### Diseño del CV (`render.py`)

Recibe el Markdown del agente y aplica el diseño de una columna, sin tablas ni
imágenes, compatible con ATS. También normaliza la estructura cuando el modelo
no respeta exactamente el formato esperado. No tiene línea de comandos propia:
se usa desde `agent.py` con `--formats md,html,pdf`; el `.md` lo escribe el
agente y `render.py` genera el resto.

```bash
# .md + .html + .pdf (PDF requiere WeasyPrint)
python agent.py --db empleos_santiago.db --table empleos \
  --id-col identificador --title-col empleo --formats md,html,pdf
```

### Diagrama del grafo (`diagrama_grafo.py`)

Genera `grafo_langgraph.png` y `grafo_langgraph.mmd` a partir del grafo real de
`agent.py`, sin necesidad de claves de API.

```bash
python diagrama_grafo.py
```

---

## 🔒 Privacidad y secretos

- Las **claves de API** viven en variables de entorno o en `.env`, que está
  ignorado por Git. Nunca forman parte del texto que se envía al modelo.
- Los **datos de contacto** viven en `contacto.secret.json`, también ignorado
  por Git. Se inyectan en el CV después de la revisión, así que el LLM no los
  conoce.
- El **CV base** solo contiene experiencia real; las marcas `[CONFIRMAR ...]`
  bloquean la generación.
- Con `--preset local`, todo el procesamiento ocurre en tu computador.
- El sistema **no postula automáticamente**: solo prepara el CV para que lo
  revises y lo envíes.
- En una máquina compartida, restringe los permisos de los archivos locales:
  ```bash
  chmod 600 .env contacto.secret.json
  ```

Para compartir el proyecto sin arrastrar archivos locales, usa `git archive`
o comparte solo los archivos versionados:

```bash
git archive --format=zip HEAD -o job_agent.zip
```

### Qué se comparte y qué no

| Se versiona | No se versiona |
|---|---|
| Código (`.py`), `web/`, scripts y documentación | `venv/`, `.venv` |
| `requirements.txt`, `.env.example` | `.env` (claves reales) |
| `perfiles/` (CV base, contacto, DB, output, logs) | `perfiles/` se ignora por contener datos personales |
| `grafo_langgraph.png` / `.mmd` | `empleos*.db`, `empleos*.csv`, `empleos*.json` |
| | `output/` (CVs generados) y `logs/` |
| | `postulaciones.json` (estado de postulaciones) |

Antes de hacer un commit, puedes comprobar que no se cuela nada sensible:

```bash
git status --short
git ls-files | grep -Ei 'venv|secret|\.env|\.db|\.csv|output/'
```

---

## 🛠️ Problemas frecuentes

La tabla completa de errores y soluciones está en
[DOCUMENTACION.md § 9](DOCUMENTACION.md#9-problemas-frecuentes). Los más
habituales:

| Síntoma | Causa probable | Solución |
|---|---|---|
| `venv/bin/python: No such file or directory` | `venv/` es local y no se comparte. | Ejecuta `./run.sh` o `./run_app.sh`; lo crean automáticamente. |
| `No se encontró la clave de OpenRouter` | Falta `OPENROUTER_API_KEY` (preset por defecto). | Expórtala o escríbela en `.env`; o usa `--preset cheap` / `local`. |
| `No se encontró la clave de Gemini` | Falta `GOOGLE_API_KEY`. | Expórtala o escríbela en `.env`. |
| `No se encontró la clave de Groq` | Falta `GROQ_API_KEY`. | Expórtala o escríbela en `.env`. |
| OpenRouter responde **402 Insufficient credits** | La cuenta no tiene créditos. | Compra créditos o usa modelos `:free` / `--preset cheap`. |
| Mistral responde **429 rate_limited** | La cuenta no tiene cupo. | Activa el plan gratuito o usa `--preset claude`. |
| Los nombres salen `cv_1_sin_titulo` | La columna del título no se llama `title`. | Usa `--title-col`. |
| El CV ignora partes de la experiencia (Ollama) | Contexto demasiado pequeño. | Sube `--num-ctx` (ej. 32768). |

---

## 📁 Archivos del proyecto

| Archivo | Para qué sirve |
|---|---|
| `linkedin_scraper.py` | Busca ofertas en LinkedIn y las guarda en SQLite/CSV/JSON. |
| `agent.py` | Agente LangGraph: redactor + auditor, y bucle principal. |
| `perfiles/<id>/cv_base.md` | Experiencia real del candidato por perfil; única fuente de verdad. |
| `app.py` + `web/index.html` | Visor local de ofertas y CVs, con exportación. |
| `render.py` | Diseño del CV en HTML/PDF. |
| `md2html.py` / `md2docx.py` | Conversores independientes a HTML y Word. |
| `contador_tokens.py` | Mide tokens por oferta y por modelo. |
| `diagrama_grafo.py` | Genera el diagrama del grafo de LangGraph. |
| `output/` | CVs generados (`.md`, `.html`, `.pdf`). |
| `contacto.secret.json` | Datos de contacto (ignorado por Git). |
| `.env` | Claves de API reales (ignorado por Git). |
| `.env.example` | Plantilla de claves, sin valores; sí se versiona. |
| `empleos_santiago.db` | Base SQLite con las ofertas (ignorada por Git). |
| `requirements.txt` | Dependencias para recrear `venv/`. |
| `run.sh` / `run_app.sh` | Lanzadores que crean `venv/` si no existe. |
| `DOCUMENTACION.md` | Referencia técnica del agente y del grafo. |
| `DESCRIPCION.md` | Explicación no técnica del sistema. |
