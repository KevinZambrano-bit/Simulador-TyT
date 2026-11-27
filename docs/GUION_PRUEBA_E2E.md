# Guion de la prueba funcional de extremo a extremo

Recorrido del profesor (puntos 20 a 26): el docente prepara e importa preguntas, configura la evaluación, cuatro estudiantes la presentan (dos aprueban y dos reprueban), el docente consulta y exporta los resultados, y un docente ajeno recibe 403.

> **Supuesto:** la numeración 20 a 26 sigue el orden natural del recorrido. Si el enunciado del profesor agrupa los puntos de otra forma, cambie solo los títulos; los pasos y los resultados esperados no cambian.
>
> Los datos de este guion están en `cuestionarios/demo_e2e.py`. La prueba automática `GuionE2ETests.test_recorrido_completo_da_los_resultados_del_guion` hace este mismo recorrido y comprueba los resultados de la sección 25.

## Preparación (antes de la sustentación)

1. **Base y migraciones.** Inicie MariaDB y ejecute `python manage.py migrate`.
2. **Roles y cuentas base.** Ejecute `python manage.py crear_roles --demo`. Crea ADM-001, DOC-014 y el rol "Docente Evaluador".
3. **Período actual y DOC-090.** Ejecute `python manage.py cargar_datos_reportes`. Crea el período 2026-2, que contiene la fecha de hoy, y al docente DOC-090 con sus cuestionarios.
4. **Variables en `.env`.** Agregue (con sus propios valores):
   ```
   DEMO_CLAVE_E2E_DOCENTE=...
   DEMO_CLAVE_E2E_ESTUDIANTE=...
   ```
5. **Cuentas de la prueba.** Ejecute `python manage.py preparar_demo_e2e --excel`. El comando imprime las credenciales de DOC-DEMO y de EST-E2E-1 a EST-E2E-4, todos matriculados en el curso **Grupo E2E**, y escribe los dos Excel en `excel/`.
6. **Permiso de importar.** El rol "Docente Evaluador" no tiene **Importar preguntas** y el comando no cambia roles. Si el comando muestra ese aviso:
   - ingrese como **ADM-001**;
   - vaya a **Roles → Docente Evaluador → Editar**;
   - marque **Importar preguntas** y guarde.

   Esto también le da ese permiso a DOC-014.
7. **Abrir el servidor.** Ejecute `python manage.py runserver`. Use una ventana de incógnito por usuario, o cierre sesión entre usuarios.

Archivos de la prueba:
- `excel/plantilla_e2e_correcta.xlsx`: 10 preguntas válidas de 3 ejes, con dificultad y justificación.
- `excel/plantilla_e2e_con_errores.xlsx`: las mismas 10 más 5 filas malas:
  - enunciado vacío;
  - respuesta "E";
  - V/F con opción C;
  - puntaje 0;
  - una pregunta repetida.

Para borrar todo al final: `python manage.py preparar_demo_e2e --limpiar`. Solo borra lo marcado. El cuestionario creado en vivo se conserva como evidencia.

---

## Punto 20. Plantilla

**Usuario:** DOC-DEMO.
1. Entre a **Importar preguntas → Descargar plantilla**.
2. Abra el archivo y muestre las dos hojas:
   - **Preguntas**: encabezados y una fila de ejemplo.
   - **Instrucciones**: cada columna con sus valores permitidos (tipo, respuesta A–D, puntaje > 0, dificultad BAJA/MEDIA/ALTA). También muestra las reglas de duplicados, que V/F usa solo A y B, y que la retroalimentación es la justificación.

**Captura 20:** la hoja Instrucciones.

## Punto 21. Crear la evaluación

**Usuario:** DOC-DEMO.
1. Vaya a **Cuestionarios → Nuevo cuestionario** y llene:
   - Nombre: `Simulacro E2E`.
   - Apertura: ahora. Cierre: mañana.
   - Duración: 30 min. Intentos: 1.
   - Nota máxima: 5. Aprobación: 3.
   - Deje **sin marcar** "Mezclar preguntas" y "Mezclar opciones": las respuestas del punto 23 dependen del orden.
   - Deje marcada "Permitir revisar".
