# Módulo de consultas, reportes y exportación a Excel

Paso 1 (los datos): de dónde salen los filtros de los reportes (año, período,
curso, eje temático), cómo se une cada intento con ellos y qué regla se usa
para la nota. Paso 2 (al final): la pantalla, las 7 consultas, los Excel, la
seguridad y las evidencias para el profesor.

## Modelos

Las 9 tablas del simulador no cambian (`managed = False`). Las tablas nuevas
están en la app `academico` y se crean con su migración `0001_initial`:
`periodos_academicos`, `cursos` y `matriculas`. El **eje temático** es la tabla
`categorias` que ya existía.

```mermaid
erDiagram
    PERIODOS_ACADEMICOS ||--o{ CURSOS : "tiene"
    CURSOS ||--o{ MATRICULAS : "tiene"
    PERIODOS_ACADEMICOS ||--o{ MATRICULAS : "copia del período del curso"
    AUTH_USER ||--o{ MATRICULAS : "estudiante"
    AUTH_USER ||..o{ INTENTOS : "username = codigo_participante (sin FK)"
    CUESTIONARIOS ||--o{ INTENTOS : "tiene"
    INTENTOS ||--o{ RESPUESTAS_INTENTO : "una por pregunta (R09)"
    PREGUNTAS ||--o{ RESPUESTAS_INTENTO : "responde"
    CATEGORIAS ||--o{ PREGUNTAS : "eje temático"
    CUESTIONARIOS ||--o{ CUESTIONARIO_PREGUNTAS : "incluye"
    PREGUNTAS ||--o{ CUESTIONARIO_PREGUNTAS : "está en"

    PERIODOS_ACADEMICOS {
        bigint id PK
        smallint anio
        varchar nombre "ej. 2026-1; único con anio"
        date fecha_inicio
        date fecha_fin "mayor que fecha_inicio (CHECK)"
        bool activo
        bool es_demo "lo borra cargar_datos_reportes --limpiar"
    }
    CURSOS {
        bigint id PK
        varchar nombre "ej. Sexto A; único con periodo"
        bigint periodo_id FK
        bool activo
    }
    MATRICULAS {
        bigint id PK
        bigint curso_id FK
        int estudiante_id FK "auth_user"
        bigint periodo_id FK "único con estudiante"
        date fecha
    }
    INTENTOS {
        bigint id PK
        bigint cuestionario_id FK
        varchar codigo_participante "= auth_user.username"
        datetime fecha_inicio
        decimal calificacion "escala del cuestionario"
        bool aprobado
        varchar estado "EN_CURSO, FINALIZADO, EXPIRADO"
    }
    CUESTIONARIOS {
        bigint id PK
        decimal calificacion_maxima
        decimal calificacion_aprobacion
    }
    RESPUESTAS_INTENTO {
        bigint id PK
        bigint intento_id FK
        bigint pregunta_id FK
        bigint opcion_id FK "NULL = sin responder"
        bool es_correcta
    }
    PREGUNTAS {
        bigint id PK
        bigint categoria_id FK
    }
    CATEGORIAS {
        bigint id PK
        varchar nombre "eje temático"
    }
```

## Ruta de los datos

```text
Estudiante (auth_user)
  └─ matriculas ─ cursos ─ periodos_academicos        filtros: año, período, curso
        ▲
        │  username = intentos.codigo_participante
        │  y el período contiene la FECHA de intentos.fecha_inicio
        │
intentos ─ respuestas_intento ─ preguntas ─ categorias filtro: eje temático
```

1. Las tablas del simulador no tienen llave foránea al usuario. Por eso el
   intento se une con el estudiante por su código:
   `intentos.codigo_participante = auth_user.username`.
2. De todas las matrículas del estudiante se toma la del período cuyo rango
   `[fecha_inicio, fecha_fin]` contiene la fecha del intento. Se compara la
   fecha, no la hora: un intento a las 23:30 del último día cuenta en ese
   período.
3. Dos reglas garantizan que cada intento caiga **como máximo en un curso**:
   - **Los períodos no se traslapan**, ni dentro del mismo año ni entre años.
     Lo valida `PeriodoAcademico.clean()`; el formulario y el admin muestran
     el mensaje.
   - **Un estudiante tiene una sola matrícula por período.** Lo valida
     `Matricula.clean()` y además lo garantiza un índice único
     (`estudiante`, `periodo`) en MariaDB.
