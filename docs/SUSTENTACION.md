# Documento de Sustentación - Simulador Saber TyT (Segundo Parcial)

Este documento contiene la arquitectura, el funcionamiento técnico explicado de forma sencilla, los flujos de seguridad (JWT y permisos), la lógica de calificación y los casos de demostración en vivo para la sustentación del proyecto.

---

## 1. Arquitectura del Proyecto y Módulos

El proyecto está desarrollado en **Django** con **Django REST Framework (DRF)**, utilizando **MariaDB** como motor de base de datos (con tablas gestionadas externamente `managed = False`, aprovechando CHECKs, triggers e índices únicos a nivel de base de datos como primera barrera, secundados por validaciones estrictas en el servidor).

```text
[ Simulador Saber TyT ]
│
├── config/                          # Configuración central de Django
│   ├── settings.py                  # Ajustes, base de datos, JWT y zona horaria
│   └── urls.py                      # Enrutador principal (incluye /api/ y web)
│
└── cuestionarios/                   # Aplicación principal del simulador
    ├── models.py                    # Modelos relacionales (managed = False)
    ├── views_cuentas.py             # Vistas web: Acceso (M01), Inicio (M02), Perfil (M03), Usuarios (M04), Roles (M05), Config (M06)
    ├── views.py                     # Vistas web: Categorías (M07), Banco de Preguntas (M08), Importador Excel (M09)
    ├── views_cuestionarios.py       # Vistas web: Cuestionarios (M10), Presentación (M11) y Resultados (M12)
    ├── api.py                       # Endpoints REST protegidos con JWT (/api/)
    ├── urls.py & urls_api.py        # Rutas URL web y API
    ├── permisos.py                  # Control de acceso y verificación de roles/funcionalidades
    ├── gestion_cuestionarios.py     # Lógica de negocio y servicios (disponibilidad, agregar/quitar preguntas, intentos)
    ├── calificacion.py              # Módulo puro de calificación automática de intentos y aprobación
    ├── importador.py                # Procesamiento de archivos Excel (.xlsx) con validaciones y vista previa
    └── templates/cuestionarios/     # Plantillas HTML con Tailwind CSS (el examen es un formulario de Django con CSRF)
```

---

## 2. Requisitos y Dónde se Implementaron

A continuación se detalla para cada requisito el archivo, la función principal y el principio de funcionamiento en palabras sencillas:

1. **Login con usuario y contraseña:**
   - **Archivo:** `cuestionarios/views_cuentas.py` (`AccesoView`) y `cuestionarios/api.py` (`LoginView`).
   - **Cómo funciona:** Recibe el nombre de usuario (o correo electrónico) y contraseña. Valida las credenciales contra el modelo `User` de Django (verificando además si la cuenta está activa). Si son correctas, genera un par de tokens JWT y los deposita en cookies seguras `HttpOnly` (en la web) o los retorna en JSON (en la API).

2. **JWT de acceso y renovación:**
   - **Archivo:** `cuestionarios/autenticacion_jwt.py` y `cuestionarios/jwt_middleware.py`.
   - **Cómo funciona:** El *Access Token* (corta duración, 15 min) autentica cada petición. El *Refresh Token* (1 día) permite solicitar un nuevo par de tokens mediante rotación automática en `/api/auth/refresh/`. El middleware intercepta las peticiones web, valida el Access Token desde las cookies, y si ha vencido, usa el Refresh Token para renovarlo de forma transparente sin expulsar al usuario.

3. **Logout con lista negra:**
   - **Archivo:** `cuestionarios/views_cuentas.py` (`salir`) y `cuestionarios/api.py` (`LogoutView`).
   - **Cómo funciona:** Toma el Refresh Token actual, lo inscribe en la lista negra de `simplejwt` (`BlacklistedToken`) para invalidarlo permanentemente, y borra las cookies del navegador.

4. **Cuenta desactivada bloqueada:**
   - **Archivo:** `cuestionarios/backends.py` y `cuestionarios/jwt_middleware.py`.
   - **Cómo funciona:** El backend de autenticación rechaza el acceso si `user.is_active` es `False`. Asimismo, en cada petición el middleware y la API revalidan que la cuenta siga activa; si un administrador desactiva a un usuario, este pierde acceso al instante (incluso con tokens vigentes).

