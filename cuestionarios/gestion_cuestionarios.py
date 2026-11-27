"""
Reglas de los cuestionarios (M10). Las usan las pantallas y la API.

- disponibilidad(c, ahora)      ¿se puede presentar? y, si no, por qué.
- actualizar_estados(ahora)     PROGRAMADO -> DISPONIBLE al abrir y
                                DISPONIBLE/PROGRAMADO -> CERRADO al cerrar.
- activar / desactivar          cambian el estado con sus validaciones.
- agregar / quitar / mover / reordenar / cambiar_puntaje   preguntas del
                                cuestionario (tabla cuestionario_preguntas).
- iniciar_intento(c, usuario)   valida en Django ANTES de insertar; el trigger
                                trg_intentos_bi de MariaDB es la segunda barrera.
- responder_pregunta / guardar_respuestas / finalizar_intento   presentación
                                del examen (fase 7); la nota la calcula calificacion.py.

Cada regla que no se cumple lanza ReglaCuestionario con un mensaje para el usuario.
No se cambia la estructura de ninguna tabla.
"""
import random
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, OperationalError, transaction
from django.db.models import Count, DecimalField, Max, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from .calificacion import calificar_intento
from .models import Cuestionario, CuestionarioPregunta, Intento, OpcionRespuesta, Pregunta, RespuestaIntento
from .permisos import datos_participante
from .utils import mensaje_error_bd

Estado = Cuestionario.Estado
FORMATO_FECHA = '%d/%m/%Y %H:%M'


class ReglaCuestionario(Exception):
    pass


class ClaveIncorrecta(ReglaCuestionario):
    """Falta la contraseña de la evaluación o no es la correcta."""


def _fecha(valor):
    return valor.strftime(FORMATO_FECHA)


def ahora_colombia():
    # USE_TZ = False: timezone.now() ya es la hora de Colombia, la misma que
    # usa NOW() en los triggers (la conexión fija time_zone = '-05:00').
    return timezone.now().replace(microsecond=0)


# ------------------------------------------------------------ consultas

def con_totales(cuestionarios):
    """Agrega num_preguntas, puntaje_total y num_intentos a un queryset.

    Cada total es una subconsulta: con JOINs a items e intentos a la vez, la
    suma de puntajes se multiplicaría por el número de intentos.
    order_by() quita el orden por defecto, que si no entraría al GROUP BY.
    """
    items = CuestionarioPregunta.objects.filter(cuestionario=OuterRef('pk')).order_by().values('cuestionario')
    intentos = Intento.objects.filter(cuestionario=OuterRef('pk')).order_by().values('cuestionario')
    decimal = DecimalField(max_digits=8, decimal_places=2)
    return cuestionarios.annotate(
        num_preguntas=Coalesce(Subquery(items.annotate(n=Count('id')).values('n')), Value(0)),
        puntaje_total=Coalesce(
            Subquery(items.annotate(t=Sum(Coalesce('puntaje_personalizado', 'pregunta__puntaje'))).values('t'),
                     output_field=decimal),
            Value(Decimal('0.00')), output_field=decimal),
        num_intentos=Coalesce(Subquery(intentos.annotate(n=Count('id')).values('n')), Value(0)),
    )


def puntaje_total(cuestionario):
    total = CuestionarioPregunta.objects.filter(cuestionario=cuestionario).aggregate(
        total=Sum(Coalesce('puntaje_personalizado', 'pregunta__puntaje')))['total']
    return total or Decimal('0.00')


def tiene_intentos(cuestionario):
    return Intento.objects.filter(cuestionario=cuestionario).exists()


# ------------------------------------------------------- disponibilidad

@dataclass
class Disponibilidad:
    puede: bool
    motivo: str = ''

    def __bool__(self):
        return self.puede


