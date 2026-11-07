"""
Funcionalidades del simulador: ÚNICO lugar donde se definen.

Cada funcionalidad es un permiso de Django personalizado
('seguridad.<codename>'), declarado en seguridad.models.RolSistema.Meta.permissions. Un rol
(Group + RolSistema) habilita o restringe cada una con una casilla. Las vistas
HTML, la API, el menú y la matriz de roles leen esta lista.

Este módulo no importa modelos: lo usa seguridad/models.py.
"""

# App de RolSistema, donde viven los permisos: has_perm('seguridad.<codename>')
APP = 'seguridad'

# (codename, nombre en español, descripción, grupo de la matriz)
FUNCIONALIDADES = [
    ('gestionar_usuarios', 'Gestionar usuarios',
     'Crear y editar usuarios, asignarles rol y activar o desactivar cuentas.', 'Administración'),
    ('gestionar_roles', 'Gestionar roles y permisos',
     'Crear, editar, activar y desactivar roles y elegir sus funcionalidades.', 'Administración'),
    ('ver_configuracion', 'Ver la configuración general',
     'Consultar los datos del sistema (nombre, zona horaria, soporte).', 'Administración'),
    ('gestionar_preguntas', 'Gestionar el banco de preguntas',
     'Crear, editar, activar y desactivar categorías y preguntas.', 'Banco de preguntas'),
    ('importar_preguntas', 'Importar preguntas desde Excel',
     'Cargar archivos .xlsx, revisar la vista previa y confirmar la importación.', 'Banco de preguntas'),
    ('configurar_cuestionarios', 'Configurar y habilitar cuestionarios',
     'Fechas, tiempos, intentos, notas y preguntas de cada cuestionario (M10).', 'Evaluación'),
    ('consultar_resultados', 'Consultar resultados',
     'Ver los resultados y calificaciones de todos los participantes (M12).', 'Evaluación'),
    ('presentar_evaluaciones', 'Presentar evaluaciones',
     'Ver los cuestionarios habilitados, responderlos y finalizar sus intentos (M11).', 'Estudiante'),
    ('ver_calificacion_propia', 'Consultar su propia calificación',
     'Ver solo sus intentos y sus notas.', 'Estudiante'),
]

CODENAMES = [codename for codename, *_ in FUNCIONALIDADES]
NOMBRE = {codename: nombre for codename, nombre, *_ in FUNCIONALIDADES}

# Para RolSistema.Meta.permissions
PERMISOS_META = [(codename, nombre) for codename, nombre, *_ in FUNCIONALIDADES]


def permiso(codename):
    """'gestionar_usuarios' -> 'seguridad.gestionar_usuarios' (para has_perm)."""
    return f'{APP}.{codename}'


# ------------------------------------------------------ roles predeterminados

ADMINISTRADOR = 'Administrador'
ESTUDIANTE = 'Estudiante'

ROLES_PREDETERMINADOS = {
    ADMINISTRADOR: {
        'descripcion': 'Administra usuarios, roles y la configuración; gestiona el banco de preguntas, '
                       'importa preguntas, configura cuestionarios y consulta resultados.',
        'funcionalidades': ['gestionar_usuarios', 'gestionar_roles', 'ver_configuracion', 'gestionar_preguntas',
                            'importar_preguntas', 'configurar_cuestionarios', 'consultar_resultados'],
    },
    ESTUDIANTE: {
        'descripcion': 'Inicia sesión, ve los cuestionarios habilitados, responde evaluaciones, finaliza sus '
                       'intentos y consulta su propia calificación.',
        'funcionalidades': ['presentar_evaluaciones', 'ver_calificacion_propia'],
    },
}

# Funcionalidades que solo dan acceso a los datos propios. No cuentan para la
# regla "no se otorga lo que no se tiene" (reglas.py): un administrador puede
# crear estudiantes aunque él no presente evaluaciones.
PERSONALES = ['presentar_evaluaciones', 'ver_calificacion_propia']

# Al rol Administrador nunca se le pueden quitar estas funcionalidades
PROTEGIDAS_ADMINISTRADOR = ['gestionar_usuarios', 'gestionar_roles']

# Rol personalizado de la demostración (crear_roles --demo)
ROL_DEMO = {
    'nombre': 'Docente Evaluador',
    'descripcion': 'Crea preguntas, configura cuestionarios y consulta resultados. No administra usuarios.',
    'funcionalidades': ['gestionar_preguntas', 'configurar_cuestionarios', 'consultar_resultados'],
}