5. **Permisos verificados en el servidor (HTML y API):**
   - **Archivo:** `cuestionarios/permisos.py` (`PermisoRequeridoMixin`, `@permiso_requerido`, `TieneFuncionalidad`).
   - **Cómo funciona:** Ninguna interfaz ni endpoint confía en el cliente. Antes de procesar cualquier vista o acción REST, el servidor consulta si el usuario autenticado tiene asignada la funcionalidad requerida a través de su rol activo (`user.has_perm()`). Si no la tiene, retorna un error `403 Forbidden` (o redirige a la página 403 en HTML).

6. **Usuarios (CRUD y Activar/Desactivar):**
   - **Archivo:** `cuestionarios/views_cuentas.py` (`UsuarioListView`, `UsuarioCreateView`, `UsuarioUpdateView`, `usuario_cambiar_estado`) y `api.py` (`UsuarioViewSet`).
   - **Cómo funciona:** Permiten a los administradores listar, crear, editar y cambiar el estado (activar/desactivar) de las cuentas del sistema, aplicando reglas como la protección del último administrador activo o la imposibilidad de auto-desactivación.

7. **Roles personalizados con permisos individuales y Activar/Desactivar:**
   - **Archivo:** `cuestionarios/views_cuentas.py` (`RolListView`, `RolCreateView`, `RolUpdateView`, etc.), `cuestionarios/reglas.py` y `api.py` (`RolViewSet`).
   - **Cómo funciona:** Vinculan los `Group` de Django con `RolSistema`, permitiendo seleccionar qué funcionalidades específicas posee cada rol. Si un rol se desactiva, sus usuarios pierden temporalmente los permisos asociados sin perder su asignación.

8. **Banco de preguntas:**
   - **Archivo:** `cuestionarios/views.py` (`PreguntaListView`, `PreguntaCreateView`, `PreguntaUpdateView`, etc.).
   - **Cómo funciona:** Permite gestionar preguntas de selección múltiple (A-D) y verdadero/falso agrupadas por categorías, validando reglas como unicidad de contenido (mediante hash SHA-256 normalizado) y existencia de una única respuesta correcta.

9. **Importación Excel con verificación previa:**
   - **Archivo:** `cuestionarios/importador.py` y `cuestionarios/views.py` (`importar`, `ImportacionDetailView`, `importacion_confirmar`).
   - **Cómo funciona:** Lee un archivo `.xlsx`, clasifica fila por fila (válida, duplicada o con error), genera una vista previa detallada en la base de datos sin alterar el sistema, y solo al confirmar por parte del usuario, inserta masivamente las preguntas válidas en una transacción atómica.

10. **Cuestionarios (Configuración y Ciclo de vida):**
    - **Archivo:** `cuestionarios/views_cuestionarios.py`, `cuestionarios/gestion_cuestionarios.py` y `api.py` (`CuestionarioViewSet`).
    - **Cómo funciona:** Permite crear cuestionarios definiendo nombre, fechas de apertura y cierre, duración en límites de minutos, intentos permitidos y notas máximas/de aprobación. Cuenta con un ciclo de vida (`BORRADOR`, `PROGRAMADO`, `DISPONIBLE`, `CERRADO`) que valida reglas estrictas (R01 a R04).

11. **Bloqueo fuera de disponibilidad en el servidor:**
    - **Archivo:** `cuestionarios/gestion_cuestionarios.py` (`disponibilidad`, `iniciar_intento`).
    - **Cómo funciona:** Antes de iniciar una evaluación, Django evalúa que el cuestionario esté activo, dentro del rango de fechas de apertura/cierre, que posea preguntas y que el estudiante aún tenga intentos disponibles. Adicionalmente, MariaDB cuenta con triggers y restricciones CHECK como barrera a nivel de base de datos.

12. **Estudiante ve solo los cuestionarios disponibles:**
    - **Archivo:** `cuestionarios/views_cuentas.py` (`PanelEstudianteView`) y `api.py` (`EstudianteCuestionarioViewSet`).
    - **Cómo funciona:** Filtra los cuestionarios que se encuentran en estado `DISPONIBLE`, cuya fecha actual se encuentra entre la apertura y el cierre, y que contienen al menos una pregunta activa.

