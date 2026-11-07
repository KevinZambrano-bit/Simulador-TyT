# Cambios del módulo de Consultas, reportes y exportación a Excel

Guía para que el equipo entienda y sustente lo que se agregó al proyecto en
los dos últimos trabajos:

1. **Modelo de datos:** períodos académicos, cursos y matrículas.
2. **Pantalla de consultas:** filtros, indicadores, las 7 consultas y los
   tres Excel (A, B y C), con la búsqueda de estudiante por texto.

El proyecto no usa git. Los archivos se identificaron por su fecha de
modificación y revisando su contenido. Estado verificado el 07/11/2026:
`python manage.py check` sin errores y `python manage.py test cuestionarios`
con **176 pruebas en OK**.

El detalle técnico de las reglas está en `docs/MODULO_REPORTES.md`. Este
documento explica **qué hay en cada archivo y cómo se conectan**.

---

## a) Tabla resumen

**24 archivos nuevos** (21 de código y documentación, más 3 Excel de
ejemplo) y **6 modificados** del módulo. Además se corrigió un texto en
`docs/SUSTENTACION.md` que no es de este módulo.

| Archivo | Nuevo / modificado | Para qué sirve |
|---------|--------------------|----------------|
| `academico/__init__.py` | Nuevo | Marca la carpeta como paquete de Python (vacío) |
| `academico/apps.py` | Nuevo | Registra la app `academico` en Django |
| `academico/models.py` | Nuevo | Modelos `PeriodoAcademico`, `Curso` y `Matricula`, con sus validaciones |
| `academico/admin.py` | Nuevo | Los tres modelos en el administrador de Django |
| `academico/migrations/__init__.py` | Nuevo | Paquete de migraciones (vacío) |
| `academico/migrations/0001_initial.py` | Nuevo | Crea las tablas `periodos_academicos`, `cursos` y `matriculas` |
| `cuestionarios/reportes/__init__.py` | Nuevo | Paquete del módulo de reportes (una línea de documentación) |
| `cuestionarios/reportes/consultas.py` | Nuevo | Consulta base, reglas de la nota, indicadores y las 7 consultas |
| `cuestionarios/reportes/filtros.py` | Nuevo | Lee y valida los filtros jerárquicos y arma las opciones de cada lista |
| `cuestionarios/reportes/excel.py` | Nuevo | Arma los Excel A, B y C con openpyxl |
| `cuestionarios/forms_academico.py` | Nuevo | Formularios de período, curso y matrícula |
| `cuestionarios/views_academico.py` | Nuevo | Pantallas de M13 Períodos y cursos |
| `cuestionarios/views_reportes.py` | Nuevo | Pantalla de reportes, JSON de opciones y descarga del Excel |
| `cuestionarios/management/commands/cargar_datos_reportes.py` | Nuevo | Crea (o borra con `--limpiar`) los datos de demostración |
| `cuestionarios/management/commands/exportar_reportes.py` | Nuevo | Genera los Excel desde la consola |
| `cuestionarios/templates/cuestionarios/periodo_list.html` | Nuevo | Lista de períodos con sus cursos |
| `cuestionarios/templates/cuestionarios/periodo_form.html` | Nuevo | Formulario para crear o editar un período |
| `cuestionarios/templates/cuestionarios/curso_form.html` | Nuevo | Formulario para crear o editar un curso |
| `cuestionarios/templates/cuestionarios/curso_detalle.html` | Nuevo | Estudiantes matriculados y formulario para matricular |
| `cuestionarios/templates/cuestionarios/reportes.html` | Nuevo | Pantalla de Consultas y reportes, con su JavaScript |
| `docs/MODULO_REPORTES.md` | Nuevo | Documentación técnica del módulo (diagrama, reglas y evidencias) |
| `reportes_demo/` (3 archivos `.xlsx`) | Nuevo | Ejemplos de los reportes A, B y C generados con el comando |
| `config/settings.py` | Modificado | Se registró la app `academico` |
| `cuestionarios/permisos.py` | Modificado | Módulos M12 (Consultas y reportes) y M13 (Períodos y cursos) en el menú y en los permisos |
| `cuestionarios/urls.py` | Modificado | Las 10 URL nuevas |
| `cuestionarios/templates/cuestionarios/componentes/_tarjeta_resumen.html` | Modificado | Parámetro `sufijo` para mostrar "%" junto al número |
| `cuestionarios/tests.py` | Modificado | 62 pruebas nuevas del módulo y ajustes en 3 pruebas anteriores |
| `README.md` | Modificado | Sección "Consultas y reportes" |
| `docs/SUSTENTACION.md` | Modificado (fuera del módulo) | Se corrigió la descripción del examen, que hoy es un formulario de Django |

**Sin cambios:**
- `cuestionarios/models.py`: las 9 tablas del simulador no se tocaron.
- `requirements.txt`: openpyxl ya estaba desde el Avance 5.

---

## b) Archivo por archivo

### `academico/apps.py` y `academico/__init__.py` (nuevos)

**Qué hace:** declara la app `academico`.

**Por qué es una app aparte y no se puso dentro de `cuestionarios`:**
- Las tablas de `cuestionarios` las crea el runner de pruebas sin
  migraciones, y antes que las tablas de usuarios de Django.