def disponibilidad(cuestionario, ahora=None, codigo_participante=None):
    """¿Se puede presentar el cuestionario en `ahora`? Revisa lo mismo que el
    trigger trg_intentos_bi (estado DISPONIBLE, apertura <= ahora < cierre,
    intentos) y además que tenga preguntas. No escribe nada."""
    ahora = ahora or ahora_colombia()
    if cuestionario.estado == Estado.BORRADOR:
        return Disponibilidad(False, 'El cuestionario está en borrador: todavía no se ha activado.')
    if cuestionario.estado == Estado.CERRADO:
        return Disponibilidad(False, 'El cuestionario está cerrado.')
    if cuestionario.estado == Estado.PROGRAMADO:
        if ahora < cuestionario.fecha_apertura:
            return Disponibilidad(False, f'El cuestionario está programado: abre el {_fecha(cuestionario.fecha_apertura)}.')
        return Disponibilidad(False, 'El cuestionario está programado y aún no se ha habilitado.')
    if ahora < cuestionario.fecha_apertura:
        return Disponibilidad(False, f'Todavía no abre: abre el {_fecha(cuestionario.fecha_apertura)}.')
    if ahora >= cuestionario.fecha_cierre:
        return Disponibilidad(False, f'Ya cerró el {_fecha(cuestionario.fecha_cierre)}.')
    if not CuestionarioPregunta.objects.filter(cuestionario=cuestionario).exists():
        return Disponibilidad(False, 'El cuestionario no tiene preguntas.')
    if codigo_participante:
        usados = Intento.objects.filter(cuestionario=cuestionario, codigo_participante=codigo_participante).count()
        if usados >= cuestionario.intentos_permitidos:
            return Disponibilidad(False, f'Ya usó sus {cuestionario.intentos_permitidos} intento(s) permitido(s).')
    return Disponibilidad(True)


def actualizar_estados(ahora=None):
    """Mueve los estados según las fechas. El trigger solo acepta DISPONIBLE,
    así que un cuestionario PROGRAMADO pasa a DISPONIBLE al llegar la apertura.
    BORRADOR y CERRADO no cambian solos. Devuelve cuántos cambió."""
    ahora = ahora or ahora_colombia()
    abiertos = Cuestionario.objects.filter(
        estado=Estado.PROGRAMADO, fecha_apertura__lte=ahora, fecha_cierre__gt=ahora,
    ).update(estado=Estado.DISPONIBLE)
    adelantados = Cuestionario.objects.filter(
        estado=Estado.DISPONIBLE, fecha_apertura__gt=ahora).update(estado=Estado.PROGRAMADO)
    cerrados = Cuestionario.objects.filter(
        estado__in=[Estado.PROGRAMADO, Estado.DISPONIBLE], fecha_cierre__lte=ahora,
    ).update(estado=Estado.CERRADO)
    return abiertos + adelantados + cerrados


# -------------------------------------------------- activar / desactivar

def activar(cuestionario, ahora=None):
    """DISPONIBLE si ya abrió; PROGRAMADO si la apertura es futura. Exige
    preguntas y fechas válidas. Devuelve el estado nuevo."""
    ahora = ahora or ahora_colombia()
    try:
        cuestionario.full_clean()  # R01 a R04 (Cuestionario.clean)
    except ValidationError as error:
        raise ReglaCuestionario('Corrija el cuestionario antes de activarlo: ' + ' '.join(error.messages))
    if not CuestionarioPregunta.objects.filter(cuestionario=cuestionario).exists():
        raise ReglaCuestionario('Agregue al menos una pregunta antes de activar el cuestionario.')
    if cuestionario.fecha_cierre <= ahora:
        raise ReglaCuestionario(f'La fecha de cierre ({_fecha(cuestionario.fecha_cierre)}) ya pasó: '
                                'cámbiela antes de activar el cuestionario.')
    cuestionario.estado = Estado.PROGRAMADO if cuestionario.fecha_apertura > ahora else Estado.DISPONIBLE
    cuestionario.save(update_fields=['estado', 'fecha_actualizacion'])
    return cuestionario.estado


def desactivar(cuestionario, estado=Estado.CERRADO):
    """CERRADO (ya no se presenta) o BORRADOR (vuelve a edición)."""
    if estado not in (Estado.CERRADO, Estado.BORRADOR):
        raise ReglaCuestionario('Al desactivar, el estado debe ser CERRADO o BORRADOR.')
    cuestionario.estado = estado
    cuestionario.save(update_fields=['estado', 'fecha_actualizacion'])
    return estado


# ------------------------------------------------ preguntas del cuestionario

MOTIVO_BLOQUEO = ('El cuestionario ya tiene intentos registrados: no se pueden quitar preguntas ni cambiar '
                  'puntajes, porque cambiaría el cálculo de notas que ya existen. Puede agregar preguntas '
                  'y cambiar el orden.')


def bloqueo_por_intentos(cuestionario):
    """Mensaje si no se pueden quitar preguntas ni cambiar puntajes, o ''."""
    return MOTIVO_BLOQUEO if tiene_intentos(cuestionario) else ''