13. **Iniciar, responder y finalizar intentos:**
    - **Archivo:** `cuestionarios/gestion_cuestionarios.py` (`iniciar_intento`, `responder_pregunta`, `finalizar_intento`) y `api.py` (`IntentoViewSet`).
    - **Cómo funciona:** Permite al estudiante iniciar su intento (o retomar uno activo en curso), responder todas las preguntas en un formulario de Django (con CSRF y las cookies JWT; botones "Guardar" y "Finalizar", temporizador informativo que finaliza solo al llegar a cero), marcar preguntas para revisión y finalizar la evaluación. El servidor vuelve a revisar el tiempo en cada envío. La API `/api/intentos/` ofrece lo mismo para clientes con token Bearer.

14. **Nota calculada en Django:**
    - **Archivo:** `cuestionarios/calificacion.py` (`calificar_intento`).
    - **Cómo funciona:** Función pura que evalúa cada respuesta contra la opción correcta, suma el puntaje obtenido y aplica la fórmula de escala: $\text{Calificación} = (\frac{\text{Puntaje Obtenido}}{\text{Puntaje Total}}) \times \text{Calificación Máxima}$, determinando la aprobación y registrando la duración y fecha de finalización.

15. **Sin respuestas correctas expuestas antes:**
    - **Archivo:** `cuestionarios/api.py` (`datos_intento`).
    - **Cómo funciona:** Mientras el intento se encuentra `EN_CURSO`, el serializador del servidor omite deliberadamente los campos `es_correcta`, la retroalimentación y los indicadores de respuesta correcta en las opciones. La revisión detallada solo se habilita al finalizar y si `permitir_revision = 1`.

16. **Aisolamiento entre estudiantes:**
    - **Archivo:** `cuestionarios/api.py` (`IntentoViewSet.get_object_seguro`) y `views_cuestionarios.py`.
    - **Cómo funciona:** Toda consulta o acceso a un intento verifica que `intento.codigo_participante == request.user.username`. Si un estudiante intenta consultar el intento de otro, el servidor responde inmediatamente con un **`404 Not Found`**.

---

## 3. Flujo JWT Paso a Paso

1. **Autenticación (Login):** El usuario envía sus credenciales a `/api/auth/login/` (o vía formulario web). El servidor valida los datos y emite dos tokens firmados:
   - **Access Token:** Corta duración (15 min), usado en la cabecera `Authorization: Bearer <token>` (o cookie `jwt_access`).
   - **Refresh Token:** Larga duración (1 día), guardado en cookie `HttpOnly` segura.
2. **Uso normal:** En cada petición protegida, el cliente presenta el Access Token. El middleware valida su firma y autentica al usuario en `request.user`.
3. **Renovación (Refresh):** Si el Access Token expira, el middleware (o cliente API) envía el Refresh Token a `/api/auth/refresh/`. El servidor valida el Refresh Token, invalida el anterior (rotación y lista negra) y emite un nuevo par de tokens.
4. **Cierre de sesión (Logout):** Al salir, el Refresh Token se añade a la lista negra (`BlacklistedToken`) y se borran las cookies del navegador.

---

## 4. ¿Cómo se Verifica un Permiso en el Servidor?

- Cada funcionalidad del sistema tiene un código único (ej. `configurar_cuestionarios`, `presentar_evaluaciones`).
- Las vistas web usan mixins como `ModuloRequeridoMixin` o decoradores como `@permiso_requerido('funcionalidad')`.
- La API REST utiliza la clase de permiso `TieneFuncionalidad`.
- En el momento de la petición, Django invoca `user.has_perm('seguridad.<funcionalidad>')`. Gracias a los backends personalizados (`backends.py`), el servidor comprueba que el usuario tenga asignado un rol (`Group`) que contenga dicho permiso **y** que el rol esté marcado como activo (`RolSistema.activo = True`). Si el rol está inactivo o no posee el permiso, el servidor deniega el acceso con un código **403**.

---

## 5. ¿Cómo se Calcula la Nota?