- `Matricula` tiene una llave foránea hacia `auth_user`. Si estuviera en
  `cuestionarios`, la base de pruebas no podría crear esa relación.
- Al ser una app con migraciones propias, sus tablas se crean después de las
  de usuarios. Es la misma razón por la que existe la app `seguridad`.

**Se conecta con:** `config/settings.py`, donde aparece en `INSTALLED_APPS`.

### `academico/models.py` (nuevo)

**Qué hace:** define los tres modelos que sirven de filtros a los reportes.
Las tablas son nuevas (`managed = True`) y no tocan las 9 del simulador.

| Clase | Qué guarda | Validaciones (`clean()`) | Métodos |
|-------|------------|--------------------------|---------|
| `PeriodoAcademico` | Año, nombre (ej. "2026-1"), fecha de inicio y de fin, activo, `es_demo` | La fecha de fin es posterior a la de inicio; la fecha de inicio cae en el año del período; **el período no se cruza con ningún otro**, ni del mismo año ni de otro | `contiene(fecha)`: devuelve `True` si la fecha cae dentro del período (los dos extremos cuentan) |
| `Curso` | Nombre (ej. "Sexto A"), período, activo | El nombre no puede quedar vacío | — |
| `Matricula` | Curso, estudiante (usuario), período (copia del período del curso) y fecha | **Un estudiante solo puede estar en un curso por período**. El mensaje dice en qué curso ya está | `save()` copia el período del curso antes de guardar |

**Por qué la matrícula guarda una copia del período:** así la base puede
tener un índice único (`estudiante`, `periodo`). Aunque alguien se salte el
formulario, MariaDB rechaza la segunda matrícula del mismo período.

**Se conecta con:**
- `forms_academico.py` y `views_academico.py`: las pantallas;
- `reportes/consultas.py`: la consulta base busca la matrícula de cada
  intento;
- `admin.py`;
- `cargar_datos_reportes.py`.

### `academico/admin.py` (nuevo)

**Qué hace:** registra los tres modelos en `/admin/`, que solo abren los
superusuarios.
- El período muestra sus cursos dentro de la misma página.
- El curso muestra sus matrículas dentro de la misma página.
- `es_demo` es de solo lectura.

### `academico/migrations/0001_initial.py` (nuevo)

**Qué hace:** crea las tablas y sus restricciones en MariaDB (ver la sección
c). La generó Django con `makemigrations academico`.

### `cuestionarios/reportes/consultas.py` (nuevo)

**Qué hace:** es el **corazón del módulo**. Todas las cifras de la pantalla y
de los Excel salen de aquí, solo con el ORM de Django.

**Reglas:**
- `ESCALA = 5` y `ESTADOS_TERMINADOS = (FINALIZADO, EXPIRADO)`.
- `nota_5(calificacion, maxima)`: la regla de la escala 0 a 5 en Python.
- `_expresion_nota_5()`: la misma regla como expresión SQL.
- `terminados(qs)`: deja solo los intentos que cuentan.

**Consultas base:**
- `intentos_base()`:
  - **Recibe:** nada.
  - **Hace:** toma todos los intentos y les agrega, con `Subquery`, la
    matrícula del período que contiene la fecha del intento.
  - **Devuelve:** un queryset con `periodo_id`, `periodo_nombre`, `anio`,
    `curso_id`, `curso_nombre` y `nota_5`.
- `respuestas_base()`: lo mismo para cada respuesta, más `eje_id` y
  `eje_nombre` (la categoría de la pregunta).
- `filtrar(qs, filtros, prefijo)`: aplica año, período, curso, cuestionario,
  estudiante y eje.
  - Si no hay estudiante elegido pero sí texto `q`, filtra con
    `nombre_participante icontains q` **o** `codigo_participante icontains q`.
  - Como el nombre del participante es el nombre completo, la búsqueda cubre
    nombre y apellido.

**Indicadores:**
- `resumen(intentos)`: total, en curso, terminados, estudiantes distintos,
  aprobados, promedio, mínima, máxima y % de aprobación.
- `indicadores_eje(respuestas)`: registradas, respondidas, aciertos, errores,
  sin responder y % de aciertos de un eje.
- `porcentaje()` y `redondear()`: ayudantes para los cálculos.

**Las 7 consultas:**

| # | Función | Qué devuelve |
|---|---------|--------------|
| 1 | `consolidado(intentos, orden)` | Un intento por fila, en el orden elegido |
| 2 | `por_periodo(intentos)` | Una fila por año y período |
| 3 | `por_curso(intentos)` | Una fila por curso |
| 4 | `aciertos_por_eje(respuestas)` | Una fila por eje temático |
| 5 | `por_estudiante(intentos, orden)` | Una fila por estudiante |
| 6 | `historial(intentos)` | Los intentos en orden cronológico, con conteos de respuestas (`con_conteo_respuestas`) |
| 7 | `preguntas_dificiles(respuestas)` | Las preguntas con menor % de acierto primero |

Además, `aciertos_por_eje_detalle()` arma el reporte B, agrupado por año,
período, curso y eje.

**Se conecta con:** `filtros.py` (que le pasa los filtros), `views_reportes.py`,
`excel.py`, `cargar_datos_reportes.py` (el resumen final) y
`academico/models.py`.

