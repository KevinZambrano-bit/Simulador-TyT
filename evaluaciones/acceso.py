"""
Quién ve qué cuestionario. ÚNICO lugar de estas reglas; las usan las
vistas, la API, la importación, los reportes y la pantalla de resultados.

Docentes y demás roles con permisos de gestión:
- El administrador (rol Administrador o superusuario) ve todos.
- Los demás solo ven los cuestionarios que crearon (configuracion.creado_por).
- Un cuestionario sin dueño solo lo ve el administrador.

Estudiantes (cuestionarios_para_estudiante): DISPONIBLE, dentro de fechas,
con preguntas, con intentos restantes y, si el cuestionario tiene cursos
asignados, solo si el estudiante está matriculado en alguno.
"""
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, IntegerField, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce

from academico.models import Matricula
from cuestionarios.models import Cuestionario, Intento
from cuestionarios.permisos import es_administrador

from .models import ConfiguracionCuestionario

NO_ES_SUYO = 'Este cuestionario pertenece a otro docente: solo su dueño o un administrador puede verlo.'


def configuracion_de(cuestionario):
    """La configuración del cuestionario; la crea vacía (sin dueño) si falta,
    por ejemplo en cuestionarios creados por un comando."""
    configuracion, _ = ConfiguracionCuestionario.objects.get_or_create(cuestionario=cuestionario)
    return configuracion


def configuracion_o_none(cuestionario):
    """Solo lectura (no crea nada): para pantallas y validaciones."""
    return ConfiguracionCuestionario.objects.filter(cuestionario=cuestionario).first()


def mostrar_resultado(cuestionario):
    """Si el estudiante ve su nota al terminar (por defecto, sí)."""
    configuracion = configuracion_o_none(cuestionario)
    return configuracion is None or configuracion.mostrar_resultado


def nota_visible_para(usuario, intento):
    """El estudiante ve la nota solo si el cuestionario lo permite. Quien
    consulta resultados (dueño o administrador) siempre la ve: la vista ya
    revisó que puede ver ese intento."""
    if intento.codigo_participante != getattr(usuario, 'username', None):
        return True
    return mostrar_resultado(intento.cuestionario)


def cuestionarios_sin_nota():
    """ids de los cuestionarios que ocultan la nota al estudiante."""
    return set(ConfiguracionCuestionario.objects.filter(mostrar_resultado=False)
               .values_list('cuestionario_id', flat=True))


def validar_ingreso(usuario, cuestionario, clave):
    """Reglas propias de la configuración antes de iniciar un intento:
    curso asignado y contraseña. Devuelve el motivo del rechazo o None.
    La contraseña se compara con check_password (nunca en texto plano)."""
    if not puede_ver_por_curso(usuario, cuestionario):
        return ('Esta evaluación está asignada a otros cursos: usted no está matriculado en ninguno de ellos.',
                False)
    configuracion = configuracion_o_none(cuestionario)
    if configuracion and configuracion.tiene_clave and not configuracion.clave_correcta(clave):
        if clave:
            return 'La contraseña de la evaluación no es correcta.', True
        return 'Esta evaluación pide contraseña: escríbala para iniciar.', True
    return None


def crear_configuracion(cuestionario, usuario):
    """Al crear un cuestionario: su dueño es quien lo crea."""
    configuracion = configuracion_de(cuestionario)
    if configuracion.creado_por_id is None and usuario and usuario.is_authenticated:
        configuracion.creado_por = usuario
        configuracion.save(update_fields=['creado_por'])
    return configuracion


# ------------------------------------------------------------ gestión

def ve_todos(usuario):
    return bool(usuario and usuario.is_authenticated and (usuario.is_superuser or es_administrador(usuario)))


def cuestionarios_visibles(usuario, cuestionarios=None):
    """Queryset de los cuestionarios que el usuario puede ver y gestionar."""
    cuestionarios = Cuestionario.objects.all() if cuestionarios is None else cuestionarios
    if ve_todos(usuario):
        return cuestionarios
    if not (usuario and usuario.is_authenticated):
        return cuestionarios.none()
    return cuestionarios.filter(configuracion__creado_por=usuario)


def puede_gestionar(usuario, cuestionario):
    if ve_todos(usuario):
        return True
    return ConfiguracionCuestionario.objects.filter(cuestionario=cuestionario, creado_por=usuario).exists()


def exigir_dueno(usuario, cuestionario):
    """403 si el cuestionario no es del usuario (y no es administrador)."""
    if not puede_gestionar(usuario, cuestionario):
        raise PermissionDenied(NO_ES_SUYO)


# ---------------------------------------------------------- estudiante

def _matriculado_en_cursos(usuario):
    """Exists: el cuestionario no tiene cursos, o el estudiante está
    matriculado en alguno de ellos."""
    con_cursos = ConfiguracionCuestionario.objects.filter(cuestionario=OuterRef('pk'), cursos__isnull=False)
    en_su_curso = ConfiguracionCuestionario.objects.filter(
        cuestionario=OuterRef('pk'), cursos__in=Matricula.objects.filter(estudiante=usuario).values('curso'))
    return ~Exists(con_cursos) | Exists(en_su_curso)


def puede_ver_por_curso(usuario, cuestionario):
    return Cuestionario.objects.filter(pk=cuestionario.pk).filter(_matriculado_en_cursos(usuario)).exists()


def cuestionarios_para_estudiante(usuario, ahora):
    """Las evaluaciones que el estudiante puede presentar ahora. Anota
    num_preguntas, intentos_usados e intentos_restantes."""
    suyos = Intento.objects.filter(cuestionario=OuterRef('pk'), codigo_participante=usuario.username)
    usados = suyos.order_by().values('cuestionario').annotate(n=Count('pk')).values('n')
    cuestionarios = (Cuestionario.objects
                     .filter(estado=Cuestionario.Estado.DISPONIBLE, fecha_apertura__lte=ahora, fecha_cierre__gt=ahora)
                     .filter(_matriculado_en_cursos(usuario))
                     .annotate(num_preguntas=Count('items', distinct=True),
                               intentos_usados=Coalesce(Subquery(usados, output_field=IntegerField()), Value(0)),
                               en_curso=Exists(suyos.filter(estado=Intento.Estado.EN_CURSO)))
                     .filter(num_preguntas__gt=0)
                     .order_by('fecha_cierre'))
    lista = []
    for cuestionario in cuestionarios:
        cuestionario.intentos_restantes = max(cuestionario.intentos_permitidos - cuestionario.intentos_usados, 0)
        # Sin intentos restantes se oculta, salvo que tenga uno en curso por retomar
        if cuestionario.intentos_restantes > 0 or cuestionario.en_curso:
            configuracion = configuracion_o_none(cuestionario)
            cuestionario.requiere_clave = bool(configuracion and configuracion.tiene_clave)
            lista.append(cuestionario)
    return lista
