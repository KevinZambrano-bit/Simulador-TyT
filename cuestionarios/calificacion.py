"""
Módulo de calificación automática de intentos del Simulador Saber TyT.
Contiene funciones puras y comentadas para evaluar las respuestas de un intento,
calcular la nota final y determinar si el estudiante aprobó.
"""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from .models import Intento


@transaction.atomic
def calificar_intento(intento, ahora=None, forzar_expirado=False):
    """
    Calcula la calificación de un intento basándose en las respuestas registradas.
    - Compara cada opción marcada con es_correcta.
    - Asigna puntaje_obtenido por respuesta.
    - Calcula la nota final escalada a la calificación máxima del cuestionario.
    - Determina si aprobó según la calificación de aprobación.
    - Cambia el estado a FINALIZADO (o EXPIRADO si forzar_expirado es True o venció).
    """
    if intento.estado in (Intento.Estado.FINALIZADO, Intento.Estado.EXPIRADO):
        return intento

    ahora = ahora or timezone.now().replace(microsecond=0)
    cuestionario = intento.cuestionario

    # Verificar si expiró por tiempo o cierre de cuestionario
    vencido = (
        forzar_expirado
        or (intento.fecha_vencimiento and ahora >= intento.fecha_vencimiento)
        or (cuestionario.fecha_cierre and ahora >= cuestionario.fecha_cierre)
    )

    respuestas = intento.respuestas.select_related('pregunta', 'opcion').all()
    puntaje_obtenido_total = Decimal('0.00')

    for respuesta in respuestas:
        opcion = respuesta.opcion
        if opcion and opcion.es_correcta:
            respuesta.es_correcta = True
            respuesta.puntaje_obtenido = respuesta.puntaje_posible
        else:
            respuesta.es_correcta = False
            respuesta.puntaje_obtenido = Decimal('0.00')
        respuesta.save(update_fields=['es_correcta', 'puntaje_obtenido'])
        puntaje_obtenido_total += respuesta.puntaje_obtenido

    # Calcular calificación final
    puntaje_total = intento.puntaje_total or Decimal('0.00')
    if puntaje_total > 0:
        calificacion = (puntaje_obtenido_total / puntaje_total) * cuestionario.calificacion_maxima
        calificacion = calificacion.quantize(Decimal('0.01'))
    else:
        calificacion = Decimal('0.00')

    aprobado = calificacion >= cuestionario.calificacion_aprobacion

    intento.puntaje_obtenido = puntaje_obtenido_total
    intento.calificacion = calificacion
    intento.aprobado = aprobado
    intento.fecha_fin = ahora

    # Calcular duración en segundos
    if intento.fecha_inicio:
        duracion = int((ahora - intento.fecha_inicio).total_seconds())
        intento.duracion_segundos = max(duracion, 0)

    intento.estado = Intento.Estado.EXPIRADO if vencido else Intento.Estado.FINALIZADO
    intento.save(update_fields=[
        'puntaje_obtenido', 'calificacion', 'aprobado', 'fecha_fin',
        'duracion_segundos', 'estado'
    ])
    return intento
