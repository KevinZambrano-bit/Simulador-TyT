"""
python manage.py preparar_demo_e2e [--limpiar] [--excel]

Cuentas para la prueba de extremo a extremo (docs/GUION_PRUEBA_E2E.md):

- DOC-DEMO con el rol "Docente Evaluador" (lo crea crear_roles --demo).
- EST-E2E-1 a EST-E2E-4 con el rol Estudiante, matriculados en el curso
  "Grupo E2E" del período académico que contiene la fecha de hoy.
- Contraseñas desde .env: DEMO_CLAVE_E2E_DOCENTE y DEMO_CLAVE_E2E_ESTUDIANTE.
- NO crea la evaluación: se crea en vivo durante la prueba.
- Con --excel escribe además excel/plantilla_e2e_correcta.xlsx y
  excel/plantilla_e2e_con_errores.xlsx.

MARCAS (lo único que --limpiar borra):
- Usuarios del grupo de Django "Datos demo E2E" (sus matrículas se borran con ellos).
- El curso "Grupo E2E" si quedó sin matrículas.
Los cuestionarios que DOC-DEMO cree en vivo NO se borran (no tienen marca):
quedan como evidencia de la prueba y solo los ve el administrador.

Es independiente de cargar_datos_reportes: no toca DOC-014, DOC-090 ni el
grupo "Datos demo". No cambia el rol de ningún usuario existente ni los
permisos de ningún rol.
"""
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academico.models import Curso, Matricula, PeriodoAcademico
from cuestionarios import demo_e2e
from cuestionarios.funcionalidades import ESTUDIANTE, ROL_DEMO
from cuestionarios.gestion_cuestionarios import ahora_colombia
from cuestionarios.permisos import asignar_rol
from evaluaciones.models import ConfiguracionCuestionario

GRUPO_E2E = 'Datos demo E2E'
CURSO_E2E = 'Grupo E2E'
CLAVE_DOCENTE = 'DEMO_CLAVE_E2E_DOCENTE'
CLAVE_ESTUDIANTE = 'DEMO_CLAVE_E2E_ESTUDIANTE'
FUNCIONALIDAD_IMPORTAR = 'importar_preguntas'


def _clave(variable):
    valor = os.getenv(variable)
    if not valor:
        raise CommandError(f'Falta {variable} en .env (ver .env.example).')
    return valor


