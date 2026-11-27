"""
M12 Consultas y reportes (funcionalidad consultar_resultados).

- ReportesView          pantalla: 5 filtros jerárquicos, indicadores y las 7 consultas
- reportes_opciones     JSON con las opciones compatibles de cada filtro (lo usa el JavaScript)
- reportes_exportar     .xlsx de los reportes A, B y C

Las tres usan la misma lectura de filtros (reportes/filtros.leer_filtros) y
las mismas consultas (reportes/consultas.py), y exigen JWT y el permiso en el
servidor: sin sesión -> login (HTML/Excel) o 401 (JSON); sin permiso -> 403.
"""
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.generic import TemplateView

from evaluaciones import acceso

from .models import Cuestionario
from .permisos import SIN_PERMISO, ModuloRequeridoMixin, permiso_requerido, tiene_acceso
from .reportes import consultas
from .reportes import resultados
from .reportes.excel import REPORTES, exportar, exportar_resultados
from .reportes.filtros import CONSULTAS, leer_filtros, opciones

POR_PAGINA = 10
REGLA_APROBACION = ('Aprobado: nota del intento ≥ nota de aprobación de su cuestionario. Notas en escala de '
                    '0,0 a 5,0 (calificación ÷ nota máxima × 5). Solo cuentan los intentos terminados '
                    '(finalizados o expirados); los que están en curso no entran en promedios ni porcentajes.')

# Gráfico del historial (SVG): tamaño y márgenes
ANCHO, ALTO = 640, 240
IZQUIERDA, DERECHA, ARRIBA, ABAJO = 44, 20, 16, 44


def grafico_historial(intentos):
    """Puntos del gráfico de evolución de la nota (intentos terminados, en
    orden cronológico). Coordenadas como texto con punto decimal."""
    puntos = [i for i in intentos if i.nota_5 is not None]
    if not puntos:
        return None
    ancho_util, alto_util = ANCHO - IZQUIERDA - DERECHA, ALTO - ARRIBA - ABAJO
    salida = []
    for indice, intento in enumerate(puntos):
        x = IZQUIERDA + (ancho_util / 2 if len(puntos) == 1 else indice * ancho_util / (len(puntos) - 1))
        y = ARRIBA + float(consultas.ESCALA - intento.nota_5) / float(consultas.ESCALA) * alto_util
        salida.append({'x': f'{x:.1f}', 'y': f'{y:.1f}', 'nota': intento.nota_5, 'fecha': intento.fecha_inicio,
                       'cuestionario': intento.cuestionario.nombre, 'aprobado': intento.aprobado})
    lineas = [{'valor': v, 'y': f'{ARRIBA + (5 - v) / 5 * alto_util:.1f}'} for v in range(0, 6)]
    return {'puntos': salida, 'lineas': lineas, 'ancho': ANCHO, 'alto': ALTO, 'izquierda': IZQUIERDA,
            'derecha': ANCHO - DERECHA, 'base': ALTO - ABAJO,
            'trazo': ' '.join(f'{p["x"]},{p["y"]}' for p in salida)}


class ReportesView(ModuloRequeridoMixin, TemplateView):
    modulo = 'M12'
    template_name = 'cuestionarios/reportes.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        filtros = leer_filtros(self.request.GET, self.request.user)
        intentos = filtros.intentos()
        respuestas = filtros.respuestas()
        seleccion = filtros.seleccion()
        contexto.update({
            'filtros': filtros,
            'seleccion': seleccion,
            # Solo parámetros ya validados: lo que se descartó no viaja al Excel
            'qs_filtros': urlencode({clave: valor for clave, valor in seleccion.items() if valor}),
            'opciones': opciones(filtros),
            'consultas': CONSULTAS,
            'ordenes': consultas.ORDENES,
            'regla': REGLA_APROBACION,
            'indicadores': consultas.resumen(intentos),
            'indicadores_eje': consultas.indicadores_eje(respuestas) if filtros.eje else None,
            'reportes_excel': [('A', 'Reporte A · Consolidado general'), ('B', 'Reporte B · Desempeño por eje'),
                               ('C', 'Reporte C · Historial individual')],
        })

        consulta = filtros.consulta
        if consulta == 'consolidado':
            filas = consultas.consolidado(intentos, filtros.orden)
        elif consulta == 'periodos':
            filas = consultas.por_periodo(intentos)
        elif consulta == 'cursos':
            filas = consultas.por_curso(intentos)
        elif consulta == 'ejes':
            filas = consultas.aciertos_por_eje(respuestas)
        elif consulta == 'estudiantes':
            filas = consultas.por_estudiante(intentos, filtros.orden)
        elif consulta == 'historial':
            filas = consultas.historial(intentos) if filtros.estudiante else []
            if filtros.estudiante:
                contexto['grafico'] = grafico_historial(list(filas))
        else:
            filas = consultas.preguntas_dificiles(respuestas)
        contexto['pagina'] = Paginator(filas, POR_PAGINA).get_page(self.request.GET.get('page'))
        return contexto


def reportes_opciones(request):
    """Opciones compatibles de cada filtro con lo elegido. JSON: sin sesión
    responde 401 (no redirige) y sin permiso 403."""
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Inicie sesión.'}, status=401)
    if not tiene_acceso(request.user, 'M12'):
        return JsonResponse({'detail': SIN_PERMISO}, status=403)
    filtros = leer_filtros(request.GET, request.user)
    return JsonResponse({'seleccion': filtros.seleccion(), 'opciones': opciones(filtros), 'avisos': filtros.avisos})


@permiso_requerido(modulo='M12')
def reportes_exportar(request, tipo):
    """Descarga el Excel con TODOS los registros de los filtros de la URL."""
    tipo = tipo.upper()
    if tipo not in REPORTES:
        raise Http404('Reporte no encontrado.')
    contenido, nombre = exportar(tipo, leer_filtros(request.GET, request.user))
    respuesta = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return respuesta


# ------------------------------------------- Resultados de UNA evaluación

def _cuestionario_propio(request, pk):
    """Solo el dueño o un administrador (403 a los demás, también al
    estudiante: ese ya lo frena permiso_requerido)."""
    cuestionario = get_object_or_404(Cuestionario.objects.select_related('configuracion__eje'), pk=pk)
    acceso.exigir_dueno(request.user, cuestionario)
    return cuestionario


@permiso_requerido('consultar_resultados')
def resultados_cuestionario(request, pk):
    """Resultados de la evaluación: estudiantes (mejor intento), resumen por
    estudiante y por intento, distribución, preguntas y ejes."""
    cuestionario = _cuestionario_propio(request, pk)
    datos = resultados.resultados_cuestionario(cuestionario)
    return render(request, 'cuestionarios/resultados_cuestionario.html', {
        'cuestionario': cuestionario, 'regla': REGLA_APROBACION, **datos})


@permiso_requerido('consultar_resultados')
def resultados_cuestionario_exportar(request, pk):
    cuestionario = _cuestionario_propio(request, pk)
    contenido, nombre = exportar_resultados(cuestionario, resultados.resultados_cuestionario(cuestionario))
    respuesta = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return respuesta