def preguntas_disponibles(cuestionario, filtros=None):
    """Preguntas ACTIVAS del banco que aún no están en el cuestionario, con
    búsqueda por texto, categoría y tipo."""
    filtros = filtros or {}
    preguntas = (Pregunta.objects.filter(activa=True).exclude(items_cuestionario__cuestionario=cuestionario)
                 .select_related('categoria').order_by('categoria__nombre', 'id'))
    texto = (filtros.get('q') or '').strip()
    if texto:
        preguntas = preguntas.filter(Q(enunciado__icontains=texto) | Q(texto_base__icontains=texto))
    categoria = str(filtros.get('categoria') or '')
    if categoria.isdigit():
        preguntas = preguntas.filter(categoria_id=categoria)
    if filtros.get('tipo') in Pregunta.Tipo.values:
        preguntas = preguntas.filter(tipo=filtros['tipo'])
    return preguntas


def _items(cuestionario):
    # select_for_update: dos ediciones al tiempo no se pisan el orden
    return list(CuestionarioPregunta.objects.select_for_update()
                .filter(cuestionario=cuestionario).order_by('orden'))


def _guardar_orden(items):
    """Deja el orden 1..n sin chocar con el índice único (cuestionario,
    orden): primero todos a valores altos que no existen y luego al final."""
    if not items:
        return
    tope = max(item.orden for item in items) + len(items) + 1
    for posicion, item in enumerate(items):
        CuestionarioPregunta.objects.filter(pk=item.pk).update(orden=tope + posicion)
    for posicion, item in enumerate(items, start=1):
        CuestionarioPregunta.objects.filter(pk=item.pk).update(orden=posicion)
        item.orden = posicion


@transaction.atomic
def agregar(cuestionario, pregunta_ids):
    """Agrega preguntas activas al final, en el orden recibido. Las que ya
    están (R07: no se repiten en un cuestionario) o están inactivas se
    ignoran. Devuelve cuántas agregó."""
    _items(cuestionario)  # bloquea las filas del cuestionario
    ya_estan = set(CuestionarioPregunta.objects.filter(cuestionario=cuestionario).values_list('pregunta_id', flat=True))
    activas = set(Pregunta.objects.filter(pk__in=pregunta_ids, activa=True).values_list('pk', flat=True))
    ultimo = CuestionarioPregunta.objects.filter(cuestionario=cuestionario).aggregate(m=Max('orden'))['m'] or 0
    agregadas = 0
    for pregunta_id in dict.fromkeys(int(p) for p in pregunta_ids):
        if pregunta_id in activas and pregunta_id not in ya_estan:
            ultimo += 1
            CuestionarioPregunta.objects.create(cuestionario=cuestionario, pregunta_id=pregunta_id, orden=ultimo)
            ya_estan.add(pregunta_id)
            agregadas += 1
    return agregadas


@transaction.atomic
def quitar(cuestionario, pregunta_id):
    if tiene_intentos(cuestionario):
        raise ReglaCuestionario(MOTIVO_BLOQUEO)
    items = _items(cuestionario)
    restantes = [item for item in items if item.pregunta_id != int(pregunta_id)]
    if len(restantes) == len(items):
        raise ReglaCuestionario('Esa pregunta no está en el cuestionario.')
    CuestionarioPregunta.objects.filter(cuestionario=cuestionario, pregunta_id=pregunta_id).delete()
    _guardar_orden(restantes)


@transaction.atomic
def mover(cuestionario, pregunta_id, direccion):
    """direccion: 'subir' o 'bajar' (cambia de lugar con la vecina)."""
    items = _items(cuestionario)
    indice = next((i for i, item in enumerate(items) if item.pregunta_id == int(pregunta_id)), None)
    if indice is None:
        raise ReglaCuestionario('Esa pregunta no está en el cuestionario.')
    otro = indice - 1 if direccion == 'subir' else indice + 1
    if 0 <= otro < len(items):
        items[indice], items[otro] = items[otro], items[indice]
        _guardar_orden(items)


@transaction.atomic
def reordenar(cuestionario, pregunta_ids):
    """Orden completo: la lista debe tener exactamente las preguntas del cuestionario."""
    items = _items(cuestionario)
    por_pregunta = {item.pregunta_id: item for item in items}
    pregunta_ids = [int(p) for p in pregunta_ids]
    if sorted(pregunta_ids) != sorted(por_pregunta):
        raise ReglaCuestionario('El orden debe incluir exactamente las preguntas del cuestionario, una vez cada una.')
    _guardar_orden([por_pregunta[p] for p in pregunta_ids])