4. Si el intento no cae en ningún período, o el estudiante no estaba
   matriculado, período y curso quedan en `NULL`. El intento sigue en la
   consulta, solo sin esos filtros.
5. El eje temático sale de cada respuesta:
   `respuestas_intento → preguntas → categorias`.

La consulta está en un solo lugar, `cuestionarios/reportes/consultas.py`; la
pantalla y los Excel no repiten SQL:

| Función | Qué devuelve |
|---------|--------------|
| `intentos_base()` | Intentos anotados con `fecha_intento`, `matricula_id`, `curso_id`, `curso_nombre`, `periodo_id`, `periodo_nombre`, `anio` y `nota_5` (`Subquery` del ORM) |
| `respuestas_base()` | Respuestas con `eje_id`, `eje_nombre` y los mismos datos de período y curso de su intento |
| `filtrar(qs, filtros)` | Filtros comunes: `anio`, `periodo`, `curso`, `cuestionario`, `estudiante` y `eje` |
| `terminados(qs)` | Solo FINALIZADO y EXPIRADO |
| `resumen(qs)` | Total, terminados, en curso, estudiantes distintos, aprobados, promedio, mínima y máxima de `nota_5`, y % de aprobados |
| `aciertos_por_eje(qs)` | Registradas, respondidas, aciertos, errores, sin responder y % de aciertos por eje (solo de intentos terminados) |

## Reglas de la nota

**Escala de 0,0 a 5,0.** Cada cuestionario puede tener otra nota máxima, así
que los reportes llevan todas las notas a la misma escala:

```text
nota_5 = calificacion / calificacion_maxima × 5        (dos decimales, redondeo a la mitad hacia arriba)

Ejemplos:  3,00 de 4   -> 3,75
           70 de 100   -> 3,50
           4,20 de 5   -> 4,20
```

`calificacion` la calcula `cuestionarios/calificacion.py`:

```text
calificacion = puntaje obtenido / puntaje total × calificacion_maxima
```

- **Aprobado** es el campo `intentos.aprobado`. Lo fija `calificacion.py`
  con la nota de aprobación de cada cuestionario y **no se recalcula con
  `nota_5`**. Un 2,50 sobre 5 puede contar como aprobado si ese cuestionario
  aprobaba con 2,00 de 4.
- **Intentos terminados** son los FINALIZADO y EXPIRADO. Los EN_CURSO aún no
  tienen nota: se pueden listar, pero **no entran en promedios ni en
  porcentajes**.

La regla existe dos veces, en Python (`consultas.nota_5()`) y como expresión
SQL (`intentos_base()`). Una prueba comprueba que dan el mismo resultado.

## Pantallas

**M13 Períodos y cursos** (funcionalidad `gestionar_usuarios`), en
`/periodos/`:
- crear y editar períodos;
- agregar cursos a cada período;
- en cada curso, matricular estudiantes (selección múltiple) y quitar
  matrículas.

No hay botón de borrar: los períodos y cursos se desactivan. El admin de
Django (solo superusuarios) también tiene los tres modelos.

## Datos de demostración

```bash
python manage.py cargar_datos_reportes            # se puede repetir: no duplica
python manage.py cargar_datos_reportes --limpiar  # borra SOLO lo marcado
```

**Qué crea:**

| Dato | Detalle |
|------|---------|
| Períodos | 2025-1, 2025-2, 2026-1 y 2026-2, con Sexto A y Sexto B cada uno |
| Estudiantes | EST-3001 a EST-3008, 4 por curso, matriculados en todos los períodos. La contraseña es `DEMO_CLAVE_ESTUDIANTE` de `.env` |
| Preguntas | 4 por cada eje activo |
| Cuestionarios | 2 por período (Diagnóstico y Simulacro), con 2 preguntas de cada eje |
| Intentos | FINALIZADOS, con aciertos y errores que varían por estudiante y por eje. Se generan con una semilla fija, así que siempre dan los mismos datos |

**Casos límite incluidos:**
- **2025-2 sin registros:** tiene cursos y matrículas, pero no cuestionarios.
- **EST-3008 sin intentos:** está matriculado, pero nunca presenta.
- **Un intento EN_CURSO** (EST-3001) en el Simulacro de 2026-2, que sigue
  DISPONIBLE. Dura 90 minutos: si EST-3001 abre el examen después, el sistema
  lo marca EXPIRADO y lo califica.