### `cuestionarios/reportes/filtros.py` (nuevo)

**Qué hace:** es la **única puerta de entrada** de los filtros. Lo usan la
pantalla, el JSON, el Excel y el comando de exportación, así que todos
validan igual.

**`leer_filtros(datos)`**
- **Recibe:** `request.GET` o un diccionario.
- **Hace:** revisa en orden año → período → curso → eje → texto `q` →
  estudiante → orden → consulta.
  - Lo que no es un número, no existe o no es compatible con el nivel
    anterior se **descarta** y se agrega un aviso. Por ejemplo, "Se descartó
    el período 2025-1: no pertenece al año 2026."
  - Si se elige un curso sin período, se completan su período y su año.
- **Devuelve:** un objeto `Filtros`.

**Clase `Filtros`**
- `intentos()` y `respuestas()`: las consultas ya filtradas. Con un eje
  elegido, solo los intentos que tienen respuestas de ese eje.
- `descripcion()`: el texto "Filtros aplicados". Con texto de búsqueda
  muestra `Estudiante: contiene "ana"`.
- `seleccion()`: los valores validados, para el formulario y el JSON.
- `como_dict()`: los filtros como diccionario, para `consultas.filtrar()`.

**Opciones compatibles de cada lista:**
- `periodos_compatibles()`, `cursos_compatibles()`, `ejes_compatibles()` y
  `estudiantes_compatibles()`.
- Los estudiantes salen de las matrículas del curso, período o año elegido.
- Si esos tres filtros están en "Todos", también aparecen los usuarios con
  rol Estudiante y los códigos que tienen intentos aunque no tengan
  matrícula. Así se puede buscar a Ana López (EST-001).
- `quitar_tildes()` permite comparar sin importar mayúsculas ni tildes.
- `opciones(filtros)` junta todas las listas para el formulario y el JSON.

**Prioridad:** si se elige un estudiante en la lista, se filtra por su
código y el texto `q` se ignora en la consulta.

**Se conecta con:** `consultas.py`, `academico/models.py`,
`views_reportes.py`, `excel.py` y `exportar_reportes.py`.

### `cuestionarios/reportes/excel.py` (nuevo)

**Qué hace:** arma los tres reportes con openpyxl.

**`exportar(tipo, filtros)`**
- **Recibe:** "A", "B" o "C" y un objeto `Filtros`.
- **Devuelve:** los bytes del `.xlsx` y su nombre de archivo.

**Los tres reportes:**

| Función | Reporte | Hojas |
|---------|---------|-------|
| `libro_consolidado()` | A | "Consolidado" y "Promedio por estudiante" |
| `libro_ejes()` | B | "Desempeño por eje" |
| `libro_historial()` | C | "Historial" |

**Ayudantes:**
- `filas_consolidado()`, `filas_promedio_estudiante()`, `filas_ejes()` y
  `filas_historial()` sacan las filas de las mismas funciones de
  `consultas.py` que usa la pantalla, **sin paginar**.
- `_escribir_hoja()` da el formato:
  - nombre del reporte, fecha y hora, y filtros aplicados;
  - encabezados en negrita;
  - formatos `0.00` y `0.0`;
  - ancho de columnas;
  - "Sin resultados" si no hay filas.
- `nombre_archivo()` arma, por ejemplo,
  `Reporte_Consolidado_2026-2_SextoA_20261106.xlsx`, sin tildes ni espacios.

**Se conecta con:** `consultas.py`, `filtros.py` (a través del objeto
`Filtros`), `views_reportes.py` y `exportar_reportes.py`.

### `cuestionarios/forms_academico.py` (nuevo)

**Qué hace:** los formularios de M13.
- `PeriodoForm` y `CursoForm` son `ModelForm`. Al validar, Django ejecuta el
  `clean()` del modelo, así que los mensajes de traslape y de nombre
  repetido aparecen en el formulario. Al editar un curso, su período no se
  puede cambiar.
- `MatricularForm` recibe el curso, ofrece los estudiantes activos que aún no
  están en él y valida cada matrícula con `full_clean()`. Si un estudiante ya
  está en otro curso del período, muestra el mensaje con su nombre.

**Se conecta con:** `academico/models.py` y `views_academico.py`.

### `cuestionarios/views_academico.py` (nuevo)

**Qué hace:** las pantallas de M13 Períodos y cursos. Todas exigen la
funcionalidad `gestionar_usuarios` mediante `ModuloRequeridoMixin` o
`permiso_requerido`.

| Vista | Qué hace |
|-------|----------|
| `PeriodoListView` | Lista los períodos con sus cursos y conteos |
| `PeriodoCreateView` y `PeriodoUpdateView` | Crean y editan períodos |
| `CursoCreateView` y `CursoUpdateView` | Crean y editan cursos |
| `CursoDetalleView` | Muestra los matriculados y el formulario para matricular |
| `matricula_quitar` | Quita una matrícula, solo por POST. No toca los intentos del estudiante |

No hay vistas para borrar períodos ni cursos: se desactivan.

### `cuestionarios/views_reportes.py` (nuevo)

**Qué hace:** las tres URL de M12, que exigen `consultar_resultados`.

