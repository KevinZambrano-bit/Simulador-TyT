"""
Filtros de plantilla del simulador. Uso: {% load simulador %}

    {{ user|iniciales }}            -> 'LO' (avatar)
    {{ user|rol }}                  -> 'Estudiante' (nombre del rol)
    {{ importacion.estado|color_estado }} -> 'verde' (badge)
"""
from django import template

from ..permisos import nombre_rol, rol_de

register = template.Library()

# Color del badge según el estado (los colores están en _estilos.html):
# verde = disponible/válida/aprobado, ámbar = programado/duplicada/pendiente,
# rojo = cerrado/error/reprobado, gris = borrador/inactivo, azul = en curso.
COLOR_ESTADO = {
    'DISPONIBLE': 'verde', 'VALIDA': 'verde', 'CONFIRMADA': 'verde', 'APROBADO': 'verde', 'ACTIVO': 'verde',
    'PROGRAMADO': 'ambar', 'DUPLICADA': 'ambar', 'PENDIENTE': 'ambar',
    'CERRADO': 'rojo', 'ERROR': 'rojo', 'FALLIDA': 'rojo', 'REPROBADO': 'rojo',
    'BORRADOR': 'gris', 'CANCELADA': 'gris', 'INACTIVO': 'gris', 'EXPIRADO': 'gris',
    'EN_CURSO': 'azul', 'FINALIZADO': 'azul',
}


@register.filter
def color_estado(estado):
    return COLOR_ESTADO.get(str(estado).upper(), 'gris')


@register.filter
def duracion(segundos):
    """754 -> '12 min 34 s'; 3725 -> '1 h 02 min'."""
    try:
        segundos = max(int(segundos or 0), 0)
    except (TypeError, ValueError):
        return '—'
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    if horas:
        return f'{horas} h {minutos:02d} min'
    return f'{minutos} min {segundos:02d} s'


@register.filter
def iniciales(usuario):
    """Dos letras para el avatar: primer nombre y primer apellido."""
    nombres = (usuario.first_name or '').split()
    apellidos = (usuario.last_name or '').split()
    letras = (nombres[:1] + apellidos[:1]) or (usuario.username or '?').replace('-', ' ').split()[:2]
    return ''.join(palabra[0] for palabra in letras).upper()[:2]


@register.filter
def rol(usuario):
    return nombre_rol(usuario) or 'Sin rol'


@register.filter
def rol_activo(usuario):
    """False si el rol del usuario está desactivado."""
    grupo = rol_de(usuario)
    return grupo is None or grupo.rol_sistema.activo
