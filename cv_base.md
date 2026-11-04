# CV BASE — Única fuente de verdad (solo hechos reales)

# Perfil Profesional

Ingeniero Civil Mecánico (U. de Chile) y Magíster en Ciencia de Datos (PUC), Científico de Datos con 8 años de experiencia resolviendo problemas complejos de negocio y optimizando procesos en minería, finanzas, banca, seguros e inteligencia artificial. Recientemente, en Codelco (vía Accenture), desarrollé un modelo de probabilidad de colapso para la mina subterránea Chuquicamata, fortaleciendo la seguridad de personas y la continuidad productiva, y un sistema de detección de fallas para una flota de 50 camiones CAEX en Radomiro Tomic.

Trabajo de forma colaborativa con áreas de operaciones, equipos comerciales y clientes. Levanto el problema junto a los stakeholders, lo traduzco en proyectos accionables y comunicó los resultados con un relato claro que facilita la toma de decisiones. Me enfoco en cumplir objetivos concretos, considerando las tecnologías disponibles, las reglas del negocio y los indicadores de resultado.

Busco roles de Científico de Datos / Ingeniero Machine Learning orientados a la optimización y resolución de problemas de negocio, en proyectos de transformación que aumenten la competitividad de la empresa y mejoren las condiciones de trabajo de sus equipos.

---

# Tecnologías

Python · PySpark · Pandas · Sklearn · MLflow · Git · Azure · GCP · Cloud · BigQuery · AutoML · PyTorch · TensorFlow · LangChain · LangGraph · Claude Code · Antigravity · Ollama · Databricks · R · Excel · SQL · NoSQL · Power BI · Looker · Docker · GenAI · Visión computacional · OpenCV · YOLO · MediaPipe · MoveNet · LLM · MLOps · DevOps · AI Agents

---

# Experiencia Laboral

## Octubre 2026 a la fecha: INDEPENDIENTE
**DESARROLLADOR IA**

Responsable del diseño y arquitectura de un agente de IA que busca ofertas laborales en la web mediante web scraping y adapta el CV del usuario a la descripción de cada cargo, para maximizar la alineación con el puesto y la probabilidad de entrevista. Desarrollado con LLM APIs, LangChain, LangGraph, Claude Code y Ollama (modelos locales).

**Logros:**

- Implementé un módulo de web scraping que recopila ofertas laborales, analiza cada postulación y extrae sus campos clave (cargo, requisitos, tecnologías, ubicación), consolidándolas en una base de datos de ofertas organizada.
- Automaticé la adaptación del CV a cada oferta: el agente recupera mediante RAG los proyectos y logros más relevantes de mi historial, y genera un CV personalizado y alineado con los requisitos del puesto.
- Escalé mi proceso de postulación a 100 CV personalizados al día, eliminando la redacción manual.

## Septiembre 2025 – Marzo 2026: PONTIFICIA UNIVERSIDAD CATÓLICA DE CHILE (Trabajo de título)
**BIKEFIT MEDIANTE VISIÓN COMPUTACIONAL**

Trabajo de título del Magíster en Ciencia de Datos: sistema de ajuste de posición en bicicleta (bikefit) que estima keypoints y ángulos articulares del ciclista a partir de video de smartphone y los traduce en ajustes de la bicicleta.

**Logros:**

- Construí un dataset reproducible de video lateral con smartphone, preprocesado con OpenCV y con ground truth manual de 9 keypoints (234 registros tras aumentación), y demostré que los marcadores ArUco no son viables en movimiento (0% de detección en tobillo e índice del pie).
- Comparé MediaPipe, MoveNet, YOLOv11 y YOLOv11 con fine-tuning usando OKS y MAE: el modelo ajustado logró el mejor OKS promedio (0,9469 frente a 0,5895 del modelo base) y el menor error en cadera (MAE 2,75°).
- Diseñé un flujo híbrido que combina estimación automática, corrección manual, calibración tibial y geometría de la bicicleta, generando recomendaciones cuantificadas (ej.: subir el sillín ~24 mm) y confirmando que la automatización completa aún requiere supervisión humana.

## Octubre 2024 – Octubre 2026: ACCENTURE (CODELCO)
**DATA SCIENTIST SENIOR**

Responsable del desarrollo de soluciones de ciencia de datos para Codelco, trabajando con expertos, áreas de operaciones y partes interesadas para traducir problemas de la minería en modelos accionables.

**Logros:**

- Desarrollé un modelo predictivo de colapso de pilares para la mina subterránea Chuquicamata que anticipa los eventos con 3 meses de antelación (exactitud 90%, F1 70%), fortaleciendo la seguridad de las personas y la continuidad operacional.
- Desarrollé un modelo no supervisado de detección de fallas para una flota de 50 camiones CAEX de Radomiro Tomic, basado en reglas de operación e independiente de diagnósticos históricos erróneos, logrando la detección de anomalías de operación sin necesidad de inputs del área de mantención.
- Construí modelos de pronóstico de vida útil para poleas y correas transportadoras de mineral para la división Chuquicamata, logrando proyectar las fallas con 2 semanas de anticipación.

## Febrero 2022 – Octubre 2024: SURA
**DATA SCIENTIST**

Responsable del desarrollo de modelos de aprendizaje profundo y procesos de datos para la gestión comercial y de clientes del negocio de seguros, alineados con los objetivos multinacionales de la compañía.

**Logros:**

- Reemplacé planes de venta basados en heurísticas por una red neuronal multisalida que modela la compra de distintos productos, logrando un 90% de exactitud.
- Construí procesos de extracción, transformación y carga sobre cientos de millones de registros (99,9% de calidad) e indicadores de captación y retención de clientes, habilitando una medición global y el cumplimiento normativo ante la CMF.
- Implemente paneles en Power BI que permitieron transmitir la información sobre indicadores de rendimiento al total de la empresa.

## Septiembre 2018 – Octubre 2021: QUAOS
**DATA SCIENTIST**

Encargado de análisis de ciencia de datos para clientes de los sectores bancario, educación e industrial, aplicando series de tiempo y modelos de riesgo para apoyar la toma de decisiones.

**Logros:**

- Automaticé el cálculo y reporte de la pérdida esperada de una cartera de 6.000 estudiantes para Iplacex, entregando visibilidad periódica sobre su riesgo de no pago.
- Desarrollé modelos de series de tiempo para predecir la demanda diaria de efectivo en más de 50 puntos de BCI, con ~15% de error, liberando efectivo sobrestockeado para su inversión.
- Modelé la relación entre producción y precio del commodity para Noracid mediante series de tiempo con regresores macroeconómicos, entregando un informe que apoyó sus decisiones de producción.

---

# Formación Académica

**Ingeniería Civil Mecánico**
Universidad de Chile, 2012 – 2018
Titulado con Distinción Máxima

**Magíster en Ciencia de Datos**
Pontificia Universidad Católica de Chile, 2023 – 2026
Titulado con Distinción Máxima
Tesis: Bikefit mediante visión computacional

---

# Idiomas

- Inglés: Avanzado
