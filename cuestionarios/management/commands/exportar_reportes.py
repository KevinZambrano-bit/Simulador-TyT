"""
python manage.py exportar_reportes [--tipo A|B|C] [--anio 2026] [--periodo 2026-2]
                                   [--curso "Sexto A"] [--eje "Inglés"] [--estudiante EST-3002]
                                   [--salida reportes_demo]

Genera los Excel de los reportes A, B y C en una carpeta, con la MISMA
función de exportación que el botón "Exportar a Excel" (reportes/excel.py)
y la misma validación de filtros (reportes/filtros.leer_filtros). Sirve para
dejar evidencias sin abrir el navegador. Sin --tipo genera los tres.

Período, curso y eje se dan por nombre (como se ven en pantalla); el comando
los convierte en los ids que usa la pantalla. Lo incompatible se descarta con
el mismo aviso que en la web.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from academico.models import Curso, PeriodoAcademico
from cuestionarios.models import Categoria
from cuestionarios.reportes.excel import REPORTES, exportar
from cuestionarios.reportes.filtros import leer_filtros


class Command(BaseCommand):
    help = 'Genera los Excel de los reportes A, B y C con los filtros indicados.'

    def add_arguments(self, parser):
        parser.add_argument('--tipo', choices=sorted(REPORTES) + [t.lower() for t in REPORTES], action='append',
                            help='A, B o C (se puede repetir). Sin --tipo: los tres.')
        parser.add_argument('--anio')
        parser.add_argument('--periodo', help='Nombre del período, ej. 2026-2')
        parser.add_argument('--curso', help='Nombre del curso, ej. "Sexto A" (dentro del período si se indica)')
        parser.add_argument('--eje', help='Nombre del eje temático (categoría)')
        parser.add_argument('--estudiante', help='Código del estudiante, ej. EST-3002')
        parser.add_argument('--q', help='Texto para buscar estudiante por nombre, apellido o código')
        parser.add_argument('--salida', default='reportes_demo', help='Carpeta de salida (relativa al proyecto)')

    def handle(self, *args, **opciones):
        datos = {
            'anio': opciones['anio'] or '',
            'estudiante': opciones['estudiante'] or '',
            'q': opciones.get('q') or '',
        }
        periodo = None
        if opciones['periodo']:
            periodo = PeriodoAcademico.objects.filter(nombre__iexact=opciones['periodo']).first()
            if periodo is None:
                raise CommandError(f'No existe el período {opciones["periodo"]}.')
            datos['periodo'] = periodo.pk
        if opciones['curso']:
            cursos = Curso.objects.filter(nombre__iexact=opciones['curso'])
            if periodo:
                cursos = cursos.filter(periodo=periodo)
            if cursos.count() != 1:
                raise CommandError(f'El curso "{opciones["curso"]}" no existe o está en varios períodos: '
                                   'indique también --periodo.')
            datos['curso'] = cursos.get().pk
        if opciones['eje']:
            eje = Categoria.objects.filter(nombre__iexact=opciones['eje']).first()
            if eje is None:
                raise CommandError(f'No existe el eje temático {opciones["eje"]}.')
            datos['eje'] = eje.pk

        filtros = leer_filtros(datos)
        for aviso in filtros.avisos:
            self.stdout.write(self.style.WARNING(aviso))

        carpeta = Path(opciones['salida'])
        if not carpeta.is_absolute():
            carpeta = Path(settings.BASE_DIR) / carpeta
        carpeta.mkdir(parents=True, exist_ok=True)
        for tipo in sorted({t.upper() for t in opciones['tipo'] or REPORTES}):
            contenido, nombre = exportar(tipo, filtros)
            ruta = carpeta / nombre
            ruta.write_bytes(contenido)
            self.stdout.write(self.style.SUCCESS(f'Reporte {tipo}: {ruta}'))
        self.stdout.write(f'Filtros aplicados: {filtros.descripcion()}')