**`ReportesView` (la pantalla)**
1. Llama a `leer_filtros()`.
2. Calcula los indicadores con `resumen()` y, si hay un eje elegido, también
   con `indicadores_eje()`.
3. Elige la consulta según la pestaña.
4. Pagina de 10 en 10.
5. Arma `qs_filtros` (solo parámetros ya validados) para el botón de Excel y
   `grafico_historial()` para el gráfico SVG.

**`reportes_opciones` (JSON)**
- Devuelve las opciones compatibles y la selección limpia.
- Sin sesión responde **401** y sin permiso **403**, en JSON. No redirige,
  porque lo llama el JavaScript.

**`reportes_exportar` (Excel)**
- Valida el tipo (A, B o C; otro da 404).
- Pasa la URL por `leer_filtros()` y responde el `.xlsx` como descarga.

**Se conecta con:** `filtros.py`, `consultas.py`, `excel.py`, `permisos.py` y
`reportes.html`.

### `cuestionarios/templates/cuestionarios/reportes.html` (nuevo)

**Qué hace:** dibuja la pantalla:
- el botón "Exportar a Excel", con los tres reportes;
- el recuadro con la regla de aprobación y los avisos de filtros
  descartados;
- el formulario GET con los 5 filtros, la caja de búsqueda (`name="q"`) y el
  orden;
- las tarjetas de indicadores y la explicación de estudiantes frente a
  intentos;
- las 7 pestañas;
- las tablas, el gráfico SVG del historial y la paginación con
  `{% querystring %}`, que conserva los filtros.

**El JavaScript:**
- Al cambiar un filtro, pide `/reportes/opciones/` y vuelve a llenar las
  listas, limpiando los hijos inválidos.
- Mientras se escribe en la caja de búsqueda, reduce la lista de estudiantes
  sin importar mayúsculas ni tildes. Si queda uno solo lo selecciona; si no
  queda ninguno muestra "Ningún estudiante coincide".

**Se conecta con:** `views_reportes.py` y los componentes `_tarjeta_resumen`,
`_badge`, `_vacio` y `_encabezado`.

### Plantillas de M13 (nuevas)

| Plantilla | Qué muestra |
|-----------|-------------|
| `periodo_list.html` | Una tarjeta por período, con sus cursos y cuántos estudiantes tiene cada uno |
| `periodo_form.html` | El formulario de período |
| `curso_form.html` | El formulario de curso |
| `curso_detalle.html` | La tabla de matriculados, con el botón "quitar", y la lista de casillas para matricular |

### `cuestionarios/management/commands/cargar_datos_reportes.py` (nuevo)

**Qué hace:** crea los datos de demostración (ver la sección f).

**Funciones principales:**
- `crear_periodos`, `crear_estudiantes` y `crear_cursos_y_matriculas`.
- `matricular_estudiantes_originales`: busca los intentos que no son demo
  (por ejemplo, Ana López, EST-001) y matricula a esos estudiantes en un
  curso del período que contiene la fecha de su intento. No modifica los
  intentos. Si el usuario no existe, lo crea con rol Estudiante.
- `crear_preguntas`, `crear_cuestionarios`, `crear_intentos` e
  `insertar_intento`. Los intentos se califican con
  `calificacion.calificar_intento()`.
- `limpiar`: borra solo lo marcado.
- `imprimir_resumen`: muestra la tabla final, calculada con
  `consultas.resumen()`.

**Se conecta con:** `academico/models.py`, los modelos del simulador,
`calificacion.py`, `permisos.asignar_rol` y `consultas.py`.

### `cuestionarios/management/commands/exportar_reportes.py` (nuevo)

**Qué hace:** genera los Excel sin abrir el navegador. Ejemplo:

```bash
python manage.py exportar_reportes --tipo A --periodo 2026-2 --curso "Sexto A"
```

- Recibe período, curso y eje por nombre y los convierte en los ids que usa
  la pantalla.
- Acepta `--estudiante` y `--q`.
- Pasa todo por `leer_filtros()` y llama a `excel.exportar()`, la misma
  función que el botón de la pantalla.
- Guarda los archivos en `reportes_demo/` o en la carpeta que se indique con
  `--salida`.

### Archivos modificados

| Archivo | Qué se le agregó |
|---------|------------------|
| `config/settings.py` | La línea `"academico"` en `INSTALLED_APPS` |
| `cuestionarios/permisos.py` | En `MODULOS`: **M13 Períodos y cursos** (`gestionar_usuarios`) y **M12** ahora es **Consultas y reportes** (`consultar_resultados`). La pantalla de resultado del estudiante pasó a M11, así que el estudiante no ve la opción de reportes en su menú |
| `cuestionarios/urls.py` | Los imports `views_academico as va` y `views_reportes as vr`, y las 10 rutas de la sección d |
| `componentes/_tarjeta_resumen.html` | Un parámetro opcional `sufijo`, que se usa para el "%" del indicador de aprobación |
| `cuestionarios/tests.py` | Las clases de prueba de la sección g. Además, en las pruebas anteriores: el barrido de rutas conoce las URL nuevas; la prueba "sin sesión" acepta 401 en el JSON; la clave `respuestas` pasó a llamarse `registradas` |
| `README.md` | La sección "Consultas y reportes" |

