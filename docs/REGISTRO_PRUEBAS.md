# Registro de pruebas: prueba funcional de extremo a extremo

- **Automáticas:** `python manage.py test`. Último resultado: 230 pruebas, ejecutadas el 27/11/2026 **sobre SQLite temporal, porque el servicio MariaDB estaba detenido**.
  - Las 228 pruebas restantes pasaron.
  - Las 2 que fallan (`EscalaNotaTests.test_la_consulta_usa_la_misma_regla`, con nota máxima 4 y 100) se deben a que SQLite divide decimales como enteros. Esa prueba no cambió en esta actividad.
  - **Pendiente:** repetir la ejecución con MariaDB y anotar el resultado aquí.
- **Manuales:** siga `docs/GUION_PRUEBA_E2E.md` y llene las columnas "Resultado obtenido" y "Estado".

Estados: ✅ pasa · ❌ falla · ⏳ pendiente.

## 1. Pruebas pedidas por el profesor (`PruebasFuncionalesProfesorTests`)

| # | Caso | Pasos | Resultado esperado | Resultado obtenido | Estado | Incidencia pendiente |
|---|---|---|---|---|---|---|
| 1 | Plantilla correcta se importa | Subir 3 filas válidas (3 ejes, con dificultad) y confirmar | 3 válidas; "3 preguntas vinculadas a "Simulacro E2E" (ahora tiene 3)"; enlace al cuestionario; 3 dificultades guardadas | Igual al esperado (`test_01`) | ✅ | — |
| 2 | Campos vacíos o respuesta fuera de A–D | Subir filas: enunciado vacío, categoría vacía, respuesta E, respuesta vacía, V/F con C, puntaje 0 | Todas ERROR, con el motivo por columna, visible en la vista previa; no se crea ninguna pregunta | Igual (`test_02`) | ✅ | — |
| 3 | Evaluación cerrada o inactiva | Cuestionario CERRADO y luego BORRADOR; iniciar por pantalla y por API | No se crea intento; la API responde 409 | Igual (`test_03`) | ✅ | — |
| 4 | Máximo de intentos | 1 intento permitido; entregar y volver a iniciar | Sigue habiendo 1 intento; mensaje con el motivo; ya no aparece en el Inicio | Igual (`test_04`) | ✅ | — |
| 5 | Doble envío | Finalizar dos veces (el segundo con otras respuestas) | 1 entrega FINALIZADO, nota 2,50 sin cambios | Igual (`test_05`) | ✅ | — |
| 6 | Estadísticas del docente | 4 estudiantes presentan; abrir Resultados | Participantes, aprobados, reprobados, promedio, mín/máx, distribución y aciertos iguales a lo guardado en `intentos` y `respuestas_intento` | Igual (`test_06`) | ✅ | — |
| 7 | Estudiante en funciones del docente | Estudiante abre cuestionarios, crear, editar, importar, resultados, Excel, reportes y API | 403 en todas | Igual (`test_07`) | ✅ | — |
| 8 | Docente ajeno | Otro docente abre Resultados, Excel y Preguntas del cuestionario | 403; no aparece en su lista ni en sus reportes | Igual (`test_08`) | ✅ | — |
| 9 | Contraseña | Contraseña incorrecta y luego la correcta | La incorrecta no crea intento; la correcta abre el examen; guardada con hash | Igual (`test_09`) | ✅ | — |
| 10 | No matriculado | Evaluación asignada a Grupo E2E; estudiante fuera del curso | No la ve ni la puede iniciar; el matriculado sí la ve | Igual (`test_10`) | ✅ | — |

## 2. Otras pruebas automáticas por fase

