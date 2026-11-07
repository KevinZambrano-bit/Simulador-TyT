"""
Reglas de seguridad de usuarios y roles. Las usan los formularios (HTML) y
la API, así las dos aplican exactamente lo mismo.

Cada validación lanza ReglaError con un mensaje para el usuario.

- Los roles predeterminados no se pueden borrar, renombrar ni desactivar.
- Al rol Administrador no se le puede quitar gestionar_usuarios ni gestionar_roles.
- Nadie puede desactivarse a sí mismo, cambiarse su propio rol ni desactivar
  el rol al que pertenece.
- No se puede dejar el sistema sin ningún administrador activo.
- No se otorga lo que no se tiene: nadie puede asignar un rol, ni dar o
  quitar a un rol una funcionalidad, que él mismo no tenga, ni modificar una
  cuenta con más funcionalidades que las suyas (los superusuarios sí pueden).
  Las funcionalidades PERSONALES (las del estudiante) no cuentan.
"""
from django.contrib.auth.models import Group, Permission
from django.db import transaction

from .autenticacion_jwt import revocar_tokens
from .funcionalidades import ADMINISTRADOR, APP, CODENAMES, NOMBRE, PERSONALES, PROTEGIDAS_ADMINISTRADOR
from seguridad.models import RolSistema
from .permisos import administradores_activos, es_administrador, funcionalidades_de, rol_de


class ReglaError(Exception):
    pass


def funcionalidades_rol(grupo):
    """Funcionalidades marcadas en el rol (aunque el rol esté inactivo)."""
    if grupo is None:
        return set()
    return set(grupo.permissions.filter(content_type__app_label=APP, codename__in=CODENAMES)
               .values_list('codename', flat=True))


def funcionalidades_cuenta(usuario):
    """Lo que la cuenta tendría con su rol activo (para comparar con el editor)."""
    if usuario.is_superuser:
        return set(CODENAMES)
    return funcionalidades_rol(rol_de(usuario))


def faltantes(editor, codenames):
    """Funcionalidades de `codenames` que el editor no tiene y no podría
    otorgar ni quitar (las personales no cuentan; un superusuario puede todo)."""
    if editor.is_superuser:
        return set()
    return set(codenames) - funcionalidades_de(editor) - set(PERSONALES)


def nombres(codenames):
    return ', '.join(NOMBRE[c] for c in CODENAMES if c in set(codenames))


# --------------------------------------------------------------- usuarios

def validar_gestion_usuario(editor, objetivo):
    """¿Puede el editor modificar esta cuenta?"""
    if not objetivo.pk or objetivo.pk == editor.pk:
        return
    if objetivo.is_superuser and not editor.is_superuser:
        raise ReglaError('Solo un superusuario puede modificar la cuenta de otro superusuario.')
    faltan = faltantes(editor, funcionalidades_cuenta(objetivo))
    if faltan:
        raise ReglaError('No puede modificar una cuenta que tiene funcionalidades que usted no tiene '
                         f'({nombres(faltan)}).')


def validar_estado_usuario(editor, objetivo, activo):
    if activo or not objetivo.pk or not objetivo.is_active:
        return
    if objetivo.pk == editor.pk:
        raise ReglaError('No puede desactivar su propia cuenta.')
    if es_administrador(objetivo) and not administradores_activos().exclude(pk=objetivo.pk).exists():
        raise ReglaError('No se puede desactivar al último administrador activo del sistema.')