**Cómo se respeta el trigger `trg_intentos_bi`:** cada cuestionario se crea
DISPONIBLE con fechas dentro de su período. Los intentos se insertan con
`fecha_inicio` en ese rango y se califican con `calificar_intento()`. Al
final el cuestionario queda CERRADO, salvo el que sigue abierto.

**Marcas.** `--limpiar` borra solo lo que lleva una de estas marcas:

| Dato | Marca |
|------|-------|
| Cuestionarios | La descripción empieza por `[DEMO]` (el nombre no cambia) |
| Preguntas | La retroalimentación empieza por `[DEMO]` (el enunciado no cambia) |
| Estudiantes | Están en el grupo de Django **Datos demo**, además del rol Estudiante. Tienen correo `@demo.sabertyt.edu.co` |
| Períodos | `es_demo = True`. Sus cursos y matrículas se borran con el período |

Orden en que `--limpiar` borra:
1. Respuestas e intentos de los cuestionarios demo.
2. Relaciones cuestionario-pregunta.
3. Cuestionarios demo.
4. Preguntas demo que no estén en ningún cuestionario real.
5. Usuarios del grupo "Datos demo".
6. Períodos con `es_demo`.

**Seguridad de los datos reales:**
- Si ya existe un usuario real con el mismo código, o un período real con el
  mismo nombre, el comando se detiene sin crear nada.
- Si un estudiante demo presenta un cuestionario real, ese intento no se
  borra: no lleva marca, y los intentos no tienen llave foránea al usuario.


---

# Paso 2: pantalla de consultas, reportes y Excel

## Archivos

| Archivo | Qué hace |
|---------|----------|
| `cuestionarios/reportes/filtros.py` | `leer_filtros()`: única puerta de entrada de los filtros. Valida en orden jerárquico, descarta lo incompatible con aviso y arma las opciones de cada nivel (`opciones()`). |
| `cuestionarios/reportes/consultas.py` | Consulta base, reglas de la nota, indicadores y las 7 consultas (ORM: `annotate`, `aggregate`, `Count`, `Avg`, `Min`, `Max`, `Subquery`). |
| `cuestionarios/reportes/excel.py` | Reportes A, B y C con openpyxl: `exportar(tipo, filtros)`. |
| `cuestionarios/views_reportes.py` | Pantalla (`ReportesView`), JSON de opciones (`reportes_opciones`) y descarga (`reportes_exportar`). |
| `cuestionarios/templates/cuestionarios/reportes.html` | Pantalla: filtros, indicadores, pestañas de las 7 consultas, gráfico SVG del historial y JavaScript de los filtros. |
| `cuestionarios/management/commands/exportar_reportes.py` | Genera los Excel desde la consola, con la misma función. |

**URL (módulo M12 Consultas y reportes, funcionalidad `consultar_resultados`):**

| URL | Qué es |
|-----|--------|
| `/reportes/?anio=&periodo=&curso=&eje=&estudiante=&buscar=&orden=&consulta=&page=` | Pantalla |
| `/reportes/opciones/?…` | JSON con las opciones compatibles (lo usa el JavaScript) |
| `/reportes/exportar/A/?…` (también `B` y `C`) | Descarga del Excel con los mismos filtros |

## Filtros jerárquicos

**Año → Período → Curso / grupo → Eje temático → Estudiante.** Todos tienen la
opción "Todos".

| Filtro | Ofrece solo |
|--------|-------------|
| Período | Los del año elegido |
| Curso | Los del período elegido (o de los períodos del año) |
| Eje | Las categorías con respuestas registradas en los intentos del año, período y curso elegidos |
| Estudiante | Los matriculados en el curso, período o año elegido. El cuadro "Buscar nombre o código" reduce esa lista |

- **En el navegador:** al cambiar cualquier filtro, el JavaScript llama a
  `/reportes/opciones/` con todos los valores. Vuelve a llenar los niveles y
  limpia los hijos que dejaron de valer, avisando cuáles.
