"""
python manage.py reparar_tildes [--simular]

El script SQL del Avance 2 se cargó en HeidiSQL con una codificación distinta
de UTF-8 y las tildes y eñes quedaron dañadas, a veces dos veces:
'Lectura crítica' -> 'Lectura crÃ­tica' -> 'Lectura crÃƒÂ­tica'.
Este comando recorre las columnas de texto de las tablas del simulador y las
repara con reparar_texto() (cuestionarios/utils.py). Los textos que ya están
bien no se tocan.

Campos únicos:
- Si una categoría reparada queda con el nombre de otra que ya existe, se
  fusionan: sus preguntas pasan a la existente y la dañada se elimina.
- Después de reparar se recalcula hash_unico de las preguntas que cambiaron
  (enunciado, texto base u opciones). Si una queda igual a otra pregunta, su
  texto se repara pero conserva el hash anterior y se reporta al final.

Todo corre dentro de transaction.atomic(): si algo falla no se guarda nada.
Con --simular se hace exactamente el mismo trabajo y al final se deshace la
transacción, así lo que se muestra es lo que realmente pasaría.

Solo cambia datos, no la estructura de la base.
"""
from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import models, transaction

from cuestionarios.models import (
    Categoria, Cuestionario, Importacion, ImportacionFila, Intento, OpcionRespuesta, Pregunta, RespuestaIntento,
)
from cuestionarios.utils import calcular_hash_pregunta, reparar_texto

# Categoria va aparte porque su nombre es único (ver reparar_categorias)
MODELOS = [Pregunta, OpcionRespuesta, Cuestionario, Importacion, ImportacionFila, Intento, RespuestaIntento]
# hash_unico se recalcula al final; no es texto escrito por una persona
CAMPOS_EXCLUIDOS = {'hash_unico'}
EJEMPLOS_POR_COLUMNA = 3


def campos_de_texto(modelo):
    return [campo.name for campo in modelo._meta.concrete_fields
            if isinstance(campo, (models.CharField, models.TextField)) and campo.name not in CAMPOS_EXCLUIDOS]


def recortar(texto, largo=70):
    texto = str(texto)
    return texto if len(texto) <= largo else texto[:largo - 3] + '...'


