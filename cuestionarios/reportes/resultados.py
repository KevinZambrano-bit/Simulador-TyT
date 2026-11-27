"""
Resultados de UNA evaluación (pantalla "Resultados de la evaluación" del
docente y su Excel). Reutiliza consultas.py filtrando por cuestionario, así
los números coinciden con el módulo de reportes.

Reglas:
- Nota del estudiante = la MEJOR nota (escala 0 a 5) de sus intentos
  terminados (FINALIZADO + EXPIRADO). Aprobado = esa nota, en la escala del
  cuestionario, >= su nota de aprobación.
- "Por estudiante: mejor intento": participantes, aprobados, reprobados,
  promedio, mínima y máxima salen de una nota por estudiante.
- "Por intento": consultas.resumen(), igual que el módulo de reportes.
- Distribución en 0-1, 1-2, 2-3, 3-4 y 4-5 (el 5 cuenta en el último rango).
"""
from decimal import Decimal

from academico.models import Matricula
from cuestionarios.models import Intento

from . import consultas

RANGOS = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
MAS_FALLADAS = 3

# Gráfico de barras (SVG)
ANCHO, ALTO = 520, 220
IZQUIERDA, ARRIBA, ABAJO = 36, 16, 36


def _rango(nota):
    """Índice del rango de una nota 0-5 (el 5 va en 4-5)."""
    return min(int(Decimal(nota)), len(RANGOS) - 1)


def _codigos_matriculados(cuestionario):
    """Estudiantes de los cursos asignados (para listar a quien no presentó)."""
    # Sin configuración guardada, getattr da None (RelatedObjectDoesNotExist es AttributeError)
    configuracion = getattr(cuestionario, 'configuracion', None)
    cursos = list(configuracion.cursos.all()) if configuracion else []
    if not cursos:
        return {}
    return {m.estudiante.username: m.estudiante.get_full_name() or m.estudiante.username
            for m in Matricula.objects.filter(curso__in=cursos).select_related('estudiante')}


def por_estudiante(cuestionario, intentos):
    """Una fila por estudiante con su mejor intento terminado."""
    filas = {}
    for intento in intentos.order_by('fecha_inicio', 'pk'):
        fila = filas.setdefault(intento.codigo_participante, {
            'codigo': intento.codigo_participante, 'nombre': intento.nombre_participante,
            'intentos': 0, 'terminados': 0, 'en_curso': 0, 'mejor': None,
        })
        fila['intentos'] += 1
        if intento.estado in consultas.ESTADOS_TERMINADOS and intento.nota_5 is not None:
            fila['terminados'] += 1
            if fila['mejor'] is None or intento.nota_5 > fila['mejor'].nota_5:
                fila['mejor'] = intento
        elif intento.estado == Intento.Estado.EN_CURSO:
            fila['en_curso'] += 1

    for codigo, nombre in _codigos_matriculados(cuestionario).items():
        filas.setdefault(codigo, {'codigo': codigo, 'nombre': nombre, 'intentos': 0, 'terminados': 0,
                                  'en_curso': 0, 'mejor': None})

    salida = []
    for fila in filas.values():
        mejor = fila['mejor']
        if mejor:
            fila['estado'], fila['color_estado'] = 'Terminado', 'verde'
            fila['nota_5'] = mejor.nota_5
            fila['fecha'] = mejor.fecha_fin or mejor.fecha_inicio
            fila['aprobado'] = mejor.calificacion >= cuestionario.calificacion_aprobacion
            fila['intento_id'] = mejor.pk
        else:
            fila['estado'], fila['color_estado'] = ('En curso', 'ambar') if fila['en_curso'] else ('No presentó', 'gris')
            fila['nota_5'] = fila['fecha'] = fila['aprobado'] = fila['intento_id'] = None
        salida.append(fila)
    salida.sort(key=lambda f: (f['nota_5'] is None, -(f['nota_5'] or 0), f['nombre'].lower()))
    return salida