El cálculo se realiza en el módulo `cuestionarios/calificacion.py`:
1. Por cada pregunta respondida en el intento, se comprueba si la opción seleccionada coincide con la opción marcada como correcta (`es_correcta = True`).
2. Se asigna el `puntaje_posible` de la pregunta si es correcta, o `0.00` si es incorrecta o no se respondió.
3. Se suman todos los puntos obtenidos para obtener el `puntaje_obtenido_total`.
4. Se aplica la proporción matemática con base en la nota máxima configurada en el cuestionario:
   $$\text{Calificación} = \left( \frac{\text{Puntaje Obtenido}}{\text{Puntaje Total}} \right) \times \text{Calificación Máxima}$$
   (redondeado a 2 decimales con objetos `Decimal`).
5. Se compara la calificación con la `calificacion_aprobacion` para definir el campo booleano `aprobado` (`True` o `False`).

---

## 6. Casos para Demostrar en Vivo

1. **Acceso permitido y restringido (Interfaz y API):**
   - *Demostración:* Iniciar sesión como docente (con permiso `gestionar_preguntas`) e ingresar a `/preguntas/` (exitoso, código 200). Luego intentar entrar a `/usuarios/` (M04, requiere `gestionar_usuarios`) o consultar `/api/usuarios/` con el token del docente: el sistema bloquea el acceso mostrando la página 403 (en web) o retornando `403 Forbidden` (en API).
2. **Cuenta desactivada:**
   - *Demostración:* Desactivar una cuenta desde el panel de administración. Intentar realizar una petición o hacer login con dicha cuenta: el servidor bloquea inmediatamente el acceso indicando que la cuenta está inactiva.
3. **Rol desactivado:**
   - *Demostración:* Desactivar el rol de un docente. Al recargar su sesión, el sistema detecta que el rol asociado está inactivo y le deniega el acceso a las funciones académicas al instante.
4. **Cuestionario fuera de fechas / no disponible:**
   - *Demostración:* Intentar iniciar o presentar un cuestionario cuya fecha de cierre ya pasó o que se encuentra en estado `BORRADOR`: el servidor rechaza el inicio arrojando el motivo exacto de la indisponibilidad.
5. **Intento de otro estudiante (Aislamiento):**
   - *Demostración:* Como estudiante A, iniciar un intento y obtener su ID (ej. ID `5`). Como estudiante B (o manipulando la URL), intentar acceder a `/intentos/5/` o `/api/intentos/5/`: el servidor valida el propietario y responde con un código **404 Not Found**, protegiendo la privacidad de los datos.

---

## 7. Preguntas Probables del Profesor y Respuestas Cortas

- **P: ¿Por qué los modelos usan `managed = False` en Django?**
  - **R:** Porque la base de datos MariaDB y su estructura completa (con sus CHECKs, triggers y claves foráneas compuestas) fueron creadas previamente mediante scripts SQL. `managed = False` indica a Django que lea y escriba en las tablas existentes sin intentar crearlas ni modificarlas a través de sus migraciones.
- **P: ¿Cómo garantizan que las respuestas correctas no se filtren antes de terminar el examen?**
  - **R:** Porque el serializador de la API y las vistas del examen omiten por completo los campos `es_correcta`, retroalimentación y marcas de solución mientras el intento está en estado `EN_CURSO`. Los datos de corrección solo se calculan y revelan en el servidor una vez finalizado o expirado el intento, y condicionado a que `permitir_revision = 1`.
- **P: ¿Qué pasa si el tiempo del examen se agota mientras el estudiante está respondiendo?**
  - **R:** El sistema valida la fecha de vencimiento (`fecha_vencimiento`) en cada petición y llamada a la API. Si el tiempo transcurre, el servidor ejecuta automáticamente la función de expiración, marca el intento como `EXPIRADO`, lo califica con lo respondido hasta ese momento y cierra el intento.
- **P: ¿Cómo se evita que dos estudiantes dupliquen una pregunta importada desde Excel?**
  - **R:** Cada pregunta genera un hash SHA-256 normalizado (`hash_unico`) basado en su tipo, texto base, enunciado y opciones. Antes de insertar, el sistema verifica dicho hash tanto en el formulario web como en el importador de Excel para detectar duplicados exactos con el banco existente.
