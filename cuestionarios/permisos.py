"""
Control de acceso del simulador, verificado SIEMPRE en el servidor con
user.has_perm('seguridad.<funcionalidad>').

- Las funcionalidades (permisos) están en funcionalidades.py.
- Un rol es un Group de Django con su RolSistema; sus permisos se eligen en
  M05 Roles y permisos. Si el rol está inactivo, no da ningún permiso
  (backends.py). Los superusuarios tienen todos los permisos.
- MODULOS dice qué funcionalidad pide cada pantalla. Lo usan las vistas
  (ModuloRequeridoMixin, @modulo_requerido), el menú lateral y la miga de pan.
- Para vistas sueltas: PermisoRequeridoMixin y @permiso_requerido. En la API:
  api.TieneFuncionalidad.

Sin usuario autenticado -> login (HTML) o 401 (API). Sin permiso -> 403
(página propia en HTML, JSON en la API).
"""
from functools import wraps

from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.models import Group, User
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.urls import reverse

from .funcionalidades import ADMINISTRADOR, CODENAMES, permiso

SISTEMA = 'Módulos de sistema'
ACADEMICA = 'Gestión académica'
SIN_PERMISO = 'Su rol no tiene permiso para usar esta funcionalidad.'

# codigo -> datos del módulo
#   url:          nombre de la URL del menú (None si aún no existe)
#   urls:         nombres de URL del módulo (ítem activo y miga de pan)
#   permisos:     funcionalidades que lo habilitan (basta con una). Vacío =
#                 cualquier usuario autenticado.
#   proximamente: aparece en el menú pero aún no se programa (fases 6 a 8)
MODULOS = {
    'M02': {'nombre': 'Inicio', 'grupo': SISTEMA, 'icono': 'home', 'url': 'cuestionarios:inicio',
            'urls': ['inicio'], 'permisos': []},
    'M03': {'nombre': 'Mi perfil', 'grupo': SISTEMA, 'icono': 'person', 'url': 'cuestionarios:perfil',
            'urls': ['perfil'], 'permisos': []},
    'M04': {'nombre': 'Usuarios', 'grupo': SISTEMA, 'icono': 'group', 'url': 'cuestionarios:usuario_lista',
            'urls': ['usuario_lista', 'usuario_crear', 'usuario_editar', 'usuario_estado'],
            'permisos': ['gestionar_usuarios']},
    'M05': {'nombre': 'Roles y permisos', 'grupo': SISTEMA, 'icono': 'admin_panel_settings',
            'url': 'cuestionarios:roles', 'urls': ['roles', 'rol_crear', 'rol_editar', 'rol_estado', 'rol_eliminar'],
            'permisos': ['gestionar_roles']},
    'M06': {'nombre': 'Configuración general', 'grupo': SISTEMA, 'icono': 'settings',
            'url': 'cuestionarios:configuracion', 'urls': ['configuracion'], 'permisos': ['ver_configuracion']},
    # Filtros de los reportes: período académico, curso y matrícula
    'M13': {'nombre': 'Períodos y cursos', 'grupo': SISTEMA, 'icono': 'calendar_month',
            'url': 'cuestionarios:periodo_lista',
            'urls': ['periodo_lista', 'periodo_crear', 'periodo_editar', 'curso_crear', 'curso_editar',
                     'curso_detalle', 'matricula_quitar'],
            'permisos': ['gestionar_usuarios']},
    'M07': {'nombre': 'Categorías y competencias', 'grupo': ACADEMICA, 'icono': 'category',
            'url': 'cuestionarios:categoria_lista',
            'urls': ['categoria_lista', 'categoria_crear', 'categoria_editar', 'categoria_estado'],
            'permisos': ['gestionar_preguntas']},
    'M08': {'nombre': 'Banco de preguntas', 'grupo': ACADEMICA, 'icono': 'quiz',
            'url': 'cuestionarios:pregunta_lista',
            'urls': ['pregunta_lista', 'pregunta_crear', 'pregunta_detalle', 'pregunta_editar', 'pregunta_estado'],
            'permisos': ['gestionar_preguntas']},
    'M09': {'nombre': 'Importar Excel', 'grupo': ACADEMICA, 'icono': 'upload_file',
            'url': 'cuestionarios:importar',
            'urls': ['importar', 'importacion_lista', 'importacion_detalle', 'importacion_confirmar',
                     'importacion_cancelar', 'descargar_plantilla'],
            'permisos': ['importar_preguntas']},
    'M10': {'nombre': 'Cuestionarios', 'grupo': ACADEMICA, 'icono': 'assignment',
            'url': 'cuestionarios:cuestionario_lista',
            'urls': ['cuestionario_lista', 'cuestionario_crear', 'cuestionario_editar', 'cuestionario_preguntas',
                     'cuestionario_agregar', 'cuestionario_quitar', 'cuestionario_mover', 'cuestionario_puntaje',
                     'cuestionario_activar', 'cuestionario_desactivar'],
            'permisos': ['configurar_cuestionarios']},
    # Fases 7 y 8: solo aparecen en el menú de quien tenga la funcionalidad
    'M11': {'nombre': 'Presentación (estudiante)', 'grupo': ACADEMICA, 'icono': 'edit_note', 'url': 'cuestionarios:inicio',
            'urls': ['examen', 'resultado'], 'permisos': ['presentar_evaluaciones']},
    # Consultas, reportes y exportación a Excel (filtros, 7 consultas, reportes A/B/C)
    'M12': {'nombre': 'Consultas y reportes', 'grupo': ACADEMICA, 'icono': 'leaderboard',
            'url': 'cuestionarios:reportes', 'urls': ['reportes', 'reportes_opciones', 'reportes_exportar'],
            'permisos': ['consultar_resultados']},
}

