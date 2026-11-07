"""
Datos que todas las plantillas necesitan: el sistema (nombre, institución,
soporte), el rol, el menú lateral filtrado por rol y la miga de pan.

Se registra en settings.TEMPLATES. También corre en las páginas 403 y 404,
donde puede no haber resolver_match.
"""
from django.conf import settings
from django.urls import reverse

from .permisos import MODULOS, menu_para, modulo_de_url, nombre_rol


def datos_sistema():
    return {
        'nombre': settings.SIMULADOR_NOMBRE,
        'institucion': settings.SIMULADOR_INSTITUCION,
        'soporte': settings.SIMULADOR_SOPORTE,
        'sede': settings.SIMULADOR_SEDE,
        'zona_horaria': f'{settings.TIME_ZONE} (COT)',
    }


def simulador(request):
    usuario = getattr(request, 'user', None)
    autenticado = bool(usuario and usuario.is_authenticated)
    contexto = {
        'sistema': datos_sistema(),
        # 403.html y 404.html heredan del layout con menú solo si hay sesión
        'plantilla_base': 'cuestionarios/base.html' if autenticado else 'cuestionarios/base_auth.html',
    }
    if not autenticado:
        return contexto

    coincidencia = getattr(request, 'resolver_match', None)
    actual = modulo_de_url(coincidencia.url_name) if coincidencia else None
    miga = []
    if actual:
        datos = MODULOS[actual]
        miga = [{'nombre': datos['grupo']},
                {'nombre': datos['nombre'], 'url': reverse(datos['url']) if datos['url'] else None}]
    contexto.update({
        'rol': nombre_rol(usuario),
        'menu': menu_para(usuario, actual),
        'modulo_actual': actual,
        'miga': miga,
    })
    return contexto