def resumen_por_estudiante(estudiantes):
    notas = [f['nota_5'] for f in estudiantes if f['nota_5'] is not None]
    aprobados = sum(1 for f in estudiantes if f['aprobado'] is True)
    porcentaje = consultas.porcentaje(aprobados, len(notas))
    return {
        'participantes': len(notas),
        'aprobados': aprobados,
        'reprobados': len(notas) - aprobados,
        'porcentaje_aprobados': porcentaje,
        'detalle_aprobados': f'{porcentaje} % de aprobación' if porcentaje is not None else '',
        'promedio': consultas.redondear(sum(notas) / len(notas)) if notas else None,
        'minima': min(notas) if notas else None,
        'maxima': max(notas) if notas else None,
    }


def distribucion(estudiantes):
    """Cantidad de estudiantes por rango, con las medidas de cada barra."""
    cantidades = [0] * len(RANGOS)
    for fila in estudiantes:
        if fila['nota_5'] is not None:
            cantidades[_rango(fila['nota_5'])] += 1
    tope = max(cantidades) or 1
    alto_util = ALTO - ARRIBA - ABAJO
    paso = (ANCHO - IZQUIERDA) / len(RANGOS)
    barras = []
    for indice, ((desde, hasta), cantidad) in enumerate(zip(RANGOS, cantidades)):
        alto = alto_util * cantidad / tope
        barras.append({
            'etiqueta': f'{desde}–{hasta}', 'cantidad': cantidad,
            'x': f'{IZQUIERDA + indice * paso + paso * 0.15:.1f}', 'ancho': f'{paso * 0.7:.1f}',
            'y': f'{ARRIBA + alto_util - alto:.1f}', 'alto': f'{alto:.1f}',
            'centro': f'{IZQUIERDA + indice * paso + paso / 2:.1f}',
            'aprueba': desde >= 3,
        })
    return {'barras': barras, 'ancho': ANCHO, 'alto': ALTO, 'base': f'{ALTO - ABAJO:.1f}',
            'izquierda': IZQUIERDA, 'tope': tope, 'texto_y': ALTO - ABAJO + 18}


def preguntas(respuestas):
    """Aciertos por pregunta (de la más difícil a la más fácil) y las de
    mayor proporción de respuestas incorrectas (errores + sin responder)."""
    filas = []
    for fila in consultas.preguntas_dificiles(respuestas):
        no_acertadas = fila['registradas'] - fila['aciertos']
        fila['porcentaje_incorrectas'] = consultas.porcentaje(no_acertadas, fila['registradas'])
        filas.append(fila)
    falladas = sorted((f for f in filas if f['registradas'] and f['aciertos'] < f['registradas']),
                      key=lambda f: (-f['porcentaje_incorrectas'], f['pregunta_id']))[:MAS_FALLADAS]
    return filas, falladas


def ejes(respuestas):
    """Desempeño por eje, marcando el de mayor % de aciertos y el más difícil."""
    filas = list(consultas.aciertos_por_eje(respuestas))
    con_dato = [f for f in filas if f['porcentaje'] is not None]
    mejor = max(con_dato, key=lambda f: f['porcentaje'], default=None)
    dificil = min(con_dato, key=lambda f: f['porcentaje'], default=None)
    if mejor is not None and len(con_dato) > 1 and mejor['porcentaje'] != dificil['porcentaje']:
        mejor['es_mejor'] = True
        dificil['es_dificil'] = True
    return filas, (mejor if mejor and mejor.get('es_mejor') else None), (
        dificil if dificil and dificil.get('es_dificil') else None)


def resultados_cuestionario(cuestionario):
    intentos = consultas.intentos_base().filter(cuestionario=cuestionario)
    respuestas = consultas.respuestas_base().filter(intento__cuestionario=cuestionario)
    estudiantes = por_estudiante(cuestionario, intentos)
    lista_preguntas, falladas = preguntas(respuestas)
    lista_ejes, mejor_eje, eje_dificil = ejes(respuestas)
    return {
        'estudiantes': estudiantes,
        'por_estudiante': resumen_por_estudiante(estudiantes),
        'por_intento': consultas.resumen(intentos),
        'distribucion': distribucion(estudiantes),
        'preguntas': lista_preguntas,
        'mas_falladas': falladas,
        'ejes': lista_ejes,
        'mejor_eje': mejor_eje,
        'eje_dificil': eje_dificil,
    }
