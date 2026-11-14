"""
python manage.py cargar_datos_reportes [--limpiar]

Datos de demostración para el módulo de consultas y reportes:

- 4 períodos (2025-1, 2025-2, 2026-1, 2026-2) con Sexto A y Sexto B cada uno.
- 8 estudiantes (EST-3001 a EST-3008), 4 por curso, matriculados en todos los
  períodos. Rol Estudiante + grupo "Datos demo". Contraseña: DEMO_CLAVE_ESTUDIANTE.
- 4 preguntas por cada categoría (eje temático) activa.
- 2 cuestionarios por período, con 2 preguntas de cada eje, e intentos
  FINALIZADOS con aciertos y errores distintos por estudiante y por eje,
  calificados con calificacion.calificar_intento().
- Dueños (tabla configuraciones_cuestionario): DOC-014 es dueño de los
  cuestionarios demo si esa cuenta existe (crear_roles --demo); si no, quedan
  sin dueño y solo los ve el administrador. Además crea el docente demo
  DOC-090 (grupo "Datos demo") con 2 cuestionarios propios en 2026-1, para
  mostrar que DOC-014 no puede ver resultados ajenos (403). Nunca cambia el
  rol de un usuario existente.
- Casos límite: 2025-2 sin ningún registro (tiene cursos y matrículas, pero
  no cuestionarios), EST-3008 matriculado y sin intentos, y un intento
  EN_CURSO en el cuestionario abierto del período actual (2026-2).

El trigger trg_intentos_bi exige estado DISPONIBLE y fecha_inicio entre
apertura y cierre: cada cuestionario se crea DISPONIBLE con fechas dentro de
su período, se insertan los intentos con fecha_inicio en ese rango y al final
queda CERRADO (salvo el que sigue abierto hoy).

No usa gestion.iniciar_intento(): ese servicio llama a actualizar_estados(),
que con una fecha pasada cambiaría el estado de los cuestionarios reales.

MARCAS (lo único que --limpiar borra):
- Cuestionarios: descripción que empieza por "[DEMO]".
- Preguntas: retroalimentación que empieza por "[DEMO]" (el enunciado no cambia).
- Estudiantes y docente DOC-090: grupo de Django "Datos demo".
- Configuraciones: se borran en cascada con su cuestionario demo.
- Períodos: PeriodoAcademico.es_demo = True (sus cursos y matrículas se borran con él).

Idempotente: lo que ya existe se reutiliza y solo se generan intentos en
cuestionarios demo que aún no tienen. No cambia la estructura de ninguna tabla.
"""
import os
import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academico.models import Curso, Matricula, PeriodoAcademico
from cuestionarios.calificacion import calificar_intento
from cuestionarios.funcionalidades import ESTUDIANTE, ROL_DEMO
from cuestionarios.gestion_cuestionarios import ahora_colombia
from cuestionarios.models import (
    Categoria, Cuestionario, CuestionarioPregunta, Intento, OpcionRespuesta, Pregunta, RespuestaIntento,
)
from cuestionarios.permisos import asignar_rol, datos_participante
from cuestionarios.reportes import consultas
from cuestionarios.utils import LETRAS, calcular_hash_pregunta
from evaluaciones.acceso import configuracion_de

MARCA = '[DEMO]'
GRUPO_DEMO = 'Datos demo'
VARIABLE_CLAVE = 'DEMO_CLAVE_ESTUDIANTE'
SEMILLA = 2026

