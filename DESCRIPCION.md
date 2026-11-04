# Sistema de postulación asistida por IA

## En una frase

Un asistente personal que busca ofertas de trabajo, las organiza y redacta una
versión del CV ajustada a cada cargo. Después, una segunda inteligencia
artificial revisa que no se haya inventado nada y la corrige antes de que la
persona decida postular.

## El problema que resuelve

Buscar trabajo en datos o tecnología implica leer decenas de descripciones,
decidir qué experiencia destacar en cada una y reescribir el CV una y otra vez.
Ese trabajo es repetitivo, consume horas y, cuando se hace con prisa, el CV
termina siendo genérico: no habla el idioma de la oferta ni destaca lo que ese
cargo específico necesita.

Este sistema automatiza esa preparación, pero deja la decisión final en manos
de la persona. No postula solo, no inventa experiencia y no promete entrevistas.

## Cómo funciona, paso a paso

### 1. Busca ofertas

Revisa publicaciones públicas de LinkedIn para cargos de ciencia de datos,
análisis de datos e inteligencia de negocios en Santiago de Chile. No necesita
credenciales ni inicia sesión, y hace pausas entre consultas para no saturar el
sitio.

### 2. Las guarda

Cada oferta se guarda inmediatamente en una base de datos local, junto con su
título, empresa, ubicación, fechas, descripción, requisitos, nivel de
experiencia y enlace original. Si el proceso se interrumpe, no se pierde lo ya
recopilado, y al volver a ejecutarlo no se duplican ofertas.

### 3. Lee el CV base

El sistema parte de un único documento con la experiencia real del candidato:
cargos, fechas, empresas, logros, formación, tecnologías e idiomas. Ese
documento es la única fuente de verdad. Si contiene datos pendientes de
confirmar, el proceso se detiene para evitar que una cifra sin validar llegue a
un CV real.

### 4. Adapta el CV a la oferta

Un primer agente lee la oferta, identifica el cargo, los requisitos, las
palabras clave que buscaría un sistema de selección y el idioma. Después
reescribe y prioriza la experiencia real para que el CV responda a ese cargo:
destaca los proyectos más relevantes, ordena las tecnologías según la oferta y
mantiene las cifras exactamente como están en el CV base.

Si la oferta pide una herramienta que el candidato no usa, pero tiene una
equivalente real, puede mostrarla de forma transparente, por ejemplo
"GCP (alternativa a AWS)". Nunca presenta una tecnología que no domina como
experiencia directa.

### 5. Revisa y corrige

Un segundo agente, con un modelo distinto, compara el CV generado contra el CV
base y marca cualquier dato que no esté respaldado: empleos o fechas inventadas,
cifras alteradas, tecnologías que no aparecen, niveles de dominio exagerados o
datos de contacto filtrados.

Si encuentra problemas, el primer agente recibe la lista y reescribe el CV. El
ciclo se repite hasta que el auditor lo aprueba o se agotan los intentos
permitidos. Si aun así quedan dudas, el archivo final incluye una nota para que
la persona lo revise a mano.

Además de la revisión del segundo agente, hay comprobaciones automáticas:
porcentajes que no están en el CV base, extensión del perfil, orden cronológico
y niveles de dominio no respaldados.

### 6. Prepara la entrega

Solo después de la revisión se agrega la cabecera con nombre, email, teléfono,
LinkedIn y ciudad. El resultado se entrega en un formato limpio, de una columna,
sin tablas ni imágenes, pensado para que los sistemas de selección lo lean bien.
También se puede ver como página web o PDF.

Una aplicación local permite comparar, en una misma pantalla, la oferta
original y el CV generado, y descargarlo en el formato que se prefiera.

## Cómo se redacta cada CV

Todas las versiones siguen las mismas reglas:

- **Fechas en formato mes-año**, por ejemplo "Octubre 2024 – Octubre 2026".
- **Cada experiencia se presenta con:** empresa, puesto, una descripción breve
  del rol y sus logros.
- **Los logros siguen la estructura Reto → Acción → Resultado:** cuál era el
  problema o desafío, qué hizo la persona y qué resultado medible se obtuvo.
  Las cifras se conservan tal como están en el CV base.
- **Orden cronológico inverso:** primero lo más reciente.
- **Idioma de la oferta:** si la vacante está en inglés, el CV se escribe en
  inglés.
- **Solo hechos reales:** se puede reformular, priorizar y omitir, pero no
  inventar empleos, fechas, títulos, certificaciones ni logros.
- **Máximo aproximado de dos páginas**, sin tablas, imágenes ni adornos que
  confundan a los sistemas de selección.

## Dos modelos, no uno

El sistema separa dos roles: quien **redacta** y quien **audita**. Se pueden
usar modelos distintos, de proveedores distintos, para cada rol. La razón es
evitar el sesgo de que un modelo revise su propio trabajo: un segundo modelo,
con otra formación y otro criterio, detecta mejor las invenciones y las
exageraciones.

También se puede usar el mismo modelo en ambos roles, o trabajar completamente
en local sin enviar información a la nube. La configuración permite elegir
entre opciones gratuitas, económicas, de mayor calidad o locales.

## Privacidad y secretos

- **Claves de API:** viven en variables de entorno o en un archivo local
  ignorado por Git. No forman parte del texto que se envía al modelo.
- **Datos de contacto:** nombre, email, teléfono, LinkedIn y ciudad se guardan
  en un archivo aparte, también ignorado por Git. Se agregan al CV después de
  que termina toda la revisión, así que el modelo nunca los ve ni los puede
  modificar.
- **Datos sin confirmar:** si el CV base contiene marcas de cifras pendientes,
  el sistema se niega a generar CVs.
- **Trabajo local:** con modelos locales, la experiencia y la oferta no salen
  del computador.
- **Sin envío automático:** el sistema prepara el CV, pero no postula por su
  cuenta.

## Qué no hace

- No inventa experiencia para "encajar" en una oferta.
- No postula automáticamente ni envía correos.
- No garantiza entrevistas: mejora la preparación, no el resultado.
- Depende de que LinkedIn mantenga públicas sus ofertas; si el sitio cambia,
  la búsqueda puede requerir ajustes.
- Siempre conviene revisar el CV antes de enviarlo.

## Las piezas del sistema, en simple

| Pieza | En palabras simples |
|---|---|
| Buscador de ofertas | Recorre LinkedIn y recopila vacantes. |
| Base de ofertas | Guarda todo en el computador, sin duplicados. |
| CV base | La experiencia real, escrita una sola vez. |
| Agente redactor | Adapta el CV a cada oferta. |
| Agente auditor | Revisa que el CV no invente nada. |
| Carpeta de resultados | Un CV por oferta, listo para revisar. |
| Visor | Compara oferta y CV en una sola pantalla. |
| Medidor de uso | Muestra cuánto costó cada generación. |

## Para quién es

Para personas que buscan trabajo en datos, analítica o inteligencia artificial
y quieren postular a más cargos sin perder calidad ni honestidad en el CV. El
sistema está pensado para uso personal y para un volumen alto de postulaciones,
pero mantiene una revisión humana antes de cada envío.

---

Para instalar, ejecutar y configurar el sistema, ver el [README](README.md).
Para el detalle técnico del agente, el grafo y los parámetros, ver
[DOCUMENTACION.md](DOCUMENTACION.md).
