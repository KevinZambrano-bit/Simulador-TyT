# Simulador Saber TyT — Avance 3: Proyecto Django

Proyecto Django conectado a la base `simulador_tyt` de MariaDB.

## Requisitos

- Python 3.10 o superior
- MariaDB 10.5 o superior (Django 5.2 no funciona con MariaDB 10.4)
- La base creada con los scripts del Avance 2 (estructura y datos de prueba)

## Instalación

```bash
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux o macOS
pip install -r requirements.txt
copy .env.example .env         # luego edite .env: MariaDB, JWT_SIGNING_KEY y DEMO_CLAVE_*
python manage.py migrate       # tablas de Django: auth, roles_sistema y token_blacklist
python manage.py crear_roles --demo   # funcionalidades, roles y cuentas de demostración
python manage.py runserver
```

Abra http://127.0.0.1:8000/ e ingrese con una cuenta de demostración (ver
"Roles y permisos configurables" más abajo). La API está en
http://127.0.0.1:8000/api/ (ver "Autenticación JWT"). El administrador de
Django sigue en http://127.0.0.1:8000/admin/, solo para superusuarios
(`python manage.py createsuperuser`).

## Decisiones técnicas

- **Las tablas las crea el script SQL, no Django.** El script tiene CHECK,
  triggers, una columna generada y una FK compuesta que Django no sabe crear.
  Por eso los modelos tienen `managed = False`: Django los usa para leer y
  escribir, pero sus migraciones no crean ni cambian esas tablas.
- **`migrate` sí crea las tablas internas de Django** (`auth_*`, `django_*`)
  dentro de `simulador_tyt`. Si se vuelve a ejecutar el script 1 del Avance 2,
  que borra la base, hay que correr `python manage.py migrate` otra vez.
- **Los modelos salieron de `inspectdb`** y se ajustaron a mano: nombres en
  singular, `BooleanField`, `choices`, `related_name` y el mismo `on_delete`
  que el script.
- **Zona horaria:** `USE_TZ = False` y `TIME_ZONE = 'America/Bogota'`, para que
  Django y los triggers de MariaDB comparen fechas en la misma hora (R08).
- **El trigger calcula `numero_intento` y `fecha_vencimiento`.** El modelo
  `Intento` los vuelve a leer de la base después de insertar.
- **Credenciales en `.env`**, que no se sube (está en `.gitignore`). Se entrega
  `.env.example` como plantilla.

---

# Avance 4: Banco de preguntas