def validar_rol_usuario(editor, objetivo, grupo):
    """Asignar `grupo` como rol de `objetivo` (nuevo o existente)."""
    actual = rol_de(objetivo) if objetivo.pk else None
    if objetivo.pk and actual and actual.pk == grupo.pk:
        return
    if objetivo.pk and objetivo.pk == editor.pk:
        raise ReglaError('No puede cambiar su propio rol.')
    if (objetivo.pk and objetivo.is_active and not objetivo.is_superuser and actual
            and actual.name == ADMINISTRADOR
            and not administradores_activos().exclude(pk=objetivo.pk).exists()):
        raise ReglaError('No se puede quitar el rol Administrador al último administrador activo.')
    faltan = faltantes(editor, funcionalidades_rol(grupo))
    if faltan:
        raise ReglaError(f'No puede asignar el rol "{grupo.name}": tiene funcionalidades que usted no tiene '
                         f'({nombres(faltan)}).')


@transaction.atomic
def cambiar_estado_usuario(editor, usuario, activo):
    validar_gestion_usuario(editor, usuario)
    validar_estado_usuario(editor, usuario, activo)
    usuario.is_active = activo
    usuario.save(update_fields=['is_active'])
    if not activo:
        revocar_tokens(usuario)  # sus refresh vigentes dejan de servir


# ------------------------------------------------------------------ roles

def validar_rol(editor, grupo, nombre, codenames, activo):
    """Crear (grupo=None) o editar un rol."""
    rol = getattr(grupo, 'rol_sistema', None) if grupo else None
    codenames = set(codenames)
    actuales = funcionalidades_rol(grupo)

    if rol and rol.es_predeterminado:
        if nombre != grupo.name:
            raise ReglaError('Los roles predeterminados no se pueden renombrar.')
        if not activo:
            raise ReglaError('Los roles predeterminados no se pueden desactivar.')
    if (grupo and grupo.name == ADMINISTRADOR) or (not grupo and nombre == ADMINISTRADOR):
        faltan = set(PROTEGIDAS_ADMINISTRADOR) - codenames
        if faltan:
            raise ReglaError(f'Al rol Administrador no se le puede quitar: {nombres(faltan)}.')
    if grupo and not activo and rol and rol.activo and editor.groups.filter(pk=grupo.pk).exists():
        raise ReglaError('No puede desactivar el rol que usted mismo tiene.')
    sin_permiso = faltantes(editor, codenames ^ actuales)
    if sin_permiso:
        raise ReglaError('Solo puede dar o quitar funcionalidades que usted mismo tiene '
                         f'(no tiene: {nombres(sin_permiso)}).')


@transaction.atomic
def guardar_rol(grupo, nombre, descripcion, codenames, activo):
    """Guarda el Group, su RolSistema y sus permisos (las casillas)."""
    grupo = grupo or Group()
    grupo.name = nombre
    grupo.save()
    rol, _ = RolSistema.objects.get_or_create(group=grupo)
    rol.descripcion = descripcion or ''
    rol.activo = activo
    rol.save()
    # Se reemplazan solo las funcionalidades; otros permisos del grupo, si los hay, se conservan
    otros = grupo.permissions.exclude(content_type__app_label=APP, codename__in=CODENAMES)
    grupo.permissions.set(list(otros) + list(
        Permission.objects.filter(content_type__app_label=APP, codename__in=codenames)))
    return grupo


def cambiar_estado_rol(editor, grupo, activo):
    validar_rol(editor, grupo, grupo.name, funcionalidades_rol(grupo), activo)
    grupo.rol_sistema.activo = activo
    grupo.rol_sistema.save(update_fields=['activo', 'fecha_actualizacion'])


def eliminar_rol(editor, grupo):
    rol = grupo.rol_sistema
    if rol.es_predeterminado:
        raise ReglaError('Los roles predeterminados no se pueden borrar.')
    if grupo.user_set.exists():
        raise ReglaError('El rol tiene usuarios asignados: cámbieles el rol antes de borrarlo, o desactívelo.')
    sin_permiso = faltantes(editor, funcionalidades_rol(grupo))
    if sin_permiso:
        raise ReglaError(f'No puede borrar un rol con funcionalidades que usted no tiene ({nombres(sin_permiso)}).')
    grupo.delete()  # borra también su RolSistema (CASCADE)