class Command(BaseCommand):
    help = 'Repara tildes y eñes dañadas (mojibake) en los textos de la base.'

    def add_arguments(self, parser):
        parser.add_argument('--simular', action='store_true',
                            help='Muestra qué cambiaría, sin guardar nada.')

    def handle(self, *args, **opciones):
        simular = opciones['simular']
        # (tabla, columna) -> [(id, antes, después)]
        self.cambios = defaultdict(list)
        self.fusiones = []
        self.conflictos = []
        self.preguntas_reparadas = set()

        with transaction.atomic():
            self.reparar_categorias()
            for modelo in MODELOS:
                self.reparar_modelo(modelo)
            hashes = self.recalcular_hashes()
            if simular:
                transaction.set_rollback(True)

        self.mostrar_resumen(hashes, simular)

    # ------------------------------------------------------------ reparación

    def anotar(self, modelo, pk, campo, antes, despues):
        self.cambios[(modelo._meta.db_table, campo)].append((pk, antes, despues))

    def reparar_categorias(self):
        campos = campos_de_texto(Categoria)
        for categoria in Categoria.objects.order_by('pk'):
            nuevos = {campo: reparar_texto(getattr(categoria, campo)) for campo in campos}
            nuevos = {campo: valor for campo, valor in nuevos.items() if valor != getattr(categoria, campo)}
            if not nuevos:
                continue

            nombre = nuevos.get('nombre', categoria.nombre)
            # La comparación usa la collation de la columna, igual que el
            # índice único: encuentra justo la categoría que chocaría.
            existente = Categoria.objects.filter(nombre=nombre).exclude(pk=categoria.pk).first()
            if existente:
                movidas = Pregunta.objects.filter(categoria=categoria).update(categoria=existente)
                if not existente.descripcion and nuevos.get('descripcion', categoria.descripcion):
                    Categoria.objects.filter(pk=existente.pk).update(
                        descripcion=nuevos.get('descripcion', categoria.descripcion))
                self.fusiones.append((categoria.pk, categoria.nombre, existente.pk, existente.nombre, movidas))
                categoria.delete()  # ya no tiene preguntas (on_delete=PROTECT)
                continue

            for campo, valor in nuevos.items():
                self.anotar(Categoria, categoria.pk, campo, getattr(categoria, campo), valor)
            Categoria.objects.filter(pk=categoria.pk).update(**nuevos)

    def reparar_modelo(self, modelo):
        campos = campos_de_texto(modelo)
        if not campos:
            return
        for fila in modelo.objects.values('pk', *campos):
            nuevos = {}
            for campo in campos:
                reparado = reparar_texto(fila[campo])
                if reparado != fila[campo]:
                    nuevos[campo] = reparado
                    self.anotar(modelo, fila['pk'], campo, fila[campo], reparado)
            if not nuevos:
                continue
            modelo.objects.filter(pk=fila['pk']).update(**nuevos)
            if modelo is Pregunta:
                self.preguntas_reparadas.add(fila['pk'])
            elif modelo is OpcionRespuesta:
                self.preguntas_reparadas.add(
                    OpcionRespuesta.objects.values_list('pregunta_id', flat=True).get(pk=fila['pk']))

    def recalcular_hashes(self):
        """Mismo cálculo que recalcular_hashes, solo para las preguntas
        reparadas. Devuelve {pk: hash nuevo} de las que sí cambiaron."""
        if not self.preguntas_reparadas:
            return {}
        guardados = dict(Pregunta.objects.values_list('pk', 'hash_unico'))
        calculados = {}
        for pregunta in Pregunta.objects.prefetch_related('opciones'):
            textos = [opcion.texto for opcion in pregunta.opciones.all()]  # ordenadas por letra
            calculados[pregunta.pk] = calcular_hash_pregunta(
                pregunta.tipo, pregunta.texto_base, pregunta.enunciado, textos)

        # hash -> pregunta que lo tiene (o lo tendría con la fórmula actual)
        ocupados = {}
        for pk in guardados:
            if pk not in self.preguntas_reparadas:
                ocupados[guardados[pk]] = pk
                ocupados.setdefault(calculados[pk], pk)

        nuevos = {}
        for pk in sorted(self.preguntas_reparadas):
            valor = calculados[pk]
            otra = ocupados.get(valor)
            if otra is not None and otra != pk:
                # No se borra: queda con su hash anterior y se reporta
                self.conflictos.append((pk, otra))
                ocupados[guardados[pk]] = pk
                continue
            ocupados[valor] = pk
            if valor != guardados[pk]:
                nuevos[pk] = valor

        # Primero un valor temporal único, para que ningún hash nuevo choque
        # con un hash viejo que todavía no se ha cambiado.
        for pk in nuevos:
            Pregunta.objects.filter(pk=pk).update(hash_unico=f'tmp-{pk}')
        for pk, valor in nuevos.items():
            Pregunta.objects.filter(pk=pk).update(hash_unico=valor)
        return nuevos

    # --------------------------------------------------------------- reporte

    def mostrar_resumen(self, hashes, simular):
        escribir = self.stdout.write
        verbo = 'Se repararían' if simular else 'Se repararon'
        escribir(self.style.MIGRATE_HEADING('SIMULACIÓN: no se guardó nada.' if simular
                                            else 'Reparación guardada.'))

        if not self.cambios and not self.fusiones:
            escribir('No se encontraron textos dañados.')
            return

        total = sum(len(lista) for lista in self.cambios.values())
        escribir(f'\n{verbo} {total} textos:')
        for (tabla, campo), lista in sorted(self.cambios.items()):
            escribir(f'  {tabla}.{campo}: {len(lista)}')
            for pk, antes, despues in lista[:EJEMPLOS_POR_COLUMNA]:
                escribir(f'      #{pk}  {recortar(antes)!r}')
                escribir(f'        -> {recortar(despues)!r}')

        if self.fusiones:
            escribir('\nCategorías fusionadas (la dañada se elimina):')
            for pk, nombre, destino_pk, destino, movidas in self.fusiones:
                escribir(f'  #{pk} {nombre!r} -> #{destino_pk} {destino!r} ({movidas} pregunta(s) movidas)')

        escribir(f'\nhash_unico recalculado en {len(hashes)} de {len(self.preguntas_reparadas)} '
                 'pregunta(s) reparada(s).')

        if self.conflictos:
            escribir(self.style.WARNING(
                '\nPreguntas que, ya reparadas, quedan iguales a otra (no se borró nada; '
                'conservan su hash anterior). Decida cuál desactivar o eliminar:'))
            for pk, otra in self.conflictos:
                escribir(self.style.WARNING(f'  #{pk} es igual a #{otra}'))