Pantallas propias del simulador (http://127.0.0.1:8000/):

| URL | Pantalla |
|-----|----------|
| `/` | Inicio: conteo de preguntas por categoría y tipo |
| `/categorias/` | Lista, crear, editar y activar/desactivar categorías |
| `/preguntas/` | Lista con búsqueda, filtros (categoría, tipo, estado) y paginación de 10 |
| `/preguntas/nueva/`, `/preguntas/<id>/editar/` | Pregunta y sus opciones A-D en un solo formulario |
| `/preguntas/<id>/` | Detalle de la pregunta |

Después de cargar los datos de prueba del Avance 2, ejecute una vez:

```bash
python manage.py recalcular_hashes
```

El script SQL calculó `hash_unico` con otra fórmula; el comando lo recalcula
con la de la aplicación para que también se detecten como duplicadas las
preguntas de prueba.

## Decisiones técnicas del Avance 4

- **No se borra nada.** Categorías y preguntas solo se activan o desactivan,
  porque las preguntas usadas en intentos deben conservarse.
- **Opciones en un inline formset** (`OpcionFormSet` en `forms.py`): 4 filas,
  una por letra. La letra la fija la posición de la fila.
- **Validaciones en Django** (`forms.py`), antes de llegar a la base:
  R05 (una sola correcta), R06 (verdadero o falso solo con A y B), selección
  múltiple con 2 a 4 opciones seguidas desde la A, enunciado obligatorio y
  puntaje mayor que cero.
- **Duplicados:** `calcular_hash_pregunta()` en `utils.py` (SHA-256 de tipo,
  texto base, enunciado y opciones normalizados). Se reutilizará al importar
  desde Excel en el Avance 5.
- **Guardado en `transaction.atomic()`** con un orden fijo: quitar opciones,
  desmarcar todas, guardar la pregunta, guardar opciones y marcar la correcta.
  Si MariaDB rechaza algo (CHECK, trigger, índice único) se muestra como
  mensaje del formulario.
- **Pruebas:** `python manage.py test cuestionarios`. Como los modelos son
  `managed = False`, `config/test_runner.py` los pone en `managed = True` y
  desactiva las migraciones de la app solo durante las pruebas, para que
  Django cree las tablas en la base temporal `test_simulador_tyt`.

---

# Avance 5: Importación de preguntas desde Excel

Requiere `openpyxl` (ya está en `requirements.txt`): `pip install -r requirements.txt`.

| URL | Pantalla |
|-----|----------|
| `/importaciones/nueva/` | Subir el .xlsx (máx. 2 MB) y elegir el cuestionario |
| `/importaciones/<id>/` | Vista previa (pendiente) o detalle de una importación |
| `/importaciones/` | Historial de importaciones |
| `/importaciones/plantilla/` | Descargar la plantilla |

Archivos de ejemplo en `excel/`: `plantilla_preguntas.xlsx` (la misma que se
descarga) y `preguntas_prueba.xlsx` (filas válidas, duplicadas y con error).

## Flujo

1. **Leer** (`importador.leer_excel`): openpyxl lee la primera hoja. Las
   columnas se ubican por el nombre del encabezado; si falta alguno
   obligatorio, el archivo se rechaza diciendo cuáles faltan. Las filas
   vacías se ignoran.
2. **Clasificar** (`importador.clasificar_filas`): cada fila queda VALIDA,
   DUPLICADA (mismo hash que el banco o que una fila anterior del archivo) o
   ERROR (el mensaje dice qué columna falló).
3. **Vista previa:** se registra la `Importacion` en PENDIENTE con una
   `ImportacionFila` por fila (R10) y el contenido espera en la sesión.
4. **Confirmar** (`importador.confirmar_importacion`, dentro de
   `transaction.atomic()`): primero crea las preguntas en el banco, después las
   relaciona con el cuestionario (orden después del último; las duplicadas del
   banco solo si aún no están, R07) y deja la importación en CONFIRMADA. Si
   MariaDB rechaza algo, se deshace todo y la importación queda en FALLIDA.
   **Cancelar** la deja en CANCELADA sin crear preguntas. Una importación que
   ya no está PENDIENTE no se puede volver a confirmar (`select_for_update`).

## Decisiones técnicas del Avance 5

- **Mismas reglas que el formulario.** `validaciones.py` tiene
  `validar_enunciado`, `validar_puntaje` y `validar_opciones` (R05, R06,
  cantidad y letras seguidas). Las usan el formulario/formset del Avance 4 y
  el importador.
- **Mismo hash.** El importador usa `utils.calcular_hash_pregunta`, así que una
  pregunta importada se detecta como duplicada en el formulario y al revés.
- **Encabezados obligatorios:** `categoria, tipo, pregunta, opcion_a,
  opcion_b, respuesta_correcta`. Las demás columnas pueden faltar.
- **Datos semilla con tildes dañadas.** Si los nombres con tilde se ven como
  `InglÃ©s`, el script del Avance 2 se cargó con un charset de cliente
  incorrecto. Vuelva a cargarlo con `mysql --default-character-set=utf8mb4`
  y luego ejecute `python manage.py migrate` y
  `python manage.py recalcular_hashes`.

---

# Autenticación JWT

El sitio ya **no usa la sesión de Django** para autenticar. Se usa
[SimpleJWT](https://django-rest-framework-simplejwt.readthedocs.io/) con dos
tokens:

| Token | Duración | Para qué |
|-------|----------|----------|
| access | 15 minutos | Identifica al usuario en cada petición |
| refresh | 1 día | Pide un access nuevo. Cada renovación entrega también un refresh nuevo (`ROTATE_REFRESH_TOKENS`) y el anterior va a la lista negra (`BLACKLIST_AFTER_ROTATION`) |

La clave de firma es `JWT_SIGNING_KEY` en `.env`. Sin ella, en desarrollo se
usa la `SECRET_KEY`; con `DJANGO_DEBUG=False` el sitio no arranca.

## Flujo

```
 Navegador                         Django                                   Base de datos
 ─────────                         ──────                                   ─────────────
 1. POST /acceso/  ───────────────► AccesoForm + backend (usuario o correo)
    usuario + contraseña             ¿cuenta inactiva? -> "Su cuenta está inactiva"
                                     emitir_tokens(user) ─────────────────► token_blacklist_outstandingtoken
 2. ◄─ 302 + Set-Cookie ──────────── tyt_access  (HttpOnly, SameSite=Lax, Secure si no es DEBUG)
                                     tyt_refresh (HttpOnly, SameSite=Lax, Secure si no es DEBUG)

 3. GET /preguntas/ + cookies ────► JWTCookieMiddleware
                                     ├─ access válido y cuenta activa ──────► request.user
                                     ├─ access vencido, refresh válido ─────► renueva (rotación):
                                     │     refresh viejo ────────────────────► token_blacklist_blacklistedtoken
                                     │     Set-Cookie con el par nuevo
                                     └─ nada sirve ─────────────────────────► anónimo + borra cookies
                                   Vista: @permiso_requerido / ModuloRequeridoMixin
                                     ├─ anónimo ───────────────────────────► 302 al login (?next=)
                                     ├─ sin la funcionalidad (has_perm) ───► 403 (página propia)
                                     └─ permitido ─────────────────────────► 200

 4. POST /salir/ (con CSRF) ──────► refresh ─────────────────────────────► lista negra
    ◄─ 302 + cookies borradas

 API: Authorization: Bearer <access>   (sin cookies, así no depende de CSRF)
   POST /api/auth/login/    -> {access, refresh}      401 si falla o "Cuenta desactivada"
   POST /api/auth/refresh/  -> {access, refresh}      401 si el refresh está en la lista negra
   POST /api/auth/logout/   -> refresh a la lista negra
   GET  /api/auth/yo/       -> usuario, rol, funcionalidades y módulos
   sin token -> 401 JSON · sin funcionalidad -> 403 JSON
```

## Decisiones técnicas de la autenticación

- **Cookies HttpOnly:** el JavaScript de la página no puede leer los tokens (un
  XSS no los roba). `SameSite=Lax` y el CSRF de Django, que sigue activo en
  todos los formularios, protegen las acciones POST.
- **La API solo acepta la cabecera `Authorization`**, nunca las cookies; por eso
  no necesita CSRF. El middleware no toca `/api/` (lo autentica DRF).
- **La sesión de Django solo sirve en `/admin/`**, y solo para superusuarios
  (`admin.site.has_permission`). Una sesión abierta no da acceso al resto del
  sitio. La sesión se sigue usando para guardar la vista previa de una
  importación, pero no para autenticar.
- **Cuenta desactivada:** no obtiene tokens (login 401 "Cuenta desactivada"), no
  los renueva, y sus tokens vigentes dejan de servir al instante porque el
  middleware y la API consultan `is_active` en cada petición. Además, al
  desactivarla todos sus refresh pendientes van a la lista negra
  (`autenticacion_jwt.revocar_tokens`).
- **Cambio de contraseña:** revoca todos los refresh del usuario (sus otros
  equipos quedan fuera) y entrega un par nuevo a este navegador.
- **Logout:** el refresh va a la lista negra y se borran las cookies. Un access
  que alguien hubiera copiado sigue sirviendo hasta que vence (máximo 15
  minutos): es como funciona JWT.
- **Dos pestañas a la vez:** con rotación activa, si dos peticiones renuevan con
  el mismo refresh al mismo tiempo, la segunda lo encuentra en la lista negra y
  pide iniciar sesión otra vez.
- **Archivos:** `cuestionarios/autenticacion_jwt.py` (serializadores, cookies y
  revocación), `cuestionarios/jwt_middleware.py` y `cuestionarios/api.py`.

---

# Roles y permisos configurables

Las **funcionalidades** son permisos de Django personalizados
(`seguridad.<codename>`) y están definidas en un solo lugar:
`cuestionarios/funcionalidades.py`.

| Funcionalidad | Qué permite |
|---------------|-------------|
| `gestionar_usuarios` | Crear y editar usuarios, asignar rol, activar y desactivar cuentas |
| `gestionar_roles` | Crear, editar, activar y desactivar roles y elegir sus funcionalidades |
| `ver_configuracion` | Ver M06 Configuración general |
| `gestionar_preguntas` | Categorías y banco de preguntas (M07 y M08) |
| `importar_preguntas` | Importar preguntas desde Excel (M09) |
| `configurar_cuestionarios` | Configurar y habilitar cuestionarios (M10, fase 6) |
| `consultar_resultados` | Resultados de todos (M12, fase 8) |
| `presentar_evaluaciones` | Ver cuestionarios habilitados, responder y finalizar intentos (M11, fase 7) |
| `ver_calificacion_propia` | Ver solo sus intentos y notas |

Un **rol** es un `Group` de Django más un `RolSistema` (tabla `roles_sistema`
de la app `seguridad`, creada por migración) con `descripcion`, `activo` y
`es_predeterminado`. Cada usuario tiene exactamente un rol.

| Rol | Tipo | Funcionalidades |
|-----|------|-----------------|
| Administrador | predeterminado | todas menos las dos del estudiante |
| Estudiante | predeterminado | `presentar_evaluaciones`, `ver_calificacion_propia` |
| Docente Evaluador | personalizado (demo) | `gestionar_preguntas`, `configurar_cuestionarios`, `consultar_resultados` |

En **M05 Roles y permisos** (`/roles/`) el administrador crea roles y marca o
desmarca cada funcionalidad. El cambio aplica en la siguiente petición de sus
usuarios, sin que tengan que volver a entrar.

## Reglas de seguridad (`cuestionarios/reglas.py`)

Las aplican por igual las pantallas y la API:

- Los roles predeterminados no se pueden borrar, renombrar ni desactivar.
- Al rol Administrador no se le puede quitar `gestionar_usuarios` ni
  `gestionar_roles`.
- Nadie puede desactivarse a sí mismo, cambiarse su propio rol ni desactivar el
  rol que tiene.
- No se puede dejar el sistema sin ningún administrador activo (rol
  Administrador o superusuario).
- **No se otorga lo que no se tiene:** nadie puede asignar un rol, dar o quitar
  a un rol una funcionalidad, ni modificar una cuenta, si eso involucra
  funcionalidades que él mismo no tiene. Así un rol con `gestionar_usuarios`
  no puede crear administradores. Las dos funcionalidades del estudiante no
  cuentan, porque solo dan acceso a los datos propios. Los superusuarios pueden
  todo.
- Un rol inactivo no da ninguna funcionalidad: el backend
  (`cuestionarios/backends.py`) solo cuenta los permisos de roles activos.
- Los roles personalizados se pueden borrar solo si no tienen usuarios.

## Cómo se verifica en el servidor

- **Vistas HTML:** `ModuloRequeridoMixin` (`modulo = 'M08'`) y
  `@permiso_requerido('gestionar_usuarios')` en `cuestionarios/permisos.py`.
  Revisan `user.has_perm('seguridad.<funcionalidad>')`. Sin token redirigen al
  login; sin permiso responden 403 con la página propia.
- **API:** la clase DRF `api.TieneFuncionalidad`, con la vista declarando
  `funcionalidades = [...]`. Sin token responde 401 y sin permiso 403, en JSON.
- **Menú lateral:** se arma con los mismos permisos (`permisos.MODULOS`); un
  módulo que no aparece en el menú tampoco se puede abrir escribiendo la URL.

## API de usuarios y roles

| Método y URL | Funcionalidad | Acción |
|--------------|---------------|--------|
| `GET/POST /api/usuarios/` | `gestionar_usuarios` | Listar (`?q=`, `?rol=<id>`, `?estado=activo\|inactivo`) y crear |
| `GET/PUT/PATCH /api/usuarios/<id>/` | `gestionar_usuarios` | Ver y editar |
| `POST /api/usuarios/<id>/activar/` · `desactivar/` | `gestionar_usuarios` | Cambiar estado |
| `GET/POST /api/roles/` | `gestionar_roles` | Listar y crear |
| `GET/PUT/PATCH/DELETE /api/roles/<id>/` | `gestionar_roles` | Ver, editar y borrar |
| `POST /api/roles/<id>/activar/` · `desactivar/` | `gestionar_roles` | Cambiar estado |

Campos de usuario: `username`, `nombres`, `apellidos`, `email`, `rol` (id),
`activo`, `password`. Campos de rol: `nombre`, `descripcion`, `activo`,
`funcionalidades` (lista de codenames). La API valida con los mismos
formularios que las pantallas (`forms_cuentas.UsuarioForm` y `RolForm`).

## Comando

```bash
python manage.py crear_roles          # permisos + Administrador y Estudiante (se puede repetir)
python manage.py crear_roles --demo   # + rol "Docente Evaluador" y las cuentas de demostración
```

- Si existe el rol fijo "Docente" del avance anterior, lo reemplaza: sus
  usuarios pasan a "Docente Evaluador".
- Los superusuarios sin rol quedan con el rol Administrador.
- Si ya existen, no les quita a los roles lo que el administrador haya
  configurado.

| Cuenta | Usuario | Correo | Rol | Contraseña (.env) |
|--------|---------|--------|-----|-------------------|
| Administrador | ADM-001 | administrador@sabertyt.edu.co | Administrador | `DEMO_CLAVE_ADMIN` |
| Docente | DOC-014 | docente@sabertyt.edu.co | Docente Evaluador | `DEMO_CLAVE_DOCENTE` |
| Estudiante (Laura Valentina Ortiz) | EST-2031 | estudiante@sabertyt.edu.co | Estudiante | `DEMO_CLAVE_ESTUDIANTE` |
| Inactiva | EST-2044 | inactiva@sabertyt.edu.co | Estudiante | `DEMO_CLAVE_INACTIVA` |

Las contraseñas se leen de `.env`; si falta alguna, el comando no crea nada.
Al terminar imprime las credenciales.

## Otras decisiones

- **Tablas nuevas, todas por migración:** `roles_sistema` (app `seguridad`) y
  `token_blacklist_*` (SimpleJWT). Las 9 tablas del simulador siguen con
  `managed = False`. `RolSistema` vive en su propia app porque el test runner
  crea las tablas de `cuestionarios` sin migraciones, antes que `auth_group`,
  y la llave foránea al grupo no se podría crear.
- **Fase 7:** `permisos.datos_participante(user)` devuelve
  `nombre_participante` (nombre completo) y `codigo_participante` (username):
  `Intento.objects.create(cuestionario=c, **datos_participante(request.user))`.
  El panel del estudiante ya filtra sus intentos por
  `codigo_participante = username`.

---

# Frontend

| URL | Pantalla |
|-----|----------|
| `/acceso/`, `/acceso/olvide-clave/` | M01 Acceso |
| `/` | M02 Inicio (el panel depende de las funcionalidades) |
| `/perfil/` | M03 Mi perfil y cambio de contraseña |
| `/usuarios/` | M04 Usuarios |
| `/roles/`, `/roles/nuevo/`, `/roles/<id>/editar/` | M05 Roles y permisos (matriz de casillas) |
| `/configuracion/` | M06 Configuración general |
| `/categorias/`, `/preguntas/`, `/importaciones/` | M07, M08 y M09 (las del Avance 4 y 5) |

## Decisiones técnicas del frontend

- **Tailwind por CDN** (`cdn.tailwindcss.com`, versión fija 3.4.16, con el
  plugin `forms`), como lo trae el diseño. No hay paso de compilación. Los
  colores del diseño (`petroleo` = #1F4E6B y sus tonos) están en
  `componentes/_cabeza.html`. Tipografía Inter e íconos Material Symbols desde
  Google Fonts. Se quitó Bootstrap.
- **Clases propias con `@apply`** en `componentes/_estilos.html` (`.tarjeta`,
  `.btn-primario`, `.campo`, `.tabla`, `.badge-verde`...), para no repetir
  listas largas de clases en cada plantilla.
- **Plantillas base:** `base.html` (menú lateral, barra superior con miga de
  pan, zona horaria y menú del usuario) y `base_auth.html` (acceso, sin menú).
  403 y 404 usan una u otra según el usuario esté autenticado.
- **Componentes** en `templates/cuestionarios/componentes/`: tarjeta de resumen,
  badge de estado, encabezado de página, campo de formulario, errores, mensajes,
  paginación, estado vacío y paso de la miga de pan.
- **Colores de estado** en un solo lugar (`templatetags/simulador.py`,
  filtro `color_estado`): verde disponible/válida/aprobado, ámbar
  programado/duplicada/pendiente, rojo cerrado/error/reprobado, gris
  borrador/inactivo, azul en curso. El badge siempre lleva texto, no solo color.
- **Formularios:** `forms.EstiloMixin` pone las clases a todos los campos; los
  formularios del Avance 4 y 5 solo perdieron sus clases de Bootstrap. Las
  validaciones, el formset de opciones, el hash de duplicados y el flujo de la
  importación no cambiaron.
- **Datos reales:** tarjetas, dona y tablas salen de la base. Si no hay datos
  se muestra un estado vacío, nunca cifras inventadas. La dona de preguntas
  por categoría es SVG generado en el servidor (`segmentos_dona`), sin
  librerías de gráficos; la tabla de al lado tiene las mismas cifras.
- **Responsive:** en pantallas pequeñas el menú lateral se oculta y se abre con
  el botón de hamburguesa (JavaScript mínimo en `base.html`, sin librerías).
- **Pruebas:** `python manage.py test cuestionarios` (94 pruebas). Las de los
  Avances 4 y 5 entran con JWT (cookies) y un rol con `gestionar_preguntas` e
  `importar_preguntas`. Las de seguridad cubren:
  - login, refresh, logout y lista negra por API y por cookies;
  - la cuenta desactivada y la renovación automática en el middleware;
  - 401 en la API y redirección al login en el HTML para todas las URL;
  - 403 por funcionalidad, el rol desactivado y el permiso quitado en caliente;
  - el último administrador, el CRUD de usuarios y roles por API y el comando `crear_roles`.

---

# Consultas y reportes

Detalle completo, con el diagrama de modelos, en
[docs/MODULO_REPORTES.md](docs/MODULO_REPORTES.md).

- **Tablas nuevas** (app `academico`, migración propia): `periodos_academicos`,
  `cursos` y `matriculas`. Las 9 tablas del simulador no cambian. El eje
  temático es la tabla `categorias`.
- **Unión de un intento con los filtros:** `intentos.codigo_participante =
  username` → matrícula del período que contiene la fecha del intento → curso →
  período. Los períodos no se traslapan y cada estudiante tiene una sola
  matrícula por período.
- **Consulta única** para la pantalla y los Excel: `cuestionarios/reportes/consultas.py`
  (`intentos_base()`, `respuestas_base()`, `resumen()` y `aciertos_por_eje()`).
- **Reglas:**
  - `nota_5 = calificacion / calificacion_maxima × 5`, con dos decimales;
  - aprobado = el campo `intentos.aprobado`;
  - solo FINALIZADO y EXPIRADO entran en promedios y porcentajes.
- **M13 Períodos y cursos** (`/periodos/`, funcionalidad `gestionar_usuarios`):
  períodos, cursos y matrícula de estudiantes.
- **Datos demo:** `python manage.py cargar_datos_reportes` (`--limpiar` borra
  solo lo marcado).
- **M12 Consultas y reportes** (`/reportes/`, funcionalidad `consultar_resultados`):
  - 5 filtros jerárquicos (año → período → curso → eje → estudiante), validados también en el servidor;
  - indicadores y las 7 consultas;
  - exportación a Excel de los reportes A, B y C, también con
    `python manage.py exportar_reportes`. Hay ejemplos en `reportes_demo/`.

## Prueba funcional de extremo a extremo

```bash
python manage.py crear_roles --demo          # roles y cuentas base (ADM-001, DOC-014, ...)
python manage.py cargar_datos_reportes       # período actual, DOC-090 y datos de reportes
python manage.py preparar_demo_e2e --excel   # DOC-DEMO, EST-E2E-1..4 y los Excel de la prueba
python manage.py preparar_demo_e2e --limpiar # borra solo lo marcado por ese comando
```

Contraseñas en `.env`: `DEMO_CLAVE_E2E_DOCENTE` y `DEMO_CLAVE_E2E_ESTUDIANTE`.
Recorrido paso a paso: `docs/GUION_PRUEBA_E2E.md`. Registro de resultados:
`docs/REGISTRO_PRUEBAS.md`.

## API REST y documentación (Swagger)

| Documentación | URL |
|---|---|
| Swagger UI | `/api/docs/` |
| ReDoc | `/api/redoc/` |
| Esquema OpenAPI | `/api/schema/` |

En Swagger: `POST /api/token/` con `username` y `password`, copie el `access`, pulse **Authorize** y péguelo.

| Método | Ruta | Permiso |
|---|---|---|
| GET | `/api/simulacros/` | Estudiante: los que puede presentar. Docente: los suyos. Administrador: todos |
| GET | `/api/preguntas/` | `gestionar_preguntas` (docente / administrador) |
| PATCH | `/api/preguntas/{id}/` | `gestionar_preguntas` |
| POST | `/api/intentos/` | `presentar_evaluaciones` (estudiante) |
| GET | `/api/resultados/` | Estudiante: los suyos. Docente: los de sus cuestionarios. Administrador: todos |
| GET | `/api/reportes/` | `consultar_resultados` (docente: sus cuestionarios) |

Validar el esquema: `python manage.py spectacular --validate --fail-on-warn --file schema.yml`.

## Despliegue (Vercel + MariaDB en la nube)

### 1. Base de datos en la nube (MariaDB Cloud u otro servicio administrado)

1. Cree un servicio MariaDB y una base vacía (por ejemplo `simulador_tyt`). Anote host, puerto, usuario y contraseña.
2. Permita conexiones desde cualquier IP (Vercel no tiene IP fija) y deje TLS activo.
3. Exporte la base local (local, con MariaDB encendido):
   ```bash
   python manage.py exportar_bd_nube        # escribe deploy/bd_nube.sql (no se sube a git)
   ```
   El script trae tablas, datos ficticios de la demostración, vistas y triggers. No incluye `DEFINER`, `CREATE DATABASE` ni `USE`.
4. Cárguelo en la base de la nube:
   ```bash
   mysql --ssl -h <host> -P <puerto> -u <usuario> -p <base> < deploy/bd_nube.sql
   ```
5. Compruebe la conexión desde su equipo, apuntando las variables a la nube (en `.env` o en la terminal):
   ```bash
   # DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME de la nube y DB_SSL=true
   python manage.py migrate          # solo si faltara alguna migración
   python manage.py verificar_bd     # SELECT 1, versión, TLS y filas por tabla
   ```

### 2. Vercel

1. Importe el repositorio en Vercel. Detecta Django por `manage.py` y usa `config.wsgi.application`.
   - Instala `requirements.txt` (driver **PyMySQL**, Python puro).
   - Usa Python 3.14 (`.python-version`).
   - Ejecuta `collectstatic` y publica `STATIC_ROOT` en su CDN.
2. En **Settings → Environment Variables** cree las variables de la tabla de abajo.
3. Despliegue. La página de inicio debe pedir el acceso. Swagger queda en `https://<su-proyecto>.vercel.app/api/docs/`.

| Variable | Valor |
|---|---|
| `SECRET_KEY` | Cadena larga y aleatoria (obligatoria con `DEBUG=False`) |
| `JWT_SIGNING_KEY` | Otra cadena larga y aleatoria (obligatoria) |
| `DEBUG` | `False` (es el valor por defecto en Vercel) |
| `ALLOWED_HOSTS` | Su dominio propio, si tiene; `.vercel.app` se agrega solo |
| `CSRF_TRUSTED_ORIGINS` | `https://<su-proyecto>.vercel.app` (y el dominio propio) |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Los de la base en la nube |
| `DB_SSL` | `true` |
| `DB_SSL_CA` | Opcional: certificado del proveedor (por defecto, el de `certifi`) |

Con `DEBUG=False` el sitio activa:
- `SECURE_PROXY_SSL_HEADER`;
- `SECURE_SSL_REDIRECT`;
- `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` y cookies JWT `Secure`.

La zona horaria sigue en `America/Bogota`, con `USE_TZ = False` y `SET time_zone = '-05:00'` en cada conexión.

### Cuentas de prueba

Las crean `crear_roles --demo`, `cargar_datos_reportes` y `preparar_demo_e2e`. Las contraseñas están en las variables `DEMO_CLAVE_*` del `.env` (ver `.env.example`); no se escriben aquí.

| Usuario | Rol |
|---|---|
| ADM-001 | Administrador |
| DOC-014, DOC-090, DOC-DEMO | Docente Evaluador |
| EST-2031, EST-3001 a EST-3008, EST-E2E-1 a EST-E2E-4 | Estudiante |