---

## c) Tablas nuevas

Las tres están en la app `academico` y las crea la migración `0001_initial`.

### `periodos_academicos`

| Columna | Tipo | Nota |
|---------|------|------|
| `id` | bigint | Llave primaria |
| `anio` | smallint | Año del período |
| `nombre` | varchar(20) | Ej. "2026-1" |
| `fecha_inicio` | date | Inicio del período |
| `fecha_fin` | date | Fin del período |
| `activo` | bool | Si el período está en uso |
| `es_demo` | bool | Lo creó el comando de datos demo |

**Restricciones en la base:**
- Único (`anio`, `nombre`).
- CHECK `fecha_fin > fecha_inicio`.

**Validación en Django:** **los períodos no se traslapan**, ni en el mismo año
ni entre años, y la fecha de inicio cae en el año. Compartir un solo día ya
cuenta como traslape.

### `cursos`

| Columna | Tipo | Nota |
|---------|------|------|
| `id` | bigint | Llave primaria |
| `nombre` | varchar(60) | Ej. "Sexto A" |
| `periodo_id` | FK → `periodos_academicos` | CASCADE: al borrar el período se borran sus cursos |
| `activo` | bool | Si el curso está en uso |

**Restricción en la base:** único (`periodo`, `nombre`).

### `matriculas`

| Columna | Tipo | Nota |
|---------|------|------|
| `id` | bigint | Llave primaria |
| `curso_id` | FK → `cursos` | CASCADE |
| `estudiante_id` | FK → `auth_user` | CASCADE |
| `periodo_id` | FK → `periodos_academicos` | Copia del período del curso |
| `fecha` | date | Fecha de matrícula |

**Restricciones en la base:**
- Único (`curso`, `estudiante`).
- Único (`estudiante`, `periodo`): **una sola matrícula por estudiante en cada
  período**.

**Validación en Django:** el `clean()` da el mismo control con un mensaje
claro, que nombra el curso donde ya está el estudiante.

### Cómo se unen con las tablas del simulador

Los intentos no tienen llave foránea al usuario. La unión se hace por el
código:

```text
intentos.codigo_participante = auth_user.username
   -> matrícula cuyo período contiene la fecha del intento
   -> curso -> período
```

El eje temático sale de `respuestas_intento → preguntas → categorias`. No se
creó una tabla nueva de ejes.

---

## d) URL nuevas

| Dirección | Vista | Permiso | Devuelve |
|-----------|-------|---------|----------|
| `/periodos/` | `PeriodoListView` | `gestionar_usuarios` | Página |
| `/periodos/nuevo/` | `PeriodoCreateView` | `gestionar_usuarios` | Página (formulario) |
| `/periodos/<id>/editar/` | `PeriodoUpdateView` | `gestionar_usuarios` | Página (formulario) |
| `/cursos/nuevo/` | `CursoCreateView` | `gestionar_usuarios` | Página (formulario) |
| `/cursos/<id>/` | `CursoDetalleView` | `gestionar_usuarios` | Página (matrícula) |
| `/cursos/<id>/editar/` | `CursoUpdateView` | `gestionar_usuarios` | Página (formulario) |
| `/matriculas/<id>/quitar/` | `matricula_quitar` (solo POST) | `gestionar_usuarios` | Redirección al curso |
| `/reportes/` | `ReportesView` | `consultar_resultados` | Página |
| `/reportes/opciones/` | `reportes_opciones` | `consultar_resultados` | JSON |
| `/reportes/exportar/<A\|B\|C>/` | `reportes_exportar` | `consultar_resultados` | Archivo Excel |

**Sin sesión:** las páginas y el Excel llevan al login; el JSON responde 401.
**Sin permiso:** página 403 propia; el JSON responde 403.

Los tres modelos también están en `/admin/academico/`, solo para
superusuarios.

---

## e) Recorrido completo

### Consultar

1. **El usuario cambia un filtro** en `reportes.html`. El JavaScript pide
   `/reportes/opciones/?…`.
2. **El servidor responde las opciones.** `views_reportes.reportes_opciones`
   llama a `filtros.leer_filtros()` y `filtros.opciones()` y devuelve las
   listas compatibles. El JavaScript vuelve a llenar los selectores y limpia
   los hijos inválidos.
3. **El usuario presiona Consultar.** El formulario se envía por GET:
   `/reportes/?anio=2026&periodo=4&curso=7&q=ana&orden=fecha&consulta=consolidado`.
4. **El middleware revisa la sesión.** `jwt_middleware.py` valida el JWT de
   la cookie. Luego `ModuloRequeridoMixin` (`permisos.py`) comprueba
   `consultar_resultados`.
5. **La vista lee los filtros.** `ReportesView.get_context_data()` llama a
   `leer_filtros(request.GET)`, que descarta lo incompatible y guarda los
   avisos.
6. **Se arma la consulta.** `filtros.intentos()` llama a
   `consultas.intentos_base()`, que agrega período, curso y nota_5 con
   `Subquery`, y después a `consultas.filtrar()`, que aplica los filtros y el
   texto `q`.
7. **Se calculan los indicadores.** `consultas.resumen()` calcula
   estudiantes, intentos terminados, promedio, mínima, máxima y % de
   aprobación. Si hay un eje elegido, `consultas.indicadores_eje()` hace lo
   mismo con sus respuestas.