# (año, nombre, inicio, fin). 2026-2 contiene la fecha actual de la demo.
PERIODOS = [
    (2025, '2025-1', date(2025, 2, 3), date(2025, 6, 27)),
    (2025, '2025-2', date(2025, 8, 4), date(2025, 11, 28)),
    (2026, '2026-1', date(2026, 2, 2), date(2026, 6, 26)),
    (2026, '2026-2', date(2026, 8, 3), date(2026, 12, 11)),
]
PERIODO_SIN_REGISTROS = '2025-2'
CURSOS = ['Sexto A', 'Sexto B']
ESTUDIANTES = [
    ('EST-3001', 'Mariana', 'Pérez Gómez'), ('EST-3002', 'Santiago', 'Rodríguez Muñoz'),
    ('EST-3003', 'Valentina', 'López Cabrera'), ('EST-3004', 'Juan David', 'Martínez Rosero'),
    ('EST-3005', 'Isabella', 'Gómez Benavides'), ('EST-3006', 'Samuel', 'Díaz Ortega'),
    ('EST-3007', 'Sofía', 'Ramírez Chávez'), ('EST-3008', 'Mateo', 'Torres Erazo'),
]
SIN_INTENTOS = 'EST-3008'
CON_DOS_INTENTOS = 'EST-3002'  # segundo intento en cada Simulacro
EN_CURSO = 'EST-3001'          # intento sin terminar en el cuestionario abierto
# (nombre, días desde el inicio del período, ejercicios de cada eje que usa)
CUESTIONARIOS = [('Diagnóstico', 21, (1, 2)), ('Simulacro', 75, (3, 4))]
PREGUNTAS_POR_EJE = 4
DOCENTE_DUENO = 'DOC-014'            # cuenta de crear_roles --demo (no se crea aquí)
OTRO_DOCENTE = ('DOC-090', 'Hernán Darío', 'Jojoa Pantoja')
PERIODO_OTRO_DOCENTE = '2026-1'
CUESTIONARIOS_OTRO_DOCENTE = [('Taller de refuerzo', 40, (1, 2)), ('Quiz de nivelación', 105, (3, 4))]


def es_demo_cuestionario():
    return Cuestionario.objects.filter(descripcion__startswith=MARCA)


def es_demo_pregunta():
    return Pregunta.objects.filter(retroalimentacion__startswith=MARCA)