@transaction.atomic
def cambiar_puntaje(cuestionario, pregunta_id, puntaje):
    """puntaje None o vacío = usar el puntaje de la pregunta en el banco."""
    if tiene_intentos(cuestionario):
        raise ReglaCuestionario(MOTIVO_BLOQUEO)
    if puntaje in ('', None):
        puntaje = None
    else:
        try:
            puntaje = Decimal(str(puntaje).replace(',', '.')).quantize(Decimal('0.01'))
        except InvalidOperation:
            raise ReglaCuestionario(f'"{puntaje}" no es un número.')
        if puntaje <= 0:
            raise ReglaCuestionario('El puntaje personalizado debe ser mayor que cero (o déjelo vacío).')
        if puntaje > Decimal('9999.99'):
            raise ReglaCuestionario('El puntaje personalizado no puede ser mayor que 9999.99.')
    actualizadas = CuestionarioPregunta.objects.filter(
        cuestionario=cuestionario, pregunta_id=pregunta_id).update(puntaje_personalizado=puntaje)
    if not actualizadas:
        raise ReglaCuestionario('Esa pregunta no está en el cuestionario.')


# ------------------------------------------------------- iniciar un intento

MENSAJES_TRIGGER = {
    'R08: el cuestionario no esta en estado DISPONIBLE': 'El cuestionario no está disponible.',
    'R08: el cuestionario no esta abierto en la fecha del intento': 'El cuestionario no está abierto en este momento.',
    'R08: se supero el numero de intentos permitidos del cuestionario': 'Ya usó todos los intentos permitidos.',
}


def traducir_error_intento(error):
    """Mensaje legible para el rechazo del trigger trg_intentos_bi."""
    texto = mensaje_error_bd(error)
    for original, legible in MENSAJES_TRIGGER.items():
        if original in texto:
            return f'{legible} (la base de datos rechazó el intento: {texto})'
    return f'La base de datos rechazó el intento: {texto}'


def iniciar_intento(cuestionario, usuario, ahora=None, clave=None):
    """Crea el intento del usuario y sus filas de respuesta (R09).

    1. Actualiza el estado según las fechas y revisa disponibilidad() en
       Django: fuera de fechas, sin estado DISPONIBLE o sin intentos, no se
       llega a la base.
    2. Si aun así MariaDB lo rechaza (trigger R08), se deshace todo y el
       error se convierte en un mensaje legible.
    """
    ahora = ahora or ahora_colombia()
    with transaction.atomic():
        cuestionario = Cuestionario.objects.select_for_update().get(pk=cuestionario.pk)
        actualizar_estados(ahora)
        cuestionario.refresh_from_db()
        estado = disponibilidad(cuestionario, ahora, codigo_participante=usuario.username)
        if not estado:
            raise ReglaCuestionario(estado.motivo)
        # Configuración propia: curso asignado y contraseña (en el servidor)
        from evaluaciones.acceso import validar_ingreso
        rechazo = validar_ingreso(usuario, cuestionario, clave)
        if rechazo:
            motivo, es_clave = rechazo
            raise (ClaveIncorrecta if es_clave else ReglaCuestionario)(motivo)

        items = list(CuestionarioPregunta.objects.filter(cuestionario=cuestionario)
                     .select_related('pregunta').order_by('orden'))
        usados = Intento.objects.filter(cuestionario=cuestionario, codigo_participante=usuario.username).count()
        try:
            with transaction.atomic():
                # numero_intento y fecha_vencimiento los vuelve a calcular el
                # trigger; se envían iguales para que la regla sea la misma
                # aunque la base no tenga el trigger (base de pruebas).
                intento = Intento.objects.create(
                    cuestionario=cuestionario, fecha_inicio=ahora, numero_intento=usados + 1,
                    fecha_vencimiento=min(ahora + timedelta(minutes=cuestionario.tiempo_limite_minutos),
                                          cuestionario.fecha_cierre),
                    puntaje_total=sum((item.puntaje for item in items), Decimal('0.00')),
                    **datos_participante(usuario))
                orden = list(range(1, len(items) + 1))
                if cuestionario.mezclar_preguntas:
                    random.shuffle(orden)
                RespuestaIntento.objects.bulk_create([
                    RespuestaIntento(intento=intento, pregunta=item.pregunta, orden_presentacion=posicion,
                                     puntaje_posible=item.puntaje)
                    for item, posicion in zip(items, orden)
                ])
        except (OperationalError, IntegrityError, DataError) as error:
            raise ReglaCuestionario(traducir_error_intento(error))
    return intento


def verificar_y_expirar(intento, ahora=None):
    """Revisa si el intento en curso ha vencido por tiempo o por cierre del cuestionario;
    si es así, lo marca como EXPIRADO y lo califica."""
    ahora = ahora or ahora_colombia()
    if intento.estado == Intento.Estado.EN_CURSO:
        if (intento.fecha_vencimiento and ahora >= intento.fecha_vencimiento) or \
           (intento.cuestionario.fecha_cierre and ahora >= intento.cuestionario.fecha_cierre):
            calificar_intento(intento, ahora, forzar_expirado=True)
    return intento


