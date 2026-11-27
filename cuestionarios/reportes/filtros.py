"""
Filtros jerárquicos de los reportes:  Año -> Período -> Curso -> Eje -> Estudiante.

leer_filtros(datos) es la ÚNICA puerta de entrada: la usan la pantalla, el
endpoint JSON de opciones, la exportación a Excel y el comando
exportar_reportes. Valida cada parámetro contra los valores compatibles con
el nivel anterior; lo que no sea compatible (o no sea un número válido) se
DESCARTA y se agrega un aviso. Así un parámetro manipulado en la URL nunca
llega a la consulta.

Compatibilidad:
- Período: del año elegido.
- Curso: del período elegido (o de los períodos del año elegido).
- Eje: categorías con respuestas registradas en los intentos que cumplen
  año, período y curso.
- Estudiante: matriculado en el curso / período / año elegido. Sin esos
  filtros, cualquier estudiante con intentos o matrícula. La búsqueda por
  nombre o código ("buscar" / "q") reduce la lista de opciones.
"""
import unicodedata
from dataclasses import dataclass, field

from django.contrib.auth.models import User
from django.db.models import Exists, OuterRef

from academico.models import Curso, Matricula, PeriodoAcademico
from cuestionarios.models import Categoria, Intento, RespuestaIntento

from . import consultas

CONSULTAS = [
    ('consolidado', '1. Consolidado general'),
    ('periodos', '2. Por año y período'),
    ('cursos', '3. Por curso'),
    ('ejes', '4. Desempeño por eje'),
    ('estudiantes', '5. Calificaciones por estudiante'),
    ('historial', '6. Historial individual'),
    ('dificiles', '7. Preguntas de mayor dificultad'),
]
NOMBRE_CONSULTA = dict(CONSULTAS)
LARGO_BUSQUEDA = 60
MAXIMO_OPCIONES_ESTUDIANTE = 300


def _entero(texto):
    texto = str(texto or '').strip()
    return int(texto) if texto.isdigit() and len(texto) < 10 else None


def quitar_tildes(texto):
    """Convierte a minúsculas y quita marcas diacríticas (tildes, diéresis)."""
    if not texto:
        return ''
    return ''.join(c for c in unicodedata.normalize('NFD', str(texto)) if unicodedata.category(c) != 'Mn').lower()


@dataclass
class Filtros:
    anio: int = None
    periodo: PeriodoAcademico = None
    curso: Curso = None
    eje: Categoria = None
    estudiante: str = ''          # código (username = intentos.codigo_participante)
    estudiante_nombre: str = ''
    q: str = ''
    buscar: str = ''
    orden: str = 'fecha'
    consulta: str = 'consolidado'
    avisos: list = field(default_factory=list)
    # Cuestionarios que el usuario puede consultar (None = todos, p. ej. el
    # comando exportar_reportes). Un docente solo ve los suyos.
    cuestionarios: object = None

    # ------------------------------------------------------ para las consultas

    def como_dict(self):
        return {
            'anio': self.anio or '', 'periodo': self.periodo.pk if self.periodo else '',
            'curso': self.curso.pk if self.curso else '', 'eje': self.eje.pk if self.eje else '',
            'estudiante': self.estudiante,
            'q': self.q,
        }

    def intentos(self):
        """intentos_base() con estos filtros. Con eje: solo intentos que
        tienen respuestas de ese eje."""
        intentos = consultas.filtrar(consultas.intentos_base(), self.como_dict())
        if self.cuestionarios is not None:
            intentos = intentos.filter(cuestionario__in=self.cuestionarios)
        if self.eje:
            intentos = intentos.filter(Exists(RespuestaIntento.objects.filter(
                intento=OuterRef('pk'), pregunta__categoria=self.eje)))
        return intentos

    def respuestas(self):
        respuestas = consultas.filtrar(consultas.respuestas_base(), self.como_dict(), prefijo='intento__')
        if self.cuestionarios is not None:
            respuestas = respuestas.filter(intento__cuestionario__in=self.cuestionarios)
        return respuestas

    # ------------------------------------------------------ para mostrar

    def descripcion(self):
        """'Año: 2026 · Período: 2026-2 · Curso: Sexto A · Eje: Todos · Estudiante: Todos'"""
        if self.estudiante:
            estudiante_desc = f'{self.estudiante_nombre} ({self.estudiante})'
        elif self.q:
            estudiante_desc = f'contiene "{self.q}"'
        else:
            estudiante_desc = 'Todos'
        partes = [
            ('Año', self.anio), ('Período', self.periodo and self.periodo.nombre),
            ('Curso', self.curso and self.curso.nombre), ('Eje', self.eje and self.eje.nombre),
            ('Estudiante', estudiante_desc),
        ]
        return ' · '.join(f'{nombre}: {valor or "Todos"}' for nombre, valor in partes)

    def seleccion(self):
        """Valores ya validados (para el formulario y el JSON)."""
        return {**{clave: str(valor) for clave, valor in self.como_dict().items()},
                'q': self.q, 'buscar': self.q or self.buscar, 'orden': self.orden, 'consulta': self.consulta}

    def hay_filtros(self):
        return any([self.anio, self.periodo, self.curso, self.eje, self.estudiante, self.q])