class Command(BaseCommand):
    help = 'Carga (o con --limpiar borra) los datos de demostración del módulo de reportes.'

    def add_arguments(self, parser):
        parser.add_argument('--limpiar', action='store_true',
                            help='Borra SOLO los datos que este comando marcó como demo.')

    def handle(self, *args, **opciones):
        if opciones['limpiar']:
            self.limpiar()
            return
        clave = os.getenv(VARIABLE_CLAVE)
        if not clave:
            raise CommandError(f'Falta {VARIABLE_CLAVE} en .env (contraseña de los estudiantes demo).')
        try:
            self.estudiante_rol = Group.objects.get(name=ESTUDIANTE, rol_sistema__isnull=False)
        except Group.DoesNotExist:
            raise CommandError('No existe el rol Estudiante: ejecute primero python manage.py crear_roles.')
        self.ejes = list(Categoria.objects.filter(activa=True).order_by('nombre'))
        if not self.ejes:
            raise CommandError('No hay categorías activas (ejes temáticos) para crear preguntas.')

        self.ahora = ahora_colombia()
        self.creados = {'períodos': 0, 'cursos': 0, 'estudiantes': 0, 'docentes': 0, 'matrículas': 0, 'preguntas': 0,
                        'cuestionarios': 0, 'intentos': 0}
        try:
            with transaction.atomic():
                periodos = self.crear_periodos()
                estudiantes = self.crear_estudiantes(clave)
                cursos = self.crear_cursos_y_matriculas(periodos, estudiantes)
                self.matricular_estudiantes_originales(periodos, cursos, clave)
                preguntas = self.crear_preguntas()
                dueno = User.objects.filter(username__iexact=DOCENTE_DUENO).first()
                self.crear_cuestionarios(periodos, cursos, preguntas, dueno)
                otro = self.crear_otro_docente(clave)
                self.crear_cuestionarios({PERIODO_OTRO_DOCENTE: periodos[PERIODO_OTRO_DOCENTE]}, cursos, preguntas,
                                         otro, CUESTIONARIOS_OTRO_DOCENTE)
        except ValidationError as error:
            raise CommandError('No se pudieron crear los datos demo: ' + ' '.join(error.messages))
        self.imprimir_resumen()

    # ------------------------------------------------------- estructura

    def crear_periodos(self):
        periodos = {}
        for anio, nombre, inicio, fin in PERIODOS:
            periodo = PeriodoAcademico.objects.filter(anio=anio, nombre=nombre).first()
            if periodo is None:
                periodo = PeriodoAcademico(anio=anio, nombre=nombre, fecha_inicio=inicio, fecha_fin=fin)
                periodo.full_clean()  # no se cruza con ningún período real
                periodo.es_demo = True
                periodo.save()
                self.creados['períodos'] += 1
            elif not periodo.es_demo:
                raise CommandError(f'Ya existe un período real {nombre} (sin marca demo): el comando no lo toca. '
                                   'Bórrelo o cámbiele el nombre antes de cargar los datos demo.')
            periodos[nombre] = periodo
        return periodos

    def crear_estudiantes(self, clave):
        grupo_demo, _ = Group.objects.get_or_create(name=GRUPO_DEMO)
        estudiantes = []
        for codigo, nombres, apellidos in ESTUDIANTES:
            usuario = User.objects.filter(username__iexact=codigo).first()
            if usuario and not usuario.groups.filter(pk=grupo_demo.pk).exists():
                raise CommandError(f'Ya existe un usuario real {codigo} (no está en el grupo "{GRUPO_DEMO}"): '
                                   'el comando no lo toca.')
            if usuario is None:
                usuario = User(username=codigo)
                self.creados['estudiantes'] += 1
            usuario.first_name, usuario.last_name = nombres, apellidos
            usuario.email = f'{codigo.lower().replace("-", "")}@demo.sabertyt.edu.co'
            usuario.is_active = True
            usuario.set_password(clave)
            usuario.save()
            asignar_rol(usuario, self.estudiante_rol)
            usuario.groups.add(grupo_demo)  # la marca: no es un rol, solo un grupo
            estudiantes.append(usuario)
        return estudiantes

    def crear_cursos_y_matriculas(self, periodos, estudiantes):
        cursos = {}
        for nombre_periodo, periodo in periodos.items():
            for indice, nombre in enumerate(CURSOS):
                curso, creado = Curso.objects.get_or_create(periodo=periodo, nombre=nombre)
                self.creados['cursos'] += creado
                cursos[(nombre_periodo, nombre)] = curso
                for estudiante in estudiantes[indice * 4:(indice + 1) * 4]:
                    if not Matricula.objects.filter(curso=curso, estudiante=estudiante).exists():
                        matricula = Matricula(curso=curso, estudiante=estudiante, fecha=periodo.fecha_inicio)
                        matricula.full_clean()
                        matricula.save()
                        self.creados['matrículas'] += 1
        return cursos

    def matricular_estudiantes_originales(self, periodos, cursos, clave):
        """Matricula a los estudiantes de los datos originales en un curso del
        período que corresponda a sus intentos (sin modificar sus intentos)."""
        intentos_originales = Intento.objects.exclude(cuestionario__descripcion__startswith=MARCA)
        matriculados = set(Matricula.objects.values_list('estudiante__username', 'periodo_id'))

        for intento in intentos_originales:
            codigo = intento.codigo_participante
            fecha = intento.fecha_inicio.date() if hasattr(intento.fecha_inicio, 'date') else intento.fecha_inicio
            periodo = None
            for p in periodos.values():
                if p.contiene(fecha):
                    periodo = p
                    break
            if not periodo:
                periodo = PeriodoAcademico.objects.filter(fecha_inicio__lte=fecha, fecha_fin__gte=fecha).first()
            if not periodo:
                continue

            usuario = User.objects.filter(username__iexact=codigo).first()
            if usuario is None:
                partes = intento.nombre_participante.strip().split(' ', 1)
                nombres = partes[0]
                apellidos = partes[1] if len(partes) > 1 else ''
                usuario = User.objects.create(
                    username=codigo,
                    first_name=nombres,
                    last_name=apellidos,
                    email=f'{codigo.lower().replace("-", "")}@demo.sabertyt.edu.co',
                    is_active=True,
                )
                usuario.set_password(clave)
                usuario.save()
                asignar_rol(usuario, self.estudiante_rol)
                self.creados['estudiantes'] += 1
            elif not usuario.groups.filter(name=ESTUDIANTE).exists():
                asignar_rol(usuario, self.estudiante_rol)

            if (usuario.username, periodo.pk) in matriculados or Matricula.objects.filter(estudiante=usuario, periodo=periodo).exists():
                continue

            curso = cursos.get((periodo.nombre, CURSOS[0])) or Curso.objects.filter(periodo=periodo).order_by('nombre').first()
            if not curso:
                continue

            matricula = Matricula(curso=curso, estudiante=usuario, fecha=periodo.fecha_inicio)
            matricula.full_clean()
            matricula.save()
            matriculados.add((usuario.username, periodo.pk))
            self.creados['matrículas'] += 1

    def crear_preguntas(self):
        """{eje.pk: [pregunta 1..4]}. El enunciado se ve normal; la marca va
        en la retroalimentación."""
        aleatorio = random.Random(SEMILLA)
        preguntas = {}
        for eje in self.ejes:
            preguntas[eje.pk] = []
            for numero in range(1, PREGUNTAS_POR_EJE + 1):
                if numero == PREGUNTAS_POR_EJE:
                    tipo = Pregunta.Tipo.VERDADERO_FALSO
                    enunciado = (f'{eje.nombre}, ejercicio {numero}: la afirmación presentada en clase sobre este '
                                 'tema es verdadera.')
                    textos = ['Verdadero', 'Falso']
                else:
                    tipo = Pregunta.Tipo.MULTIPLE
                    enunciado = (f'{eje.nombre}, ejercicio {numero}: ¿cuál de las siguientes afirmaciones es '
                                 'correcta?')
                    textos = ['La primera afirmación', 'La segunda afirmación', 'La tercera afirmación',
                              'La cuarta afirmación']
                hash_unico = calcular_hash_pregunta(tipo, None, enunciado, textos)
                pregunta = Pregunta.objects.filter(hash_unico=hash_unico).first()
                if pregunta is None:
                    pregunta = Pregunta.objects.create(
                        categoria=eje, tipo=tipo, enunciado=enunciado, puntaje=Decimal('1.00'), hash_unico=hash_unico,
                        retroalimentacion=f'{MARCA} Pregunta de práctica para los reportes de demostración.')
                    correcta = aleatorio.choice(LETRAS[:len(textos)])
                    for letra, texto in zip(LETRAS, textos):
                        OpcionRespuesta.objects.create(pregunta=pregunta, letra=letra, texto=texto,
                                                       es_correcta=(letra == correcta))
                    self.creados['preguntas'] += 1
                preguntas[eje.pk].append(pregunta)
        return preguntas

    # ---------------------------------------------- cuestionarios e intentos

    def crear_otro_docente(self, clave):
        """Docente demo dueño de otros cuestionarios. Si la cuenta ya existe
        sin la marca demo, no se toca y esos cuestionarios quedan sin dueño."""
        codigo, nombres, apellidos = OTRO_DOCENTE
        grupo_demo, _ = Group.objects.get_or_create(name=GRUPO_DEMO)
        usuario = User.objects.filter(username__iexact=codigo).first()
        if usuario and not usuario.groups.filter(pk=grupo_demo.pk).exists():
            self.stdout.write(self.style.WARNING(f'{codigo} ya existe y no es demo: no se usa como dueño.'))
            return None
        if usuario is None:
            usuario = User(username=codigo, first_name=nombres, last_name=apellidos, is_active=True,
                           email=f'{codigo.lower().replace("-", "")}@demo.sabertyt.edu.co')
            usuario.set_password(os.getenv('DEMO_CLAVE_DOCENTE') or clave)
            usuario.save()
            rol = (Group.objects.filter(name=ROL_DEMO['nombre'], rol_sistema__isnull=False).first())
            if rol:
                asignar_rol(usuario, rol)  # solo a la cuenta recién creada
            usuario.groups.add(grupo_demo)
            self.creados['docentes'] += 1
        return usuario

    def crear_cuestionarios(self, periodos, cursos, preguntas, dueno=None, plantillas=CUESTIONARIOS):
        for nombre_periodo, periodo in periodos.items():
            if nombre_periodo == PERIODO_SIN_REGISTROS:
                continue
            matriculados = [m.estudiante for m in Matricula.objects.filter(periodo=periodo)
                            .select_related('estudiante').order_by('estudiante__username')]
            for nombre, dias, ejercicios in plantillas:
                apertura, cierre, abierto = self.fechas(periodo, nombre, dias)
                cuestionario = es_demo_cuestionario().filter(nombre=f'{nombre} {nombre_periodo}').first()
                if cuestionario is None:
                    cuestionario = Cuestionario.objects.create(
                        nombre=f'{nombre} {nombre_periodo}',
                        descripcion=f'{MARCA} Cuestionario de práctica para los reportes de demostración.',
                        fecha_apertura=apertura, fecha_cierre=cierre, tiempo_limite_minutos=90,
                        intentos_permitidos=2 if nombre == 'Simulacro' else 1,
                        calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'),
                        estado=Cuestionario.Estado.DISPONIBLE)  # el trigger exige DISPONIBLE
                    orden = 0
                    for eje in self.ejes:
                        for numero in ejercicios:
                            orden += 1
                            CuestionarioPregunta.objects.create(cuestionario=cuestionario, orden=orden,
                                                                pregunta=preguntas[eje.pk][numero - 1])
                    self.creados['cuestionarios'] += 1
                configuracion = configuracion_de(cuestionario)
                if dueno and configuracion.creado_por_id is None:
                    configuracion.creado_por = dueno
                    configuracion.save(update_fields=['creado_por'])
                if not cuestionario.intentos.exists():
                    self.crear_intentos(cuestionario, matriculados, abierto)
                # En una segunda ejecución manda el cierre guardado, no el recalculado
                queda_abierto = abierto and cuestionario.fecha_cierre > self.ahora
                cuestionario.estado = Cuestionario.Estado.DISPONIBLE if queda_abierto else Cuestionario.Estado.CERRADO
                cuestionario.save(update_fields=['estado', 'fecha_actualizacion'])

    def fechas(self, periodo, nombre, dias):
        """Apertura y cierre dentro del período. El Simulacro del período que
        contiene hoy queda abierto (para el intento EN_CURSO)."""
        if nombre == 'Simulacro' and periodo.contiene(self.ahora):
            apertura = max(datetime.combine(periodo.fecha_inicio, time(7)), self.ahora - timedelta(days=2))
            cierre = datetime.combine(min(periodo.fecha_fin, (self.ahora + timedelta(days=10)).date()), time(18))
            if cierre > self.ahora:
                return apertura.replace(minute=0, second=0), cierre, True
        apertura = datetime.combine(periodo.fecha_inicio + timedelta(days=dias), time(7))
        return apertura, apertura + timedelta(days=3, hours=11), False

    def crear_intentos(self, cuestionario, matriculados, abierto):
        items = list(cuestionario.items.select_related('pregunta').prefetch_related('pregunta__opciones')
                     .order_by('orden'))
        limite = self.ahora - timedelta(minutes=5) if abierto else cuestionario.fecha_cierre
        presentan = [e for e in matriculados if e.username != SIN_INTENTOS]
        for indice, estudiante in enumerate(presentan):
            veces = 2 if (estudiante.username == CON_DOS_INTENTOS and cuestionario.intentos_permitidos > 1) else 1
            for vez in range(veces):
                inicio = cuestionario.fecha_apertura + timedelta(minutes=35 * indice + 240 * vez)
                if abierto and estudiante.username == EN_CURSO and vez == 0:
                    self.insertar_intento(cuestionario, estudiante, items, self.ahora - timedelta(minutes=10), None)
                    continue
                duracion = timedelta(minutes=18 + (indice * 7 + vez * 5) % 40)
                if inicio + duracion >= limite:
                    continue
                self.insertar_intento(cuestionario, estudiante, items, inicio, inicio + duracion)

    def insertar_intento(self, cuestionario, estudiante, items, inicio, fin):
        """Inserta el intento y sus respuestas (R09) y lo califica. Con fin=None
        queda EN_CURSO (con algunas respuestas guardadas)."""
        aleatorio = random.Random(f'{SEMILLA}-{estudiante.username}-{cuestionario.nombre}-{inicio}')
        usados = Intento.objects.filter(cuestionario=cuestionario, codigo_participante=estudiante.username).count()
        intento = Intento.objects.create(
            cuestionario=cuestionario, fecha_inicio=inicio, numero_intento=usados + 1,
            fecha_vencimiento=min(inicio + timedelta(minutes=cuestionario.tiempo_limite_minutos),
                                  cuestionario.fecha_cierre),
            puntaje_total=sum((item.puntaje for item in items), Decimal('0.00')),
            **datos_participante(estudiante))
        respuestas = []
        for posicion, item in enumerate(items, start=1):
            opciones = list(item.pregunta.opciones.all())
            sin_responder = aleatorio.random() < 0.06 or (fin is None and posicion > len(items) // 2)
            if sin_responder:
                opcion = None
            elif aleatorio.random() < self.probabilidad(estudiante, item.pregunta.categoria_id, cuestionario):
                opcion = next(o for o in opciones if o.es_correcta)
            else:
                opcion = aleatorio.choice([o for o in opciones if not o.es_correcta])
            respuestas.append(RespuestaIntento(
                intento=intento, pregunta=item.pregunta, opcion=opcion, orden_presentacion=posicion,
                puntaje_posible=item.puntaje,
                fecha_respuesta=None if opcion is None else inicio + timedelta(minutes=posicion)))
        RespuestaIntento.objects.bulk_create(respuestas)
        if fin is not None:
            calificar_intento(intento, ahora=fin)  # FINALIZADO, con nota y aprobado
        self.creados['intentos'] += 1

    @staticmethod
    def probabilidad(estudiante, eje_id, cuestionario):
        """Probabilidad de acertar: nivel del estudiante + fortaleza en el eje
        + un poco de mejora en 2026. Siempre igual para los mismos datos."""
        nivel = random.Random(f'{SEMILLA}-{estudiante.username}').uniform(0.35, 0.9)
        eje = random.Random(f'{SEMILLA}-{estudiante.username}-{eje_id}').uniform(-0.25, 0.25)
        mejora = 0.05 if cuestionario.fecha_apertura.year >= 2026 else 0
        return min(max(nivel + eje + mejora, 0.05), 0.95)

    # ----------------------------------------------------------- limpiar

    def limpiar(self):
        """Borra en orden SOLO lo marcado. Nunca toca datos sin marca."""
        borrados = {}
        with transaction.atomic():
            cuestionarios = es_demo_cuestionario()
            intentos = Intento.objects.filter(cuestionario__in=cuestionarios)
            borrados['respuestas'] = RespuestaIntento.objects.filter(intento__in=intentos).delete()[0]
            borrados['intentos'] = intentos.delete()[0]
            borrados['relaciones cuestionario-pregunta'] = CuestionarioPregunta.objects.filter(
                cuestionario__in=cuestionarios).delete()[0]
            con_importaciones = cuestionarios.filter(importaciones__isnull=False).distinct()
            for cuestionario in con_importaciones:
                self.stdout.write(self.style.WARNING(
                    f'No se borra "{cuestionario.nombre}": tiene importaciones registradas.'))
            borrados['cuestionarios'] = cuestionarios.exclude(pk__in=con_importaciones).delete()[0]
            # Preguntas demo que no estén en ningún cuestionario (real) ni en respuestas
            preguntas = (es_demo_pregunta().exclude(items_cuestionario__isnull=False)
                         .exclude(respuestas__isnull=False))
            borrados['opciones'] = OpcionRespuesta.objects.filter(pregunta__in=preguntas).delete()[0]
            borrados['preguntas'] = preguntas.delete()[0]
            grupo = Group.objects.filter(name=GRUPO_DEMO).first()
            if grupo:
                borrados['estudiantes y docente demo'] = User.objects.filter(groups=grupo).delete()[1].get('auth.User', 0)
                grupo.delete()
            periodos = PeriodoAcademico.objects.filter(es_demo=True)
            borrados['matrículas'] = Matricula.objects.filter(periodo__in=periodos).count()
            borrados['cursos'] = Curso.objects.filter(periodo__in=periodos).count()
            borrados['períodos'] = periodos.delete()[1].get('academico.PeriodoAcademico', 0)
        self.stdout.write(self.style.MIGRATE_HEADING('Datos demo borrados:'))
        for nombre, cantidad in borrados.items():
            self.stdout.write(f'  {nombre:<34}{cantidad}')

    # ----------------------------------------------------------- resumen

    def imprimir_resumen(self):
        escribir = self.stdout.write
        escribir(self.style.SUCCESS('Datos demo listos. Nuevos en esta ejecución: '
                                    + ', '.join(f'{n} {k}' for k, n in self.creados.items())))
        escribir(self.style.MIGRATE_HEADING('\nRegistros por período y curso (consulta base de los reportes):'))
        escribir(f'  {"Período":<9}{"Curso":<10}{"Matric.":>8}{"Intentos":>10}{"Termin.":>9}'
                 f'{"En curso":>10}{"Prom. 0-5":>11}{"% aprob.":>10}')
        base = consultas.intentos_base()
        for periodo in PeriodoAcademico.objects.filter(es_demo=True).order_by('fecha_inicio'):
            for curso in periodo.cursos.order_by('nombre'):
                datos = consultas.resumen(base.filter(curso_id=curso.pk))
                escribir(f'  {periodo.nombre:<9}{curso.nombre:<10}{curso.matriculas.count():>8}{datos["total"]:>10}'
                         f'{datos["terminados"]:>9}{datos["en_curso"]:>10}'
                         f'{str(datos["promedio_nota_5"] or "—"):>11}{str(datos["porcentaje_aprobados"] or "—"):>10}')
        sin = User.objects.filter(username=SIN_INTENTOS).first()
        escribir(f'\nCasos límite: período {PERIODO_SIN_REGISTROS} sin registros; {SIN_INTENTOS}'
                 f'{" (" + sin.get_full_name() + ")" if sin else ""} matriculado sin intentos; '
                 f'intentos EN_CURSO demo: {Intento.objects.filter(cuestionario__in=es_demo_cuestionario(), estado="EN_CURSO").count()}.')
        escribir(f'Estudiantes: EST-3001 a EST-3008, contraseña = {VARIABLE_CLAVE} del archivo .env.')
