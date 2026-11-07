"""
Consulta base de los reportes. La pantalla de consultas y los Excel usan
SOLO estas funciones, así muestran exactamente los mismos números.

Cómo se une un intento con los filtros (no hay llaves foráneas: las 9
tablas del simulador no se cambian):

    intentos.codigo_participante = auth_user.username
        -> matriculas (del estudiante)
        -> cursos
        -> periodos_academicos   el período cuyo rango [fecha_inicio, fecha_fin]
                                 contiene la FECHA de intentos.fecha_inicio

    Eje temático: respuestas_intento -> preguntas -> categorias

Como los períodos no se traslapan y un estudiante tiene una sola matrícula
por período, cada intento queda como máximo en un curso. Si el intento no
cae en ningún período, o el estudiante no estaba matriculado, curso y
período quedan en NULL (el intento sigue existiendo, solo sin esos filtros).

REGLAS DE LOS REPORTES (únicamente aquí):
- Escala 0,0 a 5,0: nota_5 = calificacion / calificacion_maxima x 5, con dos
  decimales. Cada cuestionario puede tener otra nota máxima; así todos se
  comparan en la misma escala.
- Aprobado = el campo intentos.aprobado, que calificacion.py calcula con la
  nota de aprobación de cada cuestionario (no se recalcula con nota_5).
- Terminados = FINALIZADO y EXPIRADO. Los EN_CURSO no tienen nota todavía:
  no entran en promedios ni en porcentajes (sí se pueden listar).
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import (
    Avg, Case, Count, DecimalField, ExpressionWrapper, F, Max, Min, OuterRef, Q, Subquery, Value, When,
)
from django.db.models.functions import Cast, Coalesce, Round, TruncDate

from academico.models import Matricula
from cuestionarios.models import Intento, RespuestaIntento

ESCALA = Decimal('5')
ESTADOS_TERMINADOS = (Intento.Estado.FINALIZADO, Intento.Estado.EXPIRADO)

DECIMAL_NOTA = DecimalField(max_digits=6, decimal_places=2)
PORCENTAJE = DecimalField(max_digits=5, decimal_places=1)


# ------------------------------------------------------------------ regla

def nota_5(calificacion, calificacion_maxima):
    """La regla en Python (para comprobar la de la base y para usos sueltos)."""
    if calificacion is None or not calificacion_maxima:
        return None
    valor = Decimal(calificacion) / Decimal(calificacion_maxima) * ESCALA
    return valor.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _expresion_nota_5(prefijo=''):
    """La misma regla como expresión SQL. prefijo='intento__' desde respuestas."""
    calificacion = Cast(F(f'{prefijo}calificacion'), DecimalField(max_digits=12, decimal_places=6))
    maxima = F(f'{prefijo}cuestionario__calificacion_maxima')
    return Round(ExpressionWrapper(calificacion * Value(ESCALA) / maxima, output_field=DECIMAL_NOTA), 2,
                 output_field=DECIMAL_NOTA)


def terminados(intentos):
    """Solo los intentos que cuentan para promedios y porcentajes."""
    return intentos.filter(estado__in=ESTADOS_TERMINADOS)


# -------------------------------------------------------------- matrícula

def _matricula(codigo, fecha):
    """Matrícula del estudiante `codigo` en el período que contiene `fecha`
    (ambos son referencias a la fila externa)."""
    return (Matricula.objects
            .filter(estudiante__username=codigo, periodo__fecha_inicio__lte=fecha, periodo__fecha_fin__gte=fecha)
            .order_by('pk'))


def _anotar_matricula(consulta, codigo, fecha):
    matricula = _matricula(OuterRef(codigo), OuterRef(fecha))

    def dato(campo):
        return Subquery(matricula.values(campo)[:1])

    return consulta.annotate(
        matricula_id=dato('pk'),
        curso_id=dato('curso_id'),
        curso_nombre=dato('curso__nombre'),
        periodo_id=dato('periodo_id'),
        periodo_nombre=dato('periodo__nombre'),
        anio=dato('periodo__anio'),
    )


# ---------------------------------------------------------- consultas base

def intentos_base():
    """Todos los intentos con: fecha_intento, matricula_id, curso_id,
    curso_nombre, periodo_id, periodo_nombre, anio y nota_5 (None si aún no
    tiene calificación). Trae el cuestionario en el mismo SELECT."""
    consulta = Intento.objects.select_related('cuestionario').annotate(fecha_intento=TruncDate('fecha_inicio'))
    consulta = _anotar_matricula(consulta, 'codigo_participante', 'fecha_intento')
    return consulta.annotate(nota_5=_expresion_nota_5())


def respuestas_base():
    """Respuestas con el eje temático (eje_id, eje_nombre = la categoría de la
    pregunta) y los mismos datos de período y curso de su intento."""
    consulta = (RespuestaIntento.objects.select_related('intento__cuestionario', 'pregunta__categoria')
                .annotate(fecha_intento=TruncDate('intento__fecha_inicio'),
                          eje_id=F('pregunta__categoria_id'), eje_nombre=F('pregunta__categoria__nombre')))
    consulta = _anotar_matricula(consulta, 'intento__codigo_participante', 'fecha_intento')
    return consulta.annotate(nota_5=_expresion_nota_5('intento__'))


def filtrar(consulta, filtros, prefijo=''):
    """Filtros comunes. `filtros` es un dict (o request.GET) con anio,
    periodo, curso, cuestionario, estudiante (código) y eje. prefijo='intento__'
    para respuestas_base()."""
    def valor(clave):
        dato = filtros.get(clave)
        return str(dato).strip() if dato not in (None, '') else ''

    if valor('anio').isdigit():
        consulta = consulta.filter(anio=int(valor('anio')))
    if valor('periodo').isdigit():
        consulta = consulta.filter(periodo_id=int(valor('periodo')))
    if valor('curso').isdigit():
        consulta = consulta.filter(curso_id=int(valor('curso')))
    if valor('cuestionario').isdigit():
        consulta = consulta.filter(**{f'{prefijo}cuestionario_id': int(valor('cuestionario'))})
    if valor('estudiante'):
        consulta = consulta.filter(**{f'{prefijo}codigo_participante__iexact': valor('estudiante')})
    elif valor('q'):
        q_texto = valor('q')
        consulta = consulta.filter(
            Q(**{f'{prefijo}nombre_participante__icontains': q_texto}) |
            Q(**{f'{prefijo}codigo_participante__icontains': q_texto})
        )
    if valor('eje').isdigit() and prefijo:
        consulta = consulta.filter(eje_id=int(valor('eje')))
    return consulta


def redondear(valor, paso='0.01'):
    """Decimal con dos decimales (redondeo a la mitad hacia arriba); None se queda None."""
    return None if valor is None else Decimal(valor).quantize(Decimal(paso), ROUND_HALF_UP)


def porcentaje(parte, total):
    """parte / total x 100 con un decimal; None si no hay total."""
    return (Decimal(parte) * 100 / total).quantize(Decimal('0.1'), ROUND_HALF_UP) if total else None


def resumen(intentos):
    """Indicadores de un queryset de intentos_base(). Solo los terminados
    entran en estudiantes, promedio, mínimo, máximo y % de aprobación; los
    EN_CURSO se cuentan aparte.

    estudiantes = personas distintas (por código); intentos = presentaciones.
    Un estudiante con 2 intentos suma 1 estudiante y 2 intentos.
    """
    terminado = Q(estado__in=ESTADOS_TERMINADOS)
    datos = intentos.aggregate(
        total=Count('pk'),
        en_curso=Count('pk', filter=Q(estado=Intento.Estado.EN_CURSO)),
        terminados=Count('pk', filter=terminado),
        estudiantes=Count('codigo_participante', filter=terminado, distinct=True),
        aprobados=Count('pk', filter=terminado & Q(aprobado=True)),
        promedio_nota_5=Avg('nota_5', filter=terminado),
        minimo_nota_5=Min('nota_5', filter=terminado),
        maximo_nota_5=Max('nota_5', filter=terminado),
    )
    for clave in ('promedio_nota_5', 'minimo_nota_5', 'maximo_nota_5'):
        datos[clave] = redondear(datos[clave])
    datos['porcentaje_aprobados'] = porcentaje(datos['aprobados'], datos['terminados'])
    return datos


# ------------------------------------------------------- respuestas por eje
# Definiciones (las mismas en la pantalla y en los Excel):
#   registradas  = filas de respuestas_intento (una por pregunta presentada)
#   respondidas  = con opción marcada
#   aciertos     = es_correcta = 1
#   errores      = respondidas que no son correctas
#   sin_responder= sin opción (cuentan como no acertadas)
#   % aciertos   = aciertos / registradas x 100
# No existe "nota por eje": la nota es del intento completo.

def _conteos_respuestas():
    return {
        'registradas': Count('pk'),
        'respondidas': Count('pk', filter=Q(opcion__isnull=False)),
        'aciertos': Count('pk', filter=Q(es_correcta=True)),
        'errores': Count('pk', filter=Q(opcion__isnull=False) & ~Q(es_correcta=True)),
        'sin_responder': Count('pk', filter=Q(opcion__isnull=True)),
    }


def _porcentaje_aciertos():
    return Case(
        When(registradas=0, then=Value(None)),
        default=Round(ExpressionWrapper(F('aciertos') * Value(Decimal('100')) / F('registradas'),
                                        output_field=PORCENTAJE), 1, output_field=PORCENTAJE),
        output_field=PORCENTAJE)


def respuestas_terminadas(respuestas):
    return respuestas.filter(intento__estado__in=ESTADOS_TERMINADOS)


def indicadores_eje(respuestas):
    """Indicadores cuando hay un eje elegido: salen de las respuestas de ese
    eje (de intentos terminados), no de la nota del intento."""
    respuestas = respuestas_terminadas(respuestas)
    datos = respuestas.aggregate(
        estudiantes=Count('intento__codigo_participante', distinct=True),
        intentos=Count('intento', distinct=True), **_conteos_respuestas())
    datos['porcentaje'] = porcentaje(datos['aciertos'], datos['registradas'])
    return datos


def aciertos_por_eje(respuestas):
    """Consulta 4. Desempeño por eje temático (solo intentos terminados)."""
    return (respuestas_terminadas(respuestas).values('eje_id', 'eje_nombre')
            .annotate(**_conteos_respuestas()).annotate(porcentaje=_porcentaje_aciertos())
            .order_by('eje_nombre'))


def aciertos_por_eje_detalle(respuestas):
    """Reporte B: desempeño por año, período, curso y eje."""
    return (respuestas_terminadas(respuestas)
            .values('anio', 'periodo_nombre', 'curso_nombre', 'eje_id', 'eje_nombre')
            .annotate(**_conteos_respuestas()).annotate(porcentaje=_porcentaje_aciertos())
            .order_by(F('anio').asc(nulls_last=True), F('periodo_nombre').asc(nulls_last=True),
                      F('curso_nombre').asc(nulls_last=True), 'eje_nombre'))


def preguntas_dificiles(respuestas):
    """Consulta 7. Preguntas con menor % de acierto primero (intentos terminados)."""
    return (respuestas_terminadas(respuestas)
            .values('pregunta_id', 'pregunta__enunciado', 'eje_nombre')
            .annotate(**_conteos_respuestas()).annotate(porcentaje=_porcentaje_aciertos())
            .order_by('porcentaje', '-registradas', 'pregunta_id'))


# ---------------------------------------------------------- por intentos

ORDENES = {
    'nombre': 'Nombre del estudiante',
    'fecha': 'Fecha (más reciente primero)',
    'calificacion': 'Calificación (mayor a menor)',
}


def _agregados_nota():
    return {
        'estudiantes': Count('codigo_participante', distinct=True),
        'intentos': Count('pk'),
        'aprobados': Count('pk', filter=Q(aprobado=True)),
        'promedio': Avg('nota_5'),
        'minimo': Min('nota_5'),
        'maximo': Max('nota_5'),
    }


def _completar(filas):
    """Redondea promedios y agrega el % de aprobación a cada fila."""
    filas = list(filas)
    for fila in filas:
        fila['promedio'] = redondear(fila.get('promedio'))
        fila['porcentaje_aprobados'] = porcentaje(fila['aprobados'], fila['intentos'])
    return filas


def consolidado(intentos, orden='fecha'):
    """Consulta 1. Un intento por fila (incluye EN_CURSO, con su estado; no
    tienen nota)."""
    if orden == 'nombre':
        criterio = ['nombre_participante', 'codigo_participante', 'fecha_inicio', 'pk']
    elif orden == 'calificacion':
        criterio = [F('nota_5').desc(nulls_last=True), '-fecha_inicio', 'pk']
    else:
        criterio = ['-fecha_inicio', 'pk']
    return intentos.order_by(*criterio)


def por_periodo(intentos):
    """Consulta 2. Resultados por año y período (intentos terminados)."""
    return _completar(terminados(intentos).values('anio', 'periodo_id', 'periodo_nombre')
                      .annotate(**_agregados_nota())
                      .order_by(F('anio').asc(nulls_last=True), F('periodo_nombre').asc(nulls_last=True)))


def por_curso(intentos):
    """Consulta 3. Resultados por curso (intentos terminados)."""
    return _completar(terminados(intentos).values('anio', 'periodo_nombre', 'curso_id', 'curso_nombre')
                      .annotate(**_agregados_nota())
                      .order_by(F('anio').asc(nulls_last=True), F('periodo_nombre').asc(nulls_last=True),
                                F('curso_nombre').asc(nulls_last=True)))


def por_estudiante(intentos, orden='nombre'):
    """Consulta 5. Calificaciones por estudiante (intentos terminados)."""
    criterio = {'calificacion': [F('promedio').desc(nulls_last=True), 'nombre'],
                'fecha': ['-ultimo', 'nombre']}.get(orden, ['nombre', 'codigo_participante'])
    return (terminados(intentos).values('codigo_participante')
            .annotate(nombre=Max('nombre_participante'), ultimo=Max('fecha_inicio'), **_agregados_nota())
            .order_by(*criterio))


def con_conteo_respuestas(intentos):
    """Agrega preguntas, respondidas, aciertos y errores a cada intento
    (subconsultas: no multiplica filas ni agrupa)."""
    respuestas = RespuestaIntento.objects.filter(intento=OuterRef('pk')).order_by().values('intento')

    def contar(condicion=Q()):
        return Coalesce(Subquery(respuestas.filter(condicion).annotate(n=Count('pk')).values('n')), Value(0))

    return intentos.annotate(
        preguntas=contar(), respondidas=contar(Q(opcion__isnull=False)),
        aciertos=contar(Q(es_correcta=True)),
        errores=contar(Q(opcion__isnull=False) & ~Q(es_correcta=True)),
    )


def historial(intentos):
    """Consulta 6. Intentos en orden cronológico, con sus conteos."""
    return con_conteo_respuestas(intentos).order_by('codigo_participante', 'fecha_inicio', 'pk')