def leer_filtros(datos, usuario=None):
    """datos: request.GET o un dict. Devuelve Filtros validados en orden.
    Con usuario, los resultados se limitan a los cuestionarios que puede
    consultar (el docente, los suyos; el administrador, todos)."""
    filtros = Filtros()
    if usuario is not None:
        from evaluaciones.acceso import cuestionarios_visibles
        filtros.cuestionarios = cuestionarios_visibles(usuario)
    avisos = filtros.avisos

    texto = str(datos.get('anio') or '').strip()
    if texto:
        anio = _entero(texto)
        if anio and PeriodoAcademico.objects.filter(anio=anio).exists():
            filtros.anio = anio
        else:
            avisos.append(f'Se descartó el año "{texto[:10]}": no hay períodos de ese año.')

    texto = str(datos.get('periodo') or '').strip()
    if texto:
        periodo = PeriodoAcademico.objects.filter(pk=_entero(texto)).first() if _entero(texto) else None
        if periodo is None:
            avisos.append('Se descartó el período: no existe.')
        elif filtros.anio and periodo.anio != filtros.anio:
            avisos.append(f'Se descartó el período {periodo.nombre}: no pertenece al año {filtros.anio}.')
        else:
            filtros.periodo = periodo
            filtros.anio = filtros.anio or periodo.anio

    texto = str(datos.get('curso') or '').strip()
    if texto:
        curso = Curso.objects.select_related('periodo').filter(pk=_entero(texto)).first() if _entero(texto) else None
        if curso is None:
            avisos.append('Se descartó el curso: no existe.')
        elif not cursos_compatibles(filtros).filter(pk=curso.pk).exists():
            avisos.append(f'Se descartó el curso {curso.nombre} ({curso.periodo}): no pertenece al '
                          f'{"período " + filtros.periodo.nombre if filtros.periodo else "año " + str(filtros.anio)}.')
        else:
            filtros.curso = curso
            filtros.periodo = filtros.periodo or curso.periodo
            filtros.anio = filtros.anio or curso.periodo.anio

    texto = str(datos.get('eje') or '').strip()
    if texto:
        eje = Categoria.objects.filter(pk=_entero(texto)).first() if _entero(texto) else None
        if eje is None:
            avisos.append('Se descartó el eje temático: no existe.')
        elif not ejes_compatibles(filtros).filter(pk=eje.pk).exists():
            avisos.append(f'Se descartó el eje "{eje.nombre}": no tiene respuestas con los filtros elegidos.')
        else:
            filtros.eje = eje

    texto_q = str(datos.get('q') or datos.get('buscar') or '').strip()
    filtros.q = ' '.join(texto_q.split())[:LARGO_BUSQUEDA]
    filtros.buscar = filtros.q

    texto = str(datos.get('estudiante') or '').strip()[:50]
    if texto:
        encontrado = estudiantes_compatibles(filtros).get(texto.upper())
        if encontrado is None:
            avisos.append(f'Se descartó el estudiante "{texto}": no está en el grupo filtrado.')
        else:
            filtros.estudiante, filtros.estudiante_nombre = encontrado

    orden = str(datos.get('orden') or '').strip()
    filtros.orden = orden if orden in consultas.ORDENES else 'fecha'
    consulta = str(datos.get('consulta') or '').strip()
    filtros.consulta = consulta if consulta in NOMBRE_CONSULTA else 'consolidado'
    return filtros


# ------------------------------------------------------------- consultas

def filas_de_consulta(filtros):
    """Filas de la consulta elegida (filtros.consulta). La usan la pantalla
    de reportes y GET /api/reportes/. El historial exige un estudiante."""
    intentos, respuestas = filtros.intentos(), filtros.respuestas()
    consulta = filtros.consulta
    if consulta == 'consolidado':
        return consultas.consolidado(intentos, filtros.orden)
    if consulta == 'periodos':
        return consultas.por_periodo(intentos)
    if consulta == 'cursos':
        return consultas.por_curso(intentos)
    if consulta == 'ejes':
        return consultas.aciertos_por_eje(respuestas)
    if consulta == 'estudiantes':
        return consultas.por_estudiante(intentos, filtros.orden)
    if consulta == 'historial':
        return consultas.historial(intentos) if filtros.estudiante else []
    return consultas.preguntas_dificiles(respuestas)


