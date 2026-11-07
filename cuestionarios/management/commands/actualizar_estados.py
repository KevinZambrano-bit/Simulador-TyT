"""
python manage.py actualizar_estados

Cambia el estado de los cuestionarios según sus fechas (hora de Colombia):
PROGRAMADO -> DISPONIBLE al llegar la apertura y DISPONIBLE/PROGRAMADO ->
CERRADO al pasar el cierre. Las pantallas y la API ya lo hacen al
consultar; este comando sirve para dejarlo en una tarea programada.
"""
from django.core.management.base import BaseCommand

from cuestionarios.gestion_cuestionarios import actualizar_estados


class Command(BaseCommand):
    help = 'Actualiza el estado de los cuestionarios según sus fechas de apertura y cierre.'

    def handle(self, *args, **opciones):
        cambiados = actualizar_estados()
        self.stdout.write(self.style.SUCCESS(f'{cambiados} cuestionario(s) cambiaron de estado.'))