2. Llene la sección **Configuración y acceso**:
   - Eje: Lectura crítica.
   - Contraseña: `Simulacro-2026`.
   - Marque "Mostrar la nota al terminar".
   - Curso: **Grupo E2E**.
3. Guarde.

**Debe verse:** el cuestionario queda en **BORRADOR**, con dueño DOC-DEMO. Si escribe una contraseña de menos de 4 caracteres, el formulario muestra el error y no guarda.

**Captura 21:** el formulario guardado y la lista con el estado BORRADOR.

## Punto 22. Importar con errores y luego correcta

**Usuario:** DOC-DEMO.

**1. Archivo con errores.** En **Importar preguntas**, suba `plantilla_e2e_con_errores.xlsx` con destino `Simulacro E2E`. La vista previa debe mostrar:

| Leídas | Válidas | Duplicadas | Con error |
|---|---|---|---|
| 15 | 10 | 1 | 4 |

Cada rechazo dice su motivo:
- `pregunta: …` (enunciado vacío);
- `"E" no es válida; use A, B, C o D`;
- R06 (V/F solo A y B);
- `puntaje: …`.

La duplicada dice "Repetida de la fila 3".

**Captura 22a:** la vista previa con los motivos.

**2. Cancelar.** Pulse **Cancelar**. No se crea ninguna pregunta.

**3. Archivo correcto.** Suba `plantilla_e2e_correcta.xlsx` (debe dar 10 válidas) y pulse **Confirmar**. Debe verse:
- el mensaje **"Importación confirmada: 10 pregunta(s) nueva(s) en el banco. 10 preguntas vinculadas a "Simulacro E2E" (ahora tiene 10)."**;
- el nombre del cuestionario es un enlace a sus preguntas.

**Captura 22b:** el mensaje de confirmación.

**4. Activar.** Abra el cuestionario y pulse **Activar**. Queda **DISPONIBLE**.

## Punto 23. Presentar con los cuatro estudiantes

**Usuarios:** EST-E2E-1 a EST-E2E-4. Contraseña: `DEMO_CLAVE_E2E_ESTUDIANTE` del `.env`.

En el **Inicio** de cada estudiante aparece `Simulacro E2E`:
- con el campo **Contraseña**;
- con el temporizador visible al iniciar.

Respuestas correctas:

| Pregunta | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Correcta | A | B | C | A (Verdadero) | B | C | B | B | B | B (Falso) |
| Para fallar | B | A | A | B | A | A | A | A | A | A |

Cada estudiante responde **bien las primeras N** preguntas y **mal el resto**:

| Estudiante | Bien | Nota esperada | Resultado |
|---|---|---|---|
| EST-E2E-1 (Valeria Muñoz Jojoa) | 1–9 | **4,50** | Aprobado |
| EST-E2E-2 (Andrés Chindoy Pai) | 1–7 | **3,50** | Aprobado |
| EST-E2E-3 (Camila Rosero Erazo) | 1–5 | **2,50** | Reprobado |
| EST-E2E-4 (Julián Benavides Ortiz) | 1–3 | **1,50** | Reprobado |

Al pulsar **Finalizar intento** (y confirmar), el botón se deshabilita ("Enviando…"). La pantalla de confirmación muestra:
- **Entrega registrada**;
- intento número 1 de 1;
- fecha y hora de entrega;
- preguntas respondidas: 10 de 10;
- la nota y si aprobó.

**Captura 23:** la confirmación de EST-E2E-1 y la de EST-E2E-4.

## Punto 24. Validaciones del estudiante

**Usuario:** EST-E2E-1 (o cualquier otro).

**1. Contraseña incorrecta.** Escriba una contraseña equivocada en `Simulacro E2E` y pulse Presentar. Debe verse "La contraseña de la evaluación no es correcta." y no se crea ningún intento.

**2. Máximo de intentos.** Después de entregar, la evaluación ya no aparece en el Inicio. Un nuevo envío al iniciar muestra el motivo de que no quedan intentos.

**3. Doble envío.** Pulse Atrás y reenvíe el formulario del examen. Debe verse "Su entrega ya estaba registrada." La nota no cambia y no se crea otra entrega.