# Funcionalidades que muestran el panel de gestión en el inicio
FUNCIONALIDADES_GESTION = ['gestionar_usuarios', 'gestionar_roles', 'gestionar_preguntas', 'importar_preguntas',
                           'configurar_cuestionarios', 'consultar_resultados']
FUNCIONALIDADES_ESTUDIANTE = ['presentar_evaluaciones', 'ver_calificacion_propia']


# ------------------------------------------------------------- consultas

def tiene(usuario, codename):
    """¿El usuario tiene la funcionalidad? (has_perm, verificado en el servidor)"""
    return bool(usuario and usuario.is_authenticated and usuario.has_perm(permiso(codename)))


def funcionalidades_de(usuario):
    """Conjunto de funcionalidades efectivas (rol activo o superusuario)."""
    if not (usuario and usuario.is_authenticated):
        return set()
    return {codename for codename in CODENAMES if usuario.has_perm(permiso(codename))}


def tiene_alguna(usuario, codenames):
    return any(tiene(usuario, codename) for codename in codenames)


def tiene_acceso(usuario, modulo):
    """¿Puede el usuario entrar al módulo?"""
    datos = MODULOS[modulo]
    if not (usuario and usuario.is_authenticated) or datos.get('proximamente'):
        return False
    return not datos['permisos'] or tiene_alguna(usuario, datos['permisos'])


def modulo_de_url(nombre_url):
    """Código del módulo al que pertenece un nombre de URL, o None."""
    for codigo, datos in MODULOS.items():
        if nombre_url in datos['urls']:
            return codigo
    return None


def menu_para(usuario, modulo_actual=None):
    """Grupos del menú lateral con los módulos que permiten los permisos
    REALES del usuario (incluye los "Próximamente" que tendrá)."""
    grupos = []
    for codigo, datos in MODULOS.items():
        if datos['permisos'] and not tiene_alguna(usuario, datos['permisos']):
            continue
        if not grupos or grupos[-1]['nombre'] != datos['grupo']:
            grupos.append({'nombre': datos['grupo'], 'items': []})
        grupos[-1]['items'].append({
            'codigo': codigo,
            'nombre': datos['nombre'],
            'icono': datos['icono'],
            'url': reverse(datos['url']) if datos['url'] else None,
            'activo': codigo == modulo_actual,
            'proximamente': datos.get('proximamente', False),
        })
    return grupos