8. **Se elige la tabla.** Según la pestaña, la vista llama a
   `consolidado`, `por_periodo`, `por_curso`, `aciertos_por_eje`,
   `por_estudiante`, `historial` (más `grafico_historial`) o
   `preguntas_dificiles`.
9. **Se pagina.** Un `Paginator` de 10 corta la lista.
10. **Se dibuja la página.** `reportes.html` muestra los avisos, los
    indicadores, las pestañas, la tabla y la paginación. La paginación
    conserva los filtros con `{% querystring %}`.

### Exportar a Excel

1. **El usuario hace clic** en "Exportar a Excel" → Reporte A. El enlace es
   `/reportes/exportar/A/?<filtros validados>`. Lo arma la vista con
   `qs_filtros`, así que lo descartado no viaja.
2. **Se revisa la sesión y el permiso.** `jwt_middleware.py` valida el JWT y
   `@permiso_requerido(modulo='M12')` comprueba el permiso.
3. **La vista llama al exportador.** `views_reportes.reportes_exportar()`
   valida el tipo y llama a `leer_filtros(request.GET)`, la misma función
   que la pantalla, y luego a `excel.exportar('A', filtros)`.
4. **Se arma el libro.** `excel.libro_consolidado()` usa
   `filas_consolidado()`, es decir, `consultas.consolidado()` **sin
   paginar**, y `filas_promedio_estudiante()`.
5. **Se da formato.** `excel._escribir_hoja()` escribe el encabezado del
   reporte, la fecha y hora, los filtros, las columnas en negrita, los
   formatos numéricos y los anchos. Sin filas, escribe "Sin resultados".
6. **Se descarga.** `excel.nombre_archivo()` arma el nombre y la vista
   responde el archivo como descarga.

---

## f) Comandos nuevos

### `python manage.py cargar_datos_reportes`

**Qué crea:**

| Dato | Detalle |
|------|---------|
| Períodos | 4: 2025-1, 2025-2, 2026-1 y 2026-2 (marcados con `es_demo`) |
| Cursos | Sexto A y Sexto B en cada período |
| Estudiantes | 8, de EST-3001 a EST-3008, con rol Estudiante y en el grupo "Datos demo". Contraseña: `DEMO_CLAVE_ESTUDIANTE` de `.env` |
| Matrículas | 4 estudiantes por curso |
| Estudiantes originales | Los de los intentos existentes (ej. Ana López, EST-001) se matriculan en un curso del período de su intento |
| Preguntas | 4 por cada categoría activa |
| Cuestionarios | 2 por período: Diagnóstico y Simulacro |
| Intentos | Finalizados, con aciertos y errores variados por estudiante y eje, calificados con `calificar_intento()` |

**Casos límite incluidos:**
- 2025-2 no tiene registros;
- EST-3008 está matriculado pero no tiene intentos;
- hay un intento EN_CURSO en el Simulacro 2026-2, que sigue abierto.

**Cómo respeta el trigger de MariaDB:** el trigger exige que el cuestionario
esté DISPONIBLE y que la fecha del intento caiga entre la apertura y el
cierre. El comando crea el cuestionario DISPONIBLE con fechas del período,
inserta los intentos dentro de ese rango y al final lo deja CERRADO.

Es **idempotente**: si se corre dos veces, no duplica nada.

### `python manage.py cargar_datos_reportes --limpiar`

Borra **solo lo marcado**, en este orden:
1. Respuestas e intentos de los cuestionarios demo.
2. Relaciones cuestionario-pregunta.
3. Cuestionarios demo.
4. Preguntas demo que no estén en ningún cuestionario real.
5. Usuarios del grupo "Datos demo".
6. Períodos con `es_demo`. Sus cursos y matrículas se borran con ellos.

**Marcas de los datos demo:**

| Dato | Marca |
|------|-------|
| Cuestionarios | La descripción empieza con `[DEMO]` (el nombre se ve normal) |
| Preguntas | La retroalimentación empieza con `[DEMO]` (el enunciado se ve normal) |
| Estudiantes | Grupo de Django "Datos demo" y correo `@demo.sabertyt.edu.co` |
| Períodos | `es_demo = True` |

Si ya existe un usuario real EST-30xx, o un período real con el mismo
nombre, el comando se detiene sin crear nada.

### Observaciones de la revisión (no se cambió código)

1. **Los usuarios originales que crea el comando no llevan marca.** Cuando
   `matricular_estudiantes_originales` crea a EST-001 o EST-002, no los
   agrega al grupo "Datos demo". Por eso `--limpiar` no los borra: sus
   matrículas desaparecen con los períodos demo, pero los usuarios se
   quedan.
2. **Riesgo con usuarios que no son estudiantes.** Si el código de un
   intento original pertenece a un usuario sin rol Estudiante (por ejemplo,
   un administrador que presentó un examen de prueba), el comando le asigna
   el rol Estudiante y le quita el que tenía. Conviene que esa función solo
   matricule a quien ya es estudiante.
3. **Un parámetro repetido.** `seleccion()` envía el texto de búsqueda dos
   veces, como `q` y como `buscar`. No causa errores: `leer_filtros()` usa
   `q` primero.