| Fase | Clase | Qué verifica | Pruebas | Estado |
|---|---|---|---|---|
| A | `PropiedadCuestionariosTests` | Dueño al crear (pantalla y API), contraseña con hash, docente solo ve lo suyo (pantallas, API, importación, reportes, Excel), sin dueño solo el admin | 12 | ✅ |
| C | `EstudianteEvaluacionTests` | Cursos asignados, intentos restantes, contraseña (HTML y API 403), entrega idempotente (pantalla, servicio y API), botón deshabilitado, temporizador, confirmación con y sin nota | 9 | ✅ |
| D | `ResultadosDocenteTests` | Mejor intento por estudiante, resumen por estudiante y por intento, distribución (el 5 en 4–5), preguntas y ejes contra lo guardado, Excel Reporte D, botón en la lista, 403 | 8 | ✅ |
| B | `PlantillaDificultadTests`, `DificultadFormularioTests` | Hojas Preguntas e Instrucciones completas, fila de ejemplo válida, dificultad válida e inválida, mensaje "vinculadas … (ahora tiene M)", dificultad en el formulario manual y el detalle | 6 | ✅ |
| Demo | `PreparacionDemoE2ETests` | Cuentas y matrículas, credenciales impresas, idempotente, no toca cuentas reales, `--limpiar` solo borra lo marcado (no DOC-014 ni DOC-090) | 6 | ✅ |
| Demo | `GuionE2ETests` | El Excel con errores da 15/10/1/4; el recorrido del guion da exactamente los resultados del punto 25; los Excel de `excel/` son los de `demo_e2e.py` | 3 | ✅ |

## 3. Pruebas manuales (llenar durante la sustentación)

| # | Caso (punto del guion) | Usuario | Resultado esperado | Resultado obtenido | Estado | Incidencia pendiente |
|---|---|---|---|---|---|---|
| M1 | Plantilla con dos hojas (20) | DOC-DEMO | Preguntas + Instrucciones completas | | ⏳ | |
| M2 | Crear evaluación en BORRADOR (21) | DOC-DEMO | Estado BORRADOR, dueño DOC-DEMO | | ⏳ | |
| M3 | Vista previa del Excel con errores (22) | DOC-DEMO | 15 leídas, 10 válidas, 1 duplicada, 4 con error, cada una con su motivo | | ⏳ | |
| M4 | Confirmar el Excel correcto (22) | DOC-DEMO | "10 preguntas vinculadas a "Simulacro E2E" (ahora tiene 10)" | | ⏳ | |
| M5 | Activar (22) | DOC-DEMO | DISPONIBLE | | ⏳ | |
| M6 | Presentar EST-E2E-1 a 4 (23) | EST-E2E-1…4 | Notas 4,50 / 3,50 / 2,50 / 1,50 y confirmación de entrega | | ⏳ | |
| M7 | Contraseña incorrecta (24) | EST-E2E-1 | "La contraseña … no es correcta", sin intento | | ⏳ | |
| M8 | Reenviar el examen (24) | EST-E2E-1 | "Su entrega ya estaba registrada", nota igual | | ⏳ | |
| M9 | No matriculado (24) | EST-2031 | No ve la evaluación | | ⏳ | |
| M10 | Resultados (25) | DOC-DEMO | 4 participantes, 2 aprobados, promedio 3,00, distribución 0/1/1/1/1, Lectura mejor e Inglés más difícil | | ⏳ | |
| M11 | Exportar Excel (26) | DOC-DEMO | 5 hojas con el formato de los reportes | | ⏳ | |
| M12 | 403 a DOC-090 (26) | DOC-090 | 403 "pertenece a otro docente" | | ⏳ | |
| M13 | 403 al estudiante (26) | EST-E2E-1 | 403 | | ⏳ | |
| M14 | El administrador ve todo (26) | ADM-001 | Abre los resultados; columna Dueño | | ⏳ | |

## 4. Incidencias conocidas

| # | Descripción | Impacto | Acción |
|---|---|---|---|
| I1 | El servicio MariaDB estaba detenido; las pruebas se ejecutaron sobre SQLite | Faltan las pruebas sobre MariaDB | Iniciar MariaDB (`Start-Service MariaDB` como administrador), ejecutar `migrate` y `test`, y anotar el resultado |
| I2 | El rol "Docente Evaluador" no tiene "Importar preguntas" | DOC-DEMO no puede importar sin el paso 6 de la preparación | El administrador lo activa en Roles (el comando no cambia roles) |