# --------------------------------------------------------------- roles

def roles():
    """Grupos que son roles del sistema (tienen RolSistema)."""
    return Group.objects.filter(rol_sistema__isnull=False).select_related('rol_sistema')


def rol_de(usuario):
    """Group del rol del usuario (cada usuario tiene uno), o None."""
    if usuario is None or not usuario.is_authenticated:
        return None
    if not hasattr(usuario, '_rol_simulador'):
        # groups.all() aprovecha prefetch_related('groups__rol_sistema')
        usuario._rol_simulador = next(
            (grupo for grupo in usuario.groups.all() if hasattr(grupo, 'rol_sistema')), None)
    return usuario._rol_simulador


def nombre_rol(usuario):
    rol = rol_de(usuario)
    if rol:
        return rol.name
    return ADMINISTRADOR if getattr(usuario, 'is_superuser', False) else None


def asignar_rol(usuario, grupo):
    """Deja al usuario con exactamente un rol. Los grupos que no son roles no
    se tocan."""
    usuario.groups.remove(*Group.objects.filter(rol_sistema__isnull=False))
    usuario.groups.add(grupo)
    if hasattr(usuario, '_rol_simulador'):
        del usuario._rol_simulador


def administradores_activos():
    """Cuentas activas que administran el sistema: rol Administrador o
    superusuario."""
    return User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(groups__name=ADMINISTRADOR, groups__rol_sistema__isnull=False)).distinct()


def es_administrador(usuario):
    return administradores_activos().filter(pk=usuario.pk).exists()


def datos_participante(usuario):
    """Datos con los que el estudiante queda en la tabla intentos (fase 7):

        Intento.objects.create(cuestionario=c, **datos_participante(request.user))

    nombre_participante es el nombre completo y codigo_participante el
    username (su código, ej. EST-2031). Se recortan al largo de las columnas:
    VARCHAR(150) y VARCHAR(50).
    """
    nombre = usuario.get_full_name().strip() or usuario.username
    return {'nombre_participante': nombre[:150], 'codigo_participante': usuario.username[:50]}


# ------------------------------------------------------ control de acceso

class PermisoRequeridoMixin(AccessMixin):
    """Vistas basadas en clases: `permisos = ['gestionar_preguntas']` (basta
    con una). Sin usuario -> login (con ?next=). Sin permiso -> 403."""
    permisos = []

    def tiene_permiso(self, usuario):
        return not self.permisos or tiene_alguna(usuario, self.permisos)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()  # redirige al login
        if not self.tiene_permiso(request.user):
            raise PermissionDenied(SIN_PERMISO)
        return super().dispatch(request, *args, **kwargs)


class ModuloRequeridoMixin(PermisoRequeridoMixin):
    """Igual, tomando los permisos del módulo: `modulo = 'M08'`."""
    modulo = None

    def tiene_permiso(self, usuario):
        return tiene_acceso(usuario, self.modulo)


def permiso_requerido(*codenames, modulo=None):
    """Lo mismo para vistas de función:

        @permiso_requerido('gestionar_usuarios')
        @permiso_requerido(modulo='M09')

    Debe ir ENCIMA de @require_POST: así una petición sin sesión va al login
    y no recibe un 405.
    """
    def decorador(vista):
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            permitido = tiene_acceso(request.user, modulo) if modulo else (
                not codenames or tiene_alguna(request.user, codenames))
            if not permitido:
                raise PermissionDenied(SIN_PERMISO)
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


def modulo_requerido(modulo):
    return permiso_requerido(modulo=modulo)