class Command(BaseCommand):
    help = 'Prepara (o con --limpiar borra) las cuentas de la prueba de extremo a extremo.'

    def add_arguments(self, parser):
        parser.add_argument('--limpiar', action='store_true', help='Borra SOLO lo marcado por este comando.')
        parser.add_argument('--excel', action='store_true', help='Escribe también los dos Excel de la prueba.')

    def handle(self, *args, **opciones):
        if opciones['limpiar']:
            self.limpiar()
            return
        clave_docente, clave_estudiante = _clave(CLAVE_DOCENTE), _clave(CLAVE_ESTUDIANTE)
        rol_docente = Group.objects.filter(name=ROL_DEMO['nombre'], rol_sistema__isnull=False).first()
        rol_estudiante = Group.objects.filter(name=ESTUDIANTE, rol_sistema__isnull=False).first()
        if rol_docente is None or rol_estudiante is None:
            raise CommandError(f'Faltan los roles "{ROL_DEMO["nombre"]}" y "{ESTUDIANTE}": ejecute primero '
                               'python manage.py crear_roles --demo.')
        hoy = ahora_colombia().date()
        periodo = (PeriodoAcademico.objects.filter(fecha_inicio__lte=hoy, fecha_fin__gte=hoy)
                   .order_by('fecha_inicio').first())
        if periodo is None:
            raise CommandError(f'No hay un período académico que contenga hoy ({hoy:%d/%m/%Y}). Créelo en '
                               '"Períodos y cursos" (o ejecute cargar_datos_reportes) y vuelva a intentarlo.')

        with transaction.atomic():
            grupo, _ = Group.objects.get_or_create(name=GRUPO_E2E)
            docente = self.cuenta(demo_e2e.DOCENTE, clave_docente, rol_docente, grupo)
            curso, _ = Curso.objects.get_or_create(periodo=periodo, nombre=CURSO_E2E)
            estudiantes = []
            for codigo, nombres, apellidos, _ in demo_e2e.ESTUDIANTES:
                estudiante = self.cuenta((codigo, nombres, apellidos), clave_estudiante, rol_estudiante, grupo)
                matricula = Matricula.objects.filter(estudiante=estudiante, periodo=periodo).first()
                if matricula is None:
                    matricula = Matricula(curso=curso, estudiante=estudiante, fecha=hoy)
                    matricula.full_clean()
                    matricula.save()
                elif matricula.curso_id != curso.pk:
                    raise CommandError(f'{codigo} ya está matriculado en otro curso de {periodo}.')
                estudiantes.append(estudiante)

        if opciones['excel']:
            rutas = demo_e2e.guardar_excel(Path(settings.BASE_DIR) / 'excel')
            for ruta in rutas.values():
                self.stdout.write(f'Excel: {ruta}')
        self.imprimir(docente, rol_docente, estudiantes, curso, clave_docente, clave_estudiante)

    def cuenta(self, datos, clave, rol, grupo):
        """Crea o reutiliza una cuenta MARCADA. Una cuenta con el mismo código
        sin la marca es real: no se toca."""
        codigo, nombres, apellidos = datos
        usuario = User.objects.filter(username__iexact=codigo).first()
        if usuario and not usuario.groups.filter(pk=grupo.pk).exists():
            raise CommandError(f'Ya existe un usuario real {codigo} (no está en el grupo "{GRUPO_E2E}"): '
                               'el comando no lo toca.')
        if usuario is None:
            usuario = User(username=codigo, first_name=nombres, last_name=apellidos, is_active=True,
                           email=f'{codigo.lower().replace("-", "")}@demo.sabertyt.edu.co')
            usuario.set_password(clave)
            usuario.save()
            asignar_rol(usuario, rol)  # solo a la cuenta que acaba de crear
            usuario.groups.add(grupo)
        else:
            usuario.set_password(clave)  # la contraseña vuelve a la del .env
            usuario.is_active = True
            usuario.save(update_fields=['password', 'is_active'])
        return usuario

    def imprimir(self, docente, rol_docente, estudiantes, curso, clave_docente, clave_estudiante):
        escribir = self.stdout.write
        escribir(self.style.SUCCESS('Cuentas de la prueba de extremo a extremo listas.'))
        escribir(f'Curso: {curso.nombre} ({curso.periodo}) con {curso.matriculas.count()} matriculados.')
        escribir(self.style.MIGRATE_HEADING('\nCredenciales (contraseñas del .env):'))
        escribir(f'  Docente     {docente.username:<11} {clave_docente:<24} rol {rol_docente.name}')
        for estudiante in estudiantes:
            escribir(f'  Estudiante  {estudiante.username:<11} {clave_estudiante:<24} {estudiante.get_full_name()}')
        if not rol_docente.permissions.filter(codename=FUNCIONALIDAD_IMPORTAR).exists():
            escribir(self.style.WARNING(
                f'\nAtención: el rol "{rol_docente.name}" no tiene "Importar preguntas". El comando no cambia '
                'roles. Para el paso de importación, el administrador debe activarla en Roles > '
                f'{rol_docente.name} (ver docs/GUION_PRUEBA_E2E.md, preparación).'))
        escribir('La evaluación NO se creó: se crea en vivo con DOC-DEMO (ver el guion).')

    def limpiar(self):
        """Borra SOLO lo marcado. No toca DOC-014, DOC-090 ni el grupo "Datos demo"."""
        borrados = {}
        with transaction.atomic():
            grupo = Group.objects.filter(name=GRUPO_E2E).first()
            usuarios = User.objects.filter(groups=grupo) if grupo else User.objects.none()
            propios = ConfiguracionCuestionario.objects.filter(creado_por__in=usuarios).select_related('cuestionario')
            conservados = [c.cuestionario.nombre for c in propios]
            borrados['cuentas'] = usuarios.count()
            usuarios.delete()  # sus matrículas se borran con ellos
            if grupo:
                grupo.delete()
            cursos = Curso.objects.filter(nombre=CURSO_E2E, matriculas__isnull=True)
            borrados['cursos'] = cursos.count()
            cursos.delete()
        self.stdout.write(self.style.MIGRATE_HEADING('Datos de la prueba E2E borrados:'))
        for nombre, cantidad in borrados.items():
            self.stdout.write(f'  {nombre:<10}{cantidad}')
        if conservados:
            self.stdout.write(self.style.WARNING(
                'Se conservan (sin dueño, solo los ve el administrador): ' + ', '.join(conservados)))