# ------------------------------------------------------------- opciones

def periodos_compatibles(filtros):
    periodos = PeriodoAcademico.objects.order_by('fecha_inicio')
    return periodos.filter(anio=filtros.anio) if filtros.anio else periodos


def cursos_compatibles(filtros):
    cursos = Curso.objects.select_related('periodo').order_by('periodo__fecha_inicio', 'nombre')
    if filtros.periodo:
        return cursos.filter(periodo=filtros.periodo)
    if filtros.anio:
        return cursos.filter(periodo__anio=filtros.anio)
    return cursos


def ejes_compatibles(filtros):
    """Categorías con respuestas registradas en los intentos del alcance."""
    alcance = Filtros(anio=filtros.anio, periodo=filtros.periodo, curso=filtros.curso,
                      cuestionarios=filtros.cuestionarios)
    ids = alcance.respuestas().order_by().values('eje_id').distinct()
    return Categoria.objects.filter(pk__in=ids).order_by('nombre')


def estudiantes_compatibles(filtros, buscar=''):
    """{CÓDIGO EN MAYÚSCULAS: (código como está guardado, nombre completo)}
    del grupo filtrado. La clave en mayúsculas permite comparar sin importar
    cómo se escribió el código en la URL."""
    matriculas = Matricula.objects.select_related('estudiante')
    if filtros.curso:
        matriculas = matriculas.filter(curso=filtros.curso)
    elif filtros.periodo:
        matriculas = matriculas.filter(periodo=filtros.periodo)
    elif filtros.anio:
        matriculas = matriculas.filter(periodo__anio=filtros.anio)
    estudiantes = {}
    for matricula in matriculas:
        usuario = matricula.estudiante
        estudiantes[usuario.username.upper()] = (usuario.username, usuario.get_full_name() or usuario.username)
    if not (filtros.curso or filtros.periodo or filtros.anio):
        # Sin filtros de grupo: también quien tenga rol Estudiante o intentos sin matrícula
        for usuario in User.objects.filter(groups__name='Estudiante'):
            estudiantes.setdefault(usuario.username.upper(), (usuario.username, usuario.get_full_name() or usuario.username))
        for codigo, nombre in Intento.objects.order_by().values_list('codigo_participante', 'nombre_participante'):
            estudiantes.setdefault(codigo.upper(), (codigo, nombre))
    if buscar:
        palabra = quitar_tildes(buscar)
        estudiantes = {clave: (codigo, nombre) for clave, (codigo, nombre) in estudiantes.items()
                       if palabra in quitar_tildes(codigo) or palabra in quitar_tildes(nombre)}
    return estudiantes


def opciones(filtros):
    """Opciones de cada nivel, compatibles con lo ya elegido. Las usan el
    formulario y el endpoint JSON."""
    estudiantes = estudiantes_compatibles(filtros, filtros.q or filtros.buscar)
    if filtros.estudiante:  # el elegido siempre aparece, aunque no coincida con la búsqueda
        estudiantes.setdefault(filtros.estudiante.upper(), (filtros.estudiante, filtros.estudiante_nombre))
    lista = sorted(estudiantes.values(), key=lambda par: (quitar_tildes(par[1]), par[0]))
    return {
        'anios': [{'valor': str(a), 'texto': str(a)} for a in
                  PeriodoAcademico.objects.order_by('-anio').values_list('anio', flat=True).distinct()],
        'periodos': [{'valor': str(p.pk), 'texto': p.nombre} for p in periodos_compatibles(filtros)],
        'cursos': [{'valor': str(c.pk), 'texto': c.nombre if filtros.periodo else f'{c.nombre} ({c.periodo})'}
                   for c in cursos_compatibles(filtros)],
        'ejes': [{'valor': str(e.pk), 'texto': e.nombre} for e in ejes_compatibles(filtros)],
        'estudiantes': [{'valor': codigo, 'texto': f'{nombre} ({codigo})'}
                        for codigo, nombre in lista[:MAXIMO_OPCIONES_ESTUDIANTE]],
        'estudiantes_recortados': max(len(lista) - MAXIMO_OPCIONES_ESTUDIANTE, 0),
    }