---

## g) Pruebas nuevas (62)

Están en `cuestionarios/tests.py`. Se corren con
`python manage.py test cuestionarios`.

| Clase | Qué comprueba |
|-------|---------------|
| `PeriodoValidacionTests` (7) | Fin posterior al inicio; inicio en su año; sin traslape en el mismo año y entre años (compartir un día también cuenta); períodos seguidos sí son válidos; nombre único por año; la base rechaza fechas invertidas (CHECK) |
| `MatriculaValidacionTests` (3) | Un solo curso por período, con mensaje; la base también lo impide (índice único); la matrícula copia el período del curso |
| `ConsultaBaseTests` (3) | La consulta base asigna bien período, año y curso, incluido el último día del período; sin período o sin matrícula queda en NULL; los filtros y el eje de las respuestas |
| `EscalaNotaTests` (3) | La escala 0 a 5 en Python (3 de 4 da 3,75; 70 de 100 da 3,50); la consulta SQL da lo mismo; "aprobado" es el del intento, no se recalcula |
| `IntentosEnCursoTests` (3) | Los EN_CURSO no entran en promedios ni porcentajes; sin intentos terminados no hay promedio; los aciertos por eje solo cuentan intentos terminados |
| `CargarDatosReportesTests` (7) | Crea los datos y los casos límite; es idempotente; `--limpiar` borra solo lo marcado; no toma un usuario real ni un período real con el mismo código o nombre; sin contraseña no crea nada; matricula a los estudiantes originales sin tocar sus intentos |
| `PeriodosCursosPantallasTests` (4) | Las pantallas de M13 responden y exigen `gestionar_usuarios`; el formulario muestra el traslape; matricular y quitar desde la pantalla; curso con nombre repetido |
| `FiltrosJerarquicosTests` (6) | Parámetros incompatibles descartados con aviso; valores no numéricos o inexistentes; el curso completa período y año; la pantalla muestra el aviso; el JSON solo ofrece opciones compatibles y limpia hijos; los filtros se conservan al paginar y ordenar |
| `IndicadoresReportesTests` (4) | Indicadores con datos conocidos (2 estudiantes, 3 intentos, promedio 3,00, 66,7 %); estudiantes frente a intentos; los EN_CURSO no entran y se avisa; con eje, los indicadores salen de sus respuestas |
| `SieteConsultasTests` (7) | Cada consulta devuelve sus filas; por período y por curso; desempeño por eje sin nota; orden por calificación y por nombre; historial con gráfico; preguntas difíciles primero; "Sin resultados" |
| `ExportacionExcelTests` (5) | El Excel A tiene todas las filas (16, más de una página) y el formato pedido; los Excel B y C; sin datos sale "Sin resultados"; misma validación que la pantalla; el comando genera los 3 archivos |
| `SeguridadReportesTests` (3) | Sin sesión: login o 401; un estudiante recibe 403 aunque cambie parámetros; el Docente Evaluador sí entra |
| `FiltroEstudianteBusquedaTests` (7) | Búsqueda por parte del nombre en minúsculas; por código; sin coincidencias; el estudiante elegido tiene prioridad sobre el texto; un estudiante sin matrícula se encuentra con todo en "Todos" pero no con un curso elegido; el Excel respeta la búsqueda; `q` se conserva en la paginación y en el Excel |

---

## h) Reglas de negocio y dónde están

| Regla | Qué dice | Dónde está |
|-------|----------|------------|
| Escala 0 a 5 | `nota_5 = calificacion / calificacion_maxima × 5`, con dos decimales. Así se comparan cuestionarios con distinta nota máxima | `consultas.nota_5()` (Python) y `consultas._expresion_nota_5()` (SQL). Una prueba confirma que dan lo mismo |
| La nota original | `calificacion = puntaje obtenido / puntaje total × nota máxima` | `cuestionarios/calificacion.py` (de un avance anterior) |
| Aprobado | Es el campo `intentos.aprobado`, que se fija con la nota de aprobación de cada cuestionario. No se recalcula con `nota_5` | `calificacion.py` lo guarda; `consultas.resumen()` y `_agregados_nota()` lo cuentan |
| Intentos que cuentan | Solo FINALIZADO y EXPIRADO. Los EN_CURSO se listan, pero no entran en promedios ni porcentajes | `consultas.ESTADOS_TERMINADOS`, `terminados()`, `resumen()` y `respuestas_terminadas()` |
| Estudiantes frente a intentos | Estudiantes = personas distintas (`Count(codigo, distinct=True)`); intentos = presentaciones | `consultas.resumen()`; la pantalla lo explica bajo las tarjetas |
| Desempeño por eje | Registradas, aciertos, errores y % de aciertos. No existe nota por eje | `consultas._conteos_respuestas()` y `aciertos_por_eje()` |
| Un período por intento | Períodos sin traslape y una matrícula por estudiante en cada período | `academico/models.py` (`clean()` e índices) |

---

## i) Propuesta para repartir la explicación

