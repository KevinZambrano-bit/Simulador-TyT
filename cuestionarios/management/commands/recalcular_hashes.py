"""
python manage.py recalcular_hashes [--simular]

Las preguntas de prueba del Avance 2 se insertaron con un hash_unico
calculado en el script SQL con otra fórmula. Este comando lo recalcula con
calcular_hash_pregunta() (cuestionarios/utils.py) para que la búsqueda de
duplicados también encuentre esas preguntas.

Solo cambia datos (la columna hash_unico), no la estructura de la base.
Hay que correrlo de nuevo cada vez que se vuelva a cargar el script de datos.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cuestionarios.models import Pregunta
from cuestionarios.utils import calcular_hash_pregunta


class Command(BaseCommand):
    help = 'Recalcula hash_unico de todas las preguntas con la fórmula de la aplicación.'

    def add_arguments(self, parser):
        parser.add_argument('--simular', action='store_true',
                            help='Muestra qué cambiaría, sin guardar nada.')

    def handle(self, *args, **opciones):
        nuevos = {}
        for pregunta in Pregunta.objects.prefetch_related('opciones'):
            textos = [opcion.texto for opcion in pregunta.opciones.all()]  # ordenadas por letra
            nuevos[pregunta.pk] = calcular_hash_pregunta(
                pregunta.tipo, pregunta.texto_base, pregunta.enunciado, textos)

        # Si dos preguntas quedan con el mismo hash, son duplicadas
        vistos = {}
        for pk, valor in nuevos.items():
            if valor in vistos:
                raise CommandError(f'Las preguntas #{vistos[valor]} y #{pk} son iguales. '
                                   'Desactive o corrija una antes de recalcular.')
            vistos[valor] = pk

        actuales = dict(Pregunta.objects.values_list('pk', 'hash_unico'))
        cambios = {pk: valor for pk, valor in nuevos.items() if actuales[pk] != valor}
        if opciones['simular']:
            self.stdout.write(f'Se actualizarían {len(cambios)} de {len(nuevos)} preguntas.')
            return

        with transaction.atomic():
            # Primero un valor temporal único, para que ningún hash nuevo
            # choque con un hash viejo que todavía no se ha cambiado.
            for pk in cambios:
                Pregunta.objects.filter(pk=pk).update(hash_unico=f'tmp-{pk}')
            for pk, valor in cambios.items():
                Pregunta.objects.filter(pk=pk).update(hash_unico=valor)
        self.stdout.write(self.style.SUCCESS(
            f'Hash recalculado en {len(cambios)} de {len(nuevos)} preguntas.'))