@transaction.atomic
def responder_pregunta(intento, pregunta_id, opcion_id, marcada_revision=None, ahora=None):
    """Registra o actualiza la respuesta a una pregunta del intento."""
    ahora = ahora or ahora_colombia()
    verificar_y_expirar(intento, ahora)
    if intento.estado != Intento.Estado.EN_CURSO:
        raise ReglaCuestionario('No se puede responder: el intento ya finalizó o expiró.')

    respuesta = get_object_or_404_respuesta(intento, pregunta_id)
    if opcion_id in ('', None, 'None', 0, '0'):
        respuesta.opcion = None
    else:
        opcion = OpcionRespuesta.objects.filter(pk=opcion_id, pregunta_id=pregunta_id).first()
        if not opcion:
            raise ReglaCuestionario('La opción seleccionada no pertenece a la pregunta.')
        respuesta.opcion = opcion

    if marcada_revision is not None:
        respuesta.marcada_revision = bool(marcada_revision)

    respuesta.fecha_respuesta = ahora
    respuesta.save(update_fields=['opcion', 'marcada_revision', 'fecha_respuesta'])
    return respuesta


def get_object_or_404_respuesta(intento, pregunta_id):
    try:
        return intento.respuestas.get(pregunta_id=pregunta_id)
    except RespuestaIntento.DoesNotExist:
        raise ReglaCuestionario('La pregunta no pertenece a este intento.')


@transaction.atomic
def finalizar_intento(intento, ahora=None):
    """Finaliza el intento, lo califica y registra la nota final.

    Idempotente: la fila del intento se bloquea (select_for_update) dentro de
    una transacción; si llegan dos "Finalizar" al tiempo (doble clic), el
    segundo espera, ve que ya no está EN_CURSO y devuelve la misma entrega sin
    volver a calificar. intento.ya_entregado dice si ya estaba terminado."""
    ahora = ahora or ahora_colombia()
    with transaction.atomic():
        bloqueado = Intento.objects.select_for_update().select_related('cuestionario').get(pk=intento.pk)
        ya_entregado = bloqueado.estado != Intento.Estado.EN_CURSO
        if not ya_entregado:
            verificar_y_expirar(bloqueado, ahora)
            if bloqueado.estado == Intento.Estado.EN_CURSO:
                calificar_intento(bloqueado, ahora)
    intento.refresh_from_db()
    intento.ya_entregado = ya_entregado
    return intento


def opciones_en_orden(intento, pregunta):
    """Opciones de la pregunta en el orden en que las ve el estudiante. Si el
    cuestionario mezcla respuestas, el orden depende del intento y la
    pregunta, así no cambia al recargar la página. Lo usan la pantalla del
    examen y la API."""
    opciones = list(pregunta.opciones.all())
    if intento.cuestionario.mezclar_respuestas:
        random.Random(intento.pk * 1000 + pregunta.pk).shuffle(opciones)
    return opciones


def segundos_restantes(intento, ahora=None):
    """Segundos que le quedan al intento (0 si ya venció)."""
    ahora = ahora or ahora_colombia()
    if not intento.fecha_vencimiento:
        return 0
    return max(int((intento.fecha_vencimiento - ahora).total_seconds()), 0)


@transaction.atomic
def guardar_respuestas(intento, datos, ahora=None):
    """Guarda las respuestas del formulario del examen.

    datos: QueryDict con respuesta_<pregunta_id> = id de la opción (o vacío)
    y revision_<pregunta_id> = 'on' si está marcada para revisión. Solo se
    tocan las preguntas del intento. Devuelve cuántas respuestas guardó.
    """
    ahora = ahora or ahora_colombia()
    verificar_y_expirar(intento, ahora)
    if intento.estado != Intento.Estado.EN_CURSO:
        raise ReglaCuestionario('No se puede responder: el intento ya finalizó o expiró.')
    guardadas = 0
    for respuesta in intento.respuestas.all():
        clave = f'respuesta_{respuesta.pregunta_id}'
        if clave in datos:
            valor = str(datos.get(clave) or '')
            opcion_id = int(valor) if valor.isdigit() else None
        else:
            opcion_id = respuesta.opcion_id  # sin radio marcado: se conserva
        marcada = f'revision_{respuesta.pregunta_id}' in datos
        if opcion_id == respuesta.opcion_id and marcada == respuesta.marcada_revision:
            continue
        responder_pregunta(intento, respuesta.pregunta_id, opcion_id, marcada, ahora)
        guardadas += 1
    return guardadas