**4. No matriculado.** Ingrese con **EST-2031** (de `crear_roles --demo`, no matriculado en Grupo E2E). `Simulacro E2E` **no aparece** en su Inicio.

**5. Evaluación cerrada (opcional, al final).** DOC-DEMO pulsa **Desactivar → Cerrado**. Ningún estudiante puede iniciar.

**Captura 24:** el mensaje de contraseña incorrecta y el Inicio de EST-2031 sin la evaluación.

## Punto 25. Resultados del docente

**Usuario:** DOC-DEMO. Entre a **Cuestionarios** y pulse el ícono **Resultados** de `Simulacro E2E`.

**Resumen. Por estudiante: mejor intento**

| Participantes | Aprobados | Reprobados | Promedio | Mínima | Máxima |
|---|---|---|---|---|---|
| 4 | 2 (50,0 %) | 2 | **3,00** | 1,50 | 4,50 |

**Por intento:** 4 intentos, 4 terminados, 0 en curso, 2 aprobados. Con un intento por estudiante, coincide con el resumen por estudiante.

**Tabla de estudiantes:** nombre, código, estado Terminado, 1 intento, fecha y nota 0–5, con las notas de la tabla del punto 23.

**Distribución de notas** (barras SVG):

| 0–1 | 1–2 | 2–3 | 3–4 | 4–5 |
|---|---|---|---|---|
| 0 | 1 | 1 | 1 | 1 |

**Desempeño por eje:**

| Eje | Aciertos | % aciertos | Marca |
|---|---|---|---|
| Lectura crítica (P1–P4) | 15 / 16 | 93,8 | **Mejor desempeño** |
| Razonamiento cuantitativo (P5–P7) | 7 / 12 | 58,3 | |
| Inglés (P8–P10) | 2 / 12 | 16,7 | **Más difícil** |

**Más falladas:**
1. La pregunta 10 ("I have lived here since five years…"): nadie la acierta, 100 % incorrectas.
2. Después siguen las preguntas 8 y 9, con 75 % incorrectas.

**Captura 25:** la pantalla completa de resultados.

## Punto 26. Exportar y control de acceso

**1. Exportar.** Con DOC-DEMO, pulse **Exportar a Excel**. Descarga `Reporte_Resultados_SimulacroE2E_<fecha>.xlsx` con 5 hojas: Estudiantes, Resumen, Distribución, Preguntas y Ejes. Cada hoja lleva título, fecha de generación y "Cuestionario: Simulacro E2E". Es el mismo formato de los reportes A, B y C.

**Captura 26a:** el Excel abierto.

**2. Copiar la URL.** Copie la URL de la pantalla de resultados (`/cuestionarios/<id>/resultados/`) y cierre sesión.

**3. 403 a otro docente.** Ingrese como **DOC-090**. Su contraseña es `DEMO_CLAVE_DOCENTE` del `.env` (la que usó `cargar_datos_reportes`).
- Su lista de cuestionarios **no** muestra `Simulacro E2E`.
- Pegue la URL copiada: debe verse **403**, "Este cuestionario pertenece a otro docente".

**Captura 26b:** la pantalla 403.

**4. 403 al estudiante.** Ingrese como **EST-E2E-1** y abra la misma URL: también **403**. El menú no muestra Cuestionarios ni Consultas.

**5. Administrador.** Con **ADM-001**, la misma URL **sí** abre: el administrador ve todos los cuestionarios, con la columna Dueño.

---

## Si algo no coincide

| Síntoma | Causa probable |
|---|---|
| Las notas no son 4,50 / 3,50 / 2,50 / 1,50 | Quedó marcado "Mezclar preguntas" u "opciones", o un estudiante respondió en otro orden. |
| El docente no ve "Importar preguntas" | Falta el paso 6 de la preparación. |
| La evaluación no aparece al estudiante | No está DISPONIBLE, la fecha de apertura es futura, no está matriculado en Grupo E2E, o ya usó su intento. |
| `preparar_demo_e2e` dice que no hay período | No existe un período que contenga hoy: ejecute `cargar_datos_reportes` o créelo en Períodos y cursos. |