| Integrante | Tema | Archivos | Qué debe dominar |
|------------|------|----------|------------------|
| **Kevin** | Modelo de datos y M13 | `academico/` (models, admin, migración), `forms_academico.py`, `views_academico.py`, plantillas `periodo_*` y `curso_*` | Por qué es una app aparte; las 3 tablas; las dos validaciones (`clean()` e índices únicos); cómo se matricula |
| **Leyder** | Consultas y reglas | `cuestionarios/reportes/consultas.py` | Cómo `intentos_base()` une un intento con su curso (`Subquery`, `OuterRef`); la escala 0 a 5; terminados frente a en curso; las 7 consultas con `annotate`, `aggregate`, `Count`, `Avg`, `Min` y `Max` |
| **Alejandro** | Pantalla, filtros y seguridad | `reportes/filtros.py`, `views_reportes.py`, `reportes.html`, y los cambios en `permisos.py` y `urls.py` | Filtros jerárquicos y su validación en el servidor; el JSON y el JavaScript; la búsqueda `q` y la prioridad del estudiante elegido; JWT, 401 y 403 |
| **Steve** | Excel, comandos y pruebas | `reportes/excel.py`, `exportar_reportes.py`, `cargar_datos_reportes.py`, las clases de prueba del módulo en `tests.py` y la carpeta `reportes_demo/` | Por qué el Excel usa la misma función de filtros; formato y "Sin resultados"; cómo se marcan y limpian los datos demo; qué demuestra cada prueba |

Cada uno debería poder seguir el recorrido de la sección e) hasta su parte.

---

## j) Preguntas probables del profesor

**¿Por qué no agregaron curso o período a la tabla `intentos`?**
Las 9 tablas del simulador no se pueden modificar. El intento ya guarda el
código del estudiante y la fecha: con eso se busca la matrícula del período
que contiene esa fecha.

**¿Qué pasa si un estudiante tiene dos matrículas en el mismo período?**
No puede pasar. `Matricula.clean()` lo rechaza con un mensaje, y además hay
un índice único (`estudiante`, `periodo`) en MariaDB. Por eso cada intento
cae, como máximo, en un curso.

**¿Y si los períodos se cruzan?**
`PeriodoAcademico.clean()` lo impide, incluso entre años distintos. Si se
pudieran cruzar, un intento caería en dos períodos y se contaría dos veces.

**¿Cómo funciona `intentos_base()`?**
A cada intento le pega, con una subconsulta (`Subquery`), los datos de la
matrícula que coincide con su código y su fecha. El resultado es un queryset
normal al que se le pueden aplicar filtros, agrupar y contar.

**¿Por qué existe una escala de 0 a 5 si cada cuestionario tiene su nota máxima?**
Para poder comparar y promediar notas de cuestionarios distintos. Un 3 sobre
4 y un 3,75 sobre 5 son el mismo desempeño.

**¿El aprobado se calcula con la nota de 0 a 5?**
No. Se usa el campo `aprobado` que guardó la calificación, según la nota de
aprobación de ese cuestionario. Así el reporte no contradice lo que vio el
estudiante.

**¿Por qué los intentos en curso no cuentan?**
Todavía no tienen nota. Si contaran como cero, bajarían el promedio sin que
el estudiante haya terminado.

**¿Cuál es la diferencia entre estudiantes e intentos?**
Estudiantes son personas distintas; intentos son presentaciones. Una persona
con dos intentos suma 1 estudiante y 2 intentos.

**¿Por qué no hay nota por eje?**
La nota es del intento completo. Por eje solo se puede medir con verdad
cuántas respuestas hubo y cuántas fueron correctas.

**¿Qué pasa si alguien cambia los parámetros en la URL?**
`leer_filtros()` valida todo en el servidor y descarta lo incompatible con un
aviso. La pantalla, el JSON y el Excel usan la misma función, así que no hay
forma de saltársela.

**¿Cómo garantizan que el Excel trae lo mismo que la pantalla?**
Usa `leer_filtros()` y las mismas funciones de `consultas.py`, solo que sin
paginar. Una prueba compara el número de filas: 16 en el Excel frente a 16 en
la consulta.

**¿Un estudiante puede ver los reportes?**
No. No tiene `consultar_resultados` y recibe 403 aunque escriba la URL. Sus
propios resultados los ve en su panel y en la página de su intento, que solo
abre el dueño.

**¿Por qué el JSON de opciones responde 401 y no redirige al login?**
Lo llama el JavaScript con `fetch`. Una redirección le devolvería una página
HTML que no puede usar; con 401 sabe que la sesión venció.

**¿Cómo cargaron los intentos de prueba si hay un trigger que los bloquea?**
Se crea el cuestionario DISPONIBLE con fechas del período, se insertan los
intentos dentro de ese rango (el trigger los acepta) y al final se cierra el
cuestionario.

**¿Cómo se diferencian los datos de prueba de los reales?**
Con marcas: `[DEMO]` en la descripción del cuestionario y en la
retroalimentación de las preguntas, el grupo "Datos demo" en los
estudiantes y `es_demo` en los períodos. `--limpiar` solo borra lo que tiene
esas marcas.

**¿Por qué la búsqueda "ana" encuentra "Ána" o "ANA"?**
En el servidor, `icontains` en MariaDB no distingue mayúsculas ni tildes por
la collation `utf8mb4_unicode_ci`. En el navegador, el JavaScript quita las
tildes antes de comparar.