- **En el servidor, siempre:** `leer_filtros()` vuelve a validar cada
  parámetro que llega por la URL:
  - lo que no es un número, no existe o no es compatible con su padre se
    **descarta**, con un aviso en la pantalla (por ejemplo, "Se descartó el
    período 2025-1: no pertenece al año 2026.");
  - si se elige un curso sin período, se completan su período y su año;
  - la pantalla, el JSON, el Excel y el comando usan la misma función, así
    que un parámetro manipulado nunca llega a la consulta.
- **Paginación, orden y pestañas** se conservan con `{% querystring %}`,
  porque solo cambian `page`, `orden` o `consulta`.
- **Orden:** por nombre, por fecha (más reciente primero) o por calificación
  (mayor a menor; los intentos en curso, sin nota, van al final).

## Indicadores

Salen de `consultas.resumen()`, solo con intentos **terminados** (FINALIZADO o
EXPIRADO) que cumplen los filtros:

| Indicador | Cómo se calcula |
|-----------|-----------------|
| Estudiantes | Personas distintas: `Count('codigo_participante', distinct=True)` |
| Intentos terminados | Presentaciones. Un estudiante con 2 intentos suma 1 estudiante y 2 intentos; la pantalla lo explica debajo de las tarjetas |
| Promedio, nota mínima y nota máxima | `Avg`, `Min` y `Max` de `nota_5` (escala 0 a 5) |
| % de aprobación | Intentos con `aprobado = 1` ÷ intentos terminados |

- Los intentos en curso no entran: la pantalla dice cuántos hay.
- **Con un eje elegido** aparece además "Indicadores del eje" (de
  `consultas.indicadores_eje()`), que **sale de las respuestas de ese eje**:
  estudiantes, respuestas registradas, aciertos, errores, sin responder y %
  de aciertos.
- La nota del intento no se parte por eje. Con un eje elegido, la pantalla
  aclara que la nota mostrada es la del intento completo.

**Definiciones para las respuestas** (las mismas en la pantalla y en los Excel):

| Término | Significa |
|---------|-----------|
| Registradas | Filas de `respuestas_intento`: una por pregunta presentada |
| Respondidas | Con una opción marcada |
| Aciertos | `es_correcta = 1` |
| Errores | Respondidas que no son correctas |
| Sin responder | Sin opción; cuentan como no acertadas |
| % de aciertos | Aciertos ÷ registradas × 100, con un decimal |

## Las 7 consultas

Todas usan los mismos filtros y están en `cuestionarios/reportes/consultas.py`.

| # | Consulta | Función | Cómo funciona |
|---|----------|---------|---------------|
| 1 | Consolidado general | `consolidado(intentos, orden)` | Un intento por fila: estudiante, simulacro, fecha, período, curso, nota 0–5 y estado. Incluye los EN_CURSO (sin nota) |
| 2 | Resultados por año y período | `por_periodo(intentos)` | `values('anio', 'periodo')` + `annotate`: estudiantes, intentos, promedio, mínima, máxima y % de aprobación. Solo terminados |
| 3 | Resultados por curso | `por_curso(intentos)` | Lo mismo, agrupado por año, período y curso |
| 4 | Desempeño por eje | `aciertos_por_eje(respuestas)` | Por categoría: registradas, respondidas, correctas, errores, sin responder y % de aciertos. **No calcula nota por eje** |
| 5 | Calificaciones por estudiante | `por_estudiante(intentos, orden)` | Por código: intentos, promedio, mínima, máxima, aprobados y último intento |
| 6 | Historial individual | `historial(intentos)` | Exige elegir un estudiante. Muestra sus intentos en orden cronológico, con respondidas, aciertos y errores (subconsultas). Un **gráfico SVG** muestra la evolución de su nota (solo intentos terminados); la tabla de abajo tiene los mismos valores |
| 7 | Preguntas de mayor dificultad | `preguntas_dificiles(respuestas)` | Por pregunta: eje, total de respuestas, errores, sin responder y % de acierto, del menor al mayor |

## Exportación a Excel

**Cómo funciona:**
- El botón "Exportar a Excel" abre `/reportes/exportar/<A|B|C>/` con los
  filtros **ya validados** de la pantalla.
- La vista vuelve a pasar los parámetros por `leer_filtros()` y llama a
  `excel.exportar()`, que usa las mismas funciones de `consultas.py`.
- Exporta **todos** los registros, no solo la página visible.

| Reporte | Hojas y columnas |
|---------|------------------|
| A · Consolidado general | **Consolidado:** año, período, curso, estudiante, código, simulacro, fecha, calificación (0,00), estado. **Promedio por estudiante:** código, estudiante, intentos terminados, promedio, mínima, máxima, aprobados, % de aprobación |
| B · Desempeño por eje | Año, período, curso, eje, respuestas registradas, aciertos, errores, sin responder, % de aciertos |
| C · Historial individual | Estudiante, código, curso, período, simulacro, fecha, preguntas respondidas, aciertos, errores, nota final, estado. Un intento por fila en orden cronológico. Sin estudiante elegido, incluye a todos los del filtro, ordenados por estudiante y fecha |

**Formato de todos los reportes:**
- Filas 1 a 3: nombre del reporte, fecha y hora de generación (hora de
  Colombia) y filtros aplicados.
- Fila 5: encabezados en negrita, con el fondo azul petróleo del diseño.
- Notas con formato `0.00`, porcentajes `0.0` y fechas `dd/mm/yyyy hh:mm`.
- Columnas de ancho legible y encabezado fijo al desplazarse.

**Sin registros:** el archivo sale con sus encabezados y una fila "Sin
resultados", nunca con un error.

**Nombre del archivo:** `Reporte_<tipo>_<período o año>_<curso>_<eje>_<estudiante>_<AAAAMMDD>.xlsx`,
sin tildes ni espacios. Por ejemplo, `Reporte_Consolidado_2026-2_SextoA_20261106.xlsx`.

**Desde la consola:**

```bash
python manage.py exportar_reportes --tipo A --periodo 2026-2 --curso "Sexto A"
python manage.py exportar_reportes --tipo B --anio 2026
python manage.py exportar_reportes --tipo C --estudiante EST-3002
```

## Seguridad

- **Pantalla y descarga:** exigen JWT (cookie) y la funcionalidad
  `consultar_resultados`, verificada en el servidor con `has_perm`. Sin
  sesión llevan al login; sin permiso responden 403 con la página propia.
- **JSON de opciones:** sin sesión responde 401 en JSON (no redirige,
  porque lo llama el JavaScript); sin permiso, 403 en JSON.
- **Estudiantes:** el rol Estudiante no tiene `consultar_resultados`, así que
  recibe 403 en las tres URL aunque cambie los parámetros. Sus propios
  resultados los ve en su panel y en `/intentos/<id>/resultado/`, que solo
  abren el dueño del intento (otro estudiante recibe 404).
- **Parámetros:** todos pasan por `leer_filtros()`:
  - números de máximo 9 dígitos;
  - búsqueda de máximo 60 caracteres y código de máximo 50;
  - `orden` y `consulta` solo aceptan valores de una lista;
  - el tipo de Excel solo puede ser A, B o C (otro da 404).

## Evidencias para el profesor

1. **Pantalla:** `/reportes/` con los 5 filtros, Consultar y Limpiar filtros,
   los 6 indicadores, la tabla paginada de 10, el aviso "Sin resultados" y el
   recuadro con la regla de aprobación.
2. **Filtros jerárquicos:**
   - al elegir el año 2025, el período solo ofrece 2025-1 y 2025-2;
   - al cambiar de año se limpian el período y el curso;
   - con la URL manipulada `/reportes/?anio=2026&periodo=<id de 2025-1>`
     aparece el aviso "Se descartó el período…".
3. **Indicadores:** la tarjeta "Estudiantes" frente a "Intentos terminados".
   EST-3002 tiene 2 intentos en el Simulacro de cada período y suma 1 y 2.
4. **Las 7 consultas en pestañas.** El historial de EST-3002 trae el gráfico
   de su nota.
5. **Excel en `reportes_demo/`**, generados con la misma función:
   - `Reporte_Consolidado_2026-2_SextoA_20261106.xlsx`;
   - `Reporte_DesempenoEje_2026_20261106.xlsx`;
   - `Reporte_Historial_EST-3002_20261106.xlsx`.
6. **Pruebas:** `python manage.py test cuestionarios`. Las clases
   `FiltrosJerarquicosTests`, `IndicadoresReportesTests`,
   `SieteConsultasTests`, `ExportacionExcelTests` y `SeguridadReportesTests`
   cubren:
   - parámetros incompatibles descartados;
   - indicadores con datos conocidos;
   - estudiantes frente a intentos;
   - intentos en curso excluidos;
   - el Excel con las mismas filas que la consulta (16, más de una página);
   - exportación sin datos;
   - acceso sin sesión (login o 401) y sin permiso (403).
7. **Código:** cada consulta es una función del ORM en
   `cuestionarios/reportes/consultas.py`; nada está fijo en el HTML.
