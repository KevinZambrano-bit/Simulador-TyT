"""
API REST con JWT (prefijo /api/).

Autenticación: cabecera 'Authorization: Bearer <access>'. Sin token o con un
token inválido -> 401. Con token pero sin la funcionalidad -> 403. Todo en JSON.

  POST /api/auth/login/      usuario + contraseña -> access y refresh
  POST /api/auth/refresh/    refresh -> access y refresh nuevos (rotación)
  POST /api/auth/logout/     refresh -> lista negra
  GET  /api/auth/yo/         datos del usuario, su rol y sus funcionalidades

  /api/usuarios/             (gestionar_usuarios) listar, ver, crear, editar,
                             POST <id>/activar/ y <id>/desactivar/
  /api/roles/                (gestionar_roles) listar, ver, crear, editar,
                             borrar, POST <id>/activar/ y <id>/desactivar/
  /api/cuestionarios/        (configurar_cuestionarios) listar, ver, crear,
                             editar, borrar, preguntas, activar/desactivar;
                             GET <id>/disponibilidad/ y POST <id>/iniciar/
                             (presentar_evaluaciones)

Crear y editar validan con los mismos formularios (forms_cuentas.py) y
reglas (reglas.py) que las pantallas, así la API no se salta ninguna regla.
"""
from django.contrib.auth.models import User
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from evaluaciones import acceso

from . import gestion_cuestionarios as gestion, reglas
from .autenticacion_jwt import LoginSerializer, RenovarSerializer
from .forms import CuestionarioForm
from .forms_cuentas import RolForm, UsuarioForm
from .models import Cuestionario, CuestionarioPregunta, Intento
from .permisos import MODULOS, SIN_PERMISO, funcionalidades_de, rol_de, roles, tiene_acceso, tiene_alguna
from .views_cuentas import filtrar_usuarios


class TieneFuncionalidad(BasePermission):
    """Permiso DRF: la vista declara `funcionalidades = [...]` (basta con una)
    y se verifica con user.has_perm() en el servidor."""
    message = SIN_PERMISO

    def has_permission(self, request, view):
        # La vista puede pedir funcionalidades distintas según la acción
        if hasattr(view, 'get_funcionalidades'):
            codenames = view.get_funcionalidades()
        else:
            codenames = getattr(view, 'funcionalidades', [])
        usuario = request.user
        return bool(usuario and usuario.is_authenticated and (not codenames or tiene_alguna(usuario, codenames)))


# ---------------------------------------------------------- representación

def datos_rol(grupo, con_conteo=False):
    if grupo is None:
        return None
    datos = {
        'id': grupo.pk,
        'nombre': grupo.name,
        'descripcion': grupo.rol_sistema.descripcion,
        'activo': grupo.rol_sistema.activo,
        'es_predeterminado': grupo.rol_sistema.es_predeterminado,
        'funcionalidades': sorted(reglas.funcionalidades_rol(grupo)),
    }
    if con_conteo:
        datos['usuarios'] = grupo.user_set.count()
    return datos


def datos_usuario(usuario, completo=False):
    grupo = rol_de(usuario)
    datos = {
        'id': usuario.pk,
        'username': usuario.username,
        'nombres': usuario.first_name,
        'apellidos': usuario.last_name,
        'email': usuario.email,
        'activo': usuario.is_active,
        'rol': {'id': grupo.pk, 'nombre': grupo.name, 'activo': grupo.rol_sistema.activo} if grupo else None,
        'ultimo_ingreso': usuario.last_login,
    }
    if completo:
        datos['es_superusuario'] = usuario.is_superuser
        datos['funcionalidades'] = sorted(funcionalidades_de(usuario))
        datos['modulos'] = [codigo for codigo in MODULOS if tiene_acceso(usuario, codigo)]
    return datos


def errores_de(form, nombres_api):
    """Errores del formulario con los nombres de campo de la API."""
    errores = {}
    for campo, lista in form.errors.items():
        clave = 'detail' if campo == '__all__' else nombres_api.get(campo, campo)
        errores[clave] = lista if clave != 'detail' else ' '.join(lista)
    return errores


# -------------------------------------------------------------- auth

class LoginView(TokenObtainPairView):
    """401 con "Usuario o contraseña incorrectos." o "Cuenta desactivada."."""
    serializer_class = LoginSerializer


class RenovarView(TokenRefreshView):
    serializer_class = RenovarSerializer


class LogoutView(APIView):
    """Pone el refresh en la lista negra. No exige el access (puede haber
    vencido): basta con un refresh válido."""
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def post(self, request):
        refresh = request.data.get('refresh')
        if not refresh:
            return Response({'detail': 'Envíe el refresh token en el campo "refresh".'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            RefreshToken(refresh).blacklist()
        except TokenError as error:
            raise InvalidToken(str(error))
        return Response({'detail': 'Sesión cerrada. El refresh token ya no sirve.'})


class YoView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return Response(datos_usuario(request.user, completo=True))


# ----------------------------------------------------------- usuarios

# nombre en la API -> nombre en UsuarioForm
CAMPOS_USUARIO = {'username': 'username', 'nombres': 'first_name', 'apellidos': 'last_name',
                  'email': 'email', 'rol': 'rol', 'activo': 'is_active'}


class UsuarioViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['gestionar_usuarios']
    queryset = User.objects.all()

    def list(self, request):
        pagina = self.paginate_queryset(filtrar_usuarios(request.query_params))
        return self.get_paginated_response([datos_usuario(u) for u in pagina])

    def retrieve(self, request, pk=None):
        return Response(datos_usuario(get_object_or_404(User, pk=pk), completo=True))

    def create(self, request):
        datos = {'is_active': True}
        return self.guardar(request, None, datos, status.HTTP_201_CREATED)

    def update(self, request, pk=None):
        usuario = get_object_or_404(User, pk=pk)
        return self.guardar(request, usuario, {'is_active': usuario.is_active}, status.HTTP_200_OK)

    def partial_update(self, request, pk=None):
        usuario = get_object_or_404(User, pk=pk)
        grupo = rol_de(usuario)
        actuales = {'username': usuario.username, 'first_name': usuario.first_name,
                    'last_name': usuario.last_name, 'email': usuario.email,
                    'is_active': usuario.is_active, 'rol': grupo.pk if grupo else None}
        return self.guardar(request, usuario, actuales, status.HTTP_200_OK)

    def guardar(self, request, usuario, datos, codigo):
        for api, campo in CAMPOS_USUARIO.items():
            if api in request.data:
                datos[campo] = request.data[api]
        if request.data.get('password'):
            datos['clave1'] = datos['clave2'] = request.data['password']
        form = UsuarioForm(data=datos, instance=usuario, editor=request.user, bloquear_rol_propio=False)
        if not form.is_valid():
            nombres = {campo: api for api, campo in CAMPOS_USUARIO.items()}
            nombres.update(clave1='password', clave2='password')
            return Response(errores_de(form, nombres), status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_usuario(form.save(), completo=True), status=codigo)

    @action(detail=True, methods=['post'])
    def activar(self, request, pk=None):
        return self.cambiar_estado(request, pk, True)

    @action(detail=True, methods=['post'])
    def desactivar(self, request, pk=None):
        return self.cambiar_estado(request, pk, False)

    def cambiar_estado(self, request, pk, activo):
        usuario = get_object_or_404(User, pk=pk)
        try:
            reglas.cambiar_estado_usuario(request.user, usuario, activo)
        except reglas.ReglaError as error:
            return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_usuario(usuario, completo=True))


# ---------------------------------------------------------------- roles

class RolViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['gestionar_roles']

    def get_queryset(self):
        return roles()

    def list(self, request):
        pagina = self.paginate_queryset(roles().order_by('-rol_sistema__es_predeterminado', 'name'))
        return self.get_paginated_response([datos_rol(g, con_conteo=True) for g in pagina])

    def retrieve(self, request, pk=None):
        return Response(datos_rol(get_object_or_404(roles(), pk=pk), con_conteo=True))

    def create(self, request):
        return self.guardar(request, None, {'activo': True}, status.HTTP_201_CREATED)

    def update(self, request, pk=None):
        grupo = get_object_or_404(roles(), pk=pk)
        return self.guardar(request, grupo, {'activo': grupo.rol_sistema.activo}, status.HTTP_200_OK)

    def partial_update(self, request, pk=None):
        grupo = get_object_or_404(roles(), pk=pk)
        actuales = {'nombre': grupo.name, 'descripcion': grupo.rol_sistema.descripcion,
                    'activo': grupo.rol_sistema.activo,
                    'funcionalidades': sorted(reglas.funcionalidades_rol(grupo))}
        return self.guardar(request, grupo, actuales, status.HTTP_200_OK)

    def guardar(self, request, grupo, datos, codigo):
        for campo in ('nombre', 'descripcion', 'activo', 'funcionalidades'):
            if campo in request.data:
                datos[campo] = request.data[campo]
        form = RolForm(data=datos, grupo=grupo, editor=request.user)
        if not form.is_valid():
            return Response(errores_de(form, {}), status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_rol(form.save(), con_conteo=True), status=codigo)

    def destroy(self, request, pk=None):
        grupo = get_object_or_404(roles(), pk=pk)
        try:
            reglas.eliminar_rol(request.user, grupo)
        except reglas.ReglaError as error:
            return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def activar(self, request, pk=None):
        return self.cambiar_estado(request, pk, True)

    @action(detail=True, methods=['post'])
    def desactivar(self, request, pk=None):
        return self.cambiar_estado(request, pk, False)

    def cambiar_estado(self, request, pk, activo):
        grupo = get_object_or_404(roles(), pk=pk)
        try:
            reglas.cambiar_estado_rol(request.user, grupo, activo)
        except reglas.ReglaError as error:
            return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_rol(grupo, con_conteo=True))


# -------------------------------------------------------- cuestionarios

CAMPOS_CUESTIONARIO = list(CuestionarioForm.Meta.fields)


def datos_cuestionario(cuestionario, con_preguntas=False):
    estado = gestion.disponibilidad(cuestionario)
    datos = {
        'id': cuestionario.pk,
        **{campo: getattr(cuestionario, campo) for campo in CAMPOS_CUESTIONARIO},
        'estado': cuestionario.estado,
        'num_preguntas': cuestionario.items.count(),
        'puntaje_total': gestion.puntaje_total(cuestionario),
        'num_intentos': cuestionario.intentos.count(),
        'disponible': estado.puede,
        'motivo_no_disponible': estado.motivo or None,
    }
    if con_preguntas:
        datos['preguntas'] = datos_items(cuestionario)
        datos['bloqueo_por_intentos'] = gestion.bloqueo_por_intentos(cuestionario) or None
    return datos


def datos_items(cuestionario):
    return [{
        'pregunta': item.pregunta_id,
        'orden': item.orden,
        'enunciado': item.pregunta.enunciado,
        'categoria': item.pregunta.categoria.nombre,
        'tipo': item.pregunta.tipo,
        'puntaje_personalizado': item.puntaje_personalizado,
        'puntaje': item.puntaje,
    } for item in CuestionarioPregunta.objects.filter(cuestionario=cuestionario)
              .select_related('pregunta__categoria').order_by('orden')]


class CuestionarioViewSet(viewsets.GenericViewSet):
    """CRUD de cuestionarios y de sus preguntas. Fechas en hora de Colombia,
    formato ISO sin zona: "2026-11-02T08:00"."""
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    queryset = Cuestionario.objects.all()

    def cuestionario(self, pk):
        """Solo los cuestionarios del usuario (el administrador ve todos);
        uno ajeno responde 404, sin revelar que existe."""
        return get_object_or_404(acceso.cuestionarios_visibles(self.request.user), pk=pk)

    def get_funcionalidades(self):
        if self.action == 'iniciar':
            return ['presentar_evaluaciones']
        if self.action == 'disponibilidad':
            return ['configurar_cuestionarios', 'presentar_evaluaciones']
        return ['configurar_cuestionarios']

    def regla(self, funcion, *args):
        """Ejecuta una regla de gestion_cuestionarios. Devuelve una respuesta
        400 con el motivo si no se cumple, o None si todo salió bien."""
        try:
            funcion(*args)
        except gestion.ReglaCuestionario as error:
            return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return None

    def list(self, request):
        gestion.actualizar_estados()
        cuestionarios = acceso.cuestionarios_visibles(request.user).order_by('-fecha_apertura', '-id')
        if request.query_params.get('estado') in Cuestionario.Estado.values:
            cuestionarios = cuestionarios.filter(estado=request.query_params['estado'])
        if request.query_params.get('q'):
            cuestionarios = cuestionarios.filter(nombre__icontains=request.query_params['q'])
        pagina = self.paginate_queryset(cuestionarios)
        return self.get_paginated_response([datos_cuestionario(c) for c in pagina])

    def retrieve(self, request, pk=None):
        return Response(datos_cuestionario(self.cuestionario(pk), con_preguntas=True))

    def create(self, request):
        return self.guardar(request, None, status.HTTP_201_CREATED)

    def update(self, request, pk=None):
        return self.guardar(request, self.cuestionario(pk), status.HTTP_200_OK)

    def partial_update(self, request, pk=None):
        return self.update(request, pk)

    def guardar(self, request, cuestionario, codigo):
        datos = {}
        if cuestionario is not None:  # se parte de los valores actuales
            for campo in CAMPOS_CUESTIONARIO:
                valor = getattr(cuestionario, campo)
                datos[campo] = valor.strftime('%Y-%m-%dT%H:%M') if campo.startswith('fecha_') else valor
        for campo in CAMPOS_CUESTIONARIO:
            if campo in request.data:
                datos[campo] = request.data[campo]
        form = CuestionarioForm(data=datos, instance=cuestionario)
        if not form.is_valid():
            return Response(errores_de(form, {}), status=status.HTTP_400_BAD_REQUEST)
        guardado = form.save()
        acceso.crear_configuracion(guardado, request.user)  # el dueño es quien lo crea
        gestion.actualizar_estados()
        guardado.refresh_from_db()
        return Response(datos_cuestionario(guardado, con_preguntas=True), status=codigo)

    def destroy(self, request, pk=None):
        cuestionario = self.cuestionario(pk)
        if cuestionario.intentos.exists() or cuestionario.importaciones.exists():
            return Response({'detail': 'El cuestionario tiene intentos o importaciones registradas y no se puede '
                                       'borrar. Desactívelo (CERRADO).'}, status=status.HTTP_400_BAD_REQUEST)
        cuestionario.delete()  # sus filas de cuestionario_preguntas se borran en cascada
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get', 'post'])
    def preguntas(self, request, pk=None):
        """GET: preguntas en orden. POST {"preguntas": [ids]} agrega al final;
        POST {"orden": [ids]} reordena todas."""
        cuestionario = self.cuestionario(pk)
        if request.method == 'POST':
            if 'orden' in request.data:
                error = self.regla(gestion.reordenar, cuestionario, request.data.get('orden') or [])
            else:
                ids = [p for p in request.data.get('preguntas') or [] if str(p).isdigit()]
                if not ids:
                    return Response({'detail': 'Envíe "preguntas": [ids] o "orden": [ids].'},
                                    status=status.HTTP_400_BAD_REQUEST)
                error = self.regla(gestion.agregar, cuestionario, ids)
            if error:
                return error
        return Response(datos_items(cuestionario))

    @action(detail=True, methods=['patch', 'delete'], url_path='preguntas/(?P<pregunta_id>[0-9]+)')
    def pregunta(self, request, pk=None, pregunta_id=None):
        """PATCH {"puntaje_personalizado": n|null} o {"mover": "subir"|"bajar"}; DELETE quita."""
        cuestionario = self.cuestionario(pk)
        if request.method == 'DELETE':
            error = self.regla(gestion.quitar, cuestionario, pregunta_id)
        elif 'mover' in request.data:
            error = self.regla(gestion.mover, cuestionario, pregunta_id, request.data['mover'])
        elif 'puntaje_personalizado' in request.data:
            error = self.regla(gestion.cambiar_puntaje, cuestionario, pregunta_id,
                               request.data['puntaje_personalizado'])
        else:
            return Response({'detail': 'Envíe "puntaje_personalizado" o "mover".'},
                            status=status.HTTP_400_BAD_REQUEST)
        return error or Response(datos_items(cuestionario))

    @action(detail=True, methods=['post'])
    def activar(self, request, pk=None):
        cuestionario = self.cuestionario(pk)
        return self.regla(gestion.activar, cuestionario) or Response(datos_cuestionario(cuestionario))

    @action(detail=True, methods=['post'])
    def desactivar(self, request, pk=None):
        """{"estado": "CERRADO"} (por defecto) o {"estado": "BORRADOR"}."""
        cuestionario = self.cuestionario(pk)
        estado = request.data.get('estado', Cuestionario.Estado.CERRADO)
        return self.regla(gestion.desactivar, cuestionario, estado) or Response(datos_cuestionario(cuestionario))

    @action(detail=True, methods=['get'])
    def disponibilidad(self, request, pk=None):
        gestion.actualizar_estados()
        cuestionario = get_object_or_404(Cuestionario, pk=pk)
        codigo = request.user.username if tiene_alguna(request.user, ['presentar_evaluaciones']) else None
        estado = gestion.disponibilidad(cuestionario, codigo_participante=codigo)
        return Response({'cuestionario': cuestionario.pk, 'estado': cuestionario.estado,
                         'disponible': estado.puede, 'motivo': estado.motivo or None,
                         'ahora': gestion.ahora_colombia()})

    @action(detail=True, methods=['post'])
    def iniciar(self, request, pk=None):
        """Inicia un intento del estudiante. Se valida en Django antes de
        insertar; si no se puede (o MariaDB lo rechaza), 409 con el motivo."""
        cuestionario = get_object_or_404(Cuestionario, pk=pk)
        try:
            intento = gestion.iniciar_intento(cuestionario, request.user, clave=request.data.get('clave'))
        except gestion.ClaveIncorrecta as error:
            return Response({'detail': str(error)}, status=status.HTTP_403_FORBIDDEN)
        except gestion.ReglaCuestionario as error:
            return Response({'detail': str(error)}, status=status.HTTP_409_CONFLICT)
        return Response({'intento': intento.pk, 'numero_intento': intento.numero_intento,
                         'fecha_inicio': intento.fecha_inicio, 'fecha_vencimiento': intento.fecha_vencimiento,
                         'preguntas': intento.respuestas.count()}, status=status.HTTP_201_CREATED)


class EstudianteCuestionarioViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['presentar_evaluaciones']

    def list(self, request):
        ahora = gestion.ahora_colombia()
        gestion.actualizar_estados(ahora)
        codigo = request.user.username
        intentos = Intento.objects.filter(codigo_participante=codigo)
        # Misma regla que el panel: fechas, intentos restantes y cursos asignados
        disponibles = acceso.cuestionarios_para_estudiante(request.user, ahora)

        data = []
        for c in disponibles:
            usados_c = c.intentos_usados
            restantes = c.intentos_restantes
            en_curso = intentos.filter(cuestionario=c, estado=Intento.Estado.EN_CURSO).first()
            if en_curso:
                gestion.verificar_y_expirar(en_curso, ahora)
                if en_curso.estado != Intento.Estado.EN_CURSO:
                    en_curso = None
            data.append({
                'id': c.pk,
                'nombre': c.nombre,
                'descripcion': c.descripcion,
                'fecha_apertura': c.fecha_apertura,
                'fecha_cierre': c.fecha_cierre,
                'tiempo_limite_minutos': c.tiempo_limite_minutos,
                'intentos_permitidos': c.intentos_permitidos,
                'intentos_usados': usados_c,
                'intentos_restantes': restantes,
                'calificacion_maxima': c.calificacion_maxima,
                'calificacion_aprobacion': c.calificacion_aprobacion,
                'intento_en_curso': en_curso.pk if en_curso else None,
                'requiere_clave': c.requiere_clave,
            })
        return Response(data)


def datos_intento(intento, detallado=False, ver_nota=True):
    """ver_nota=False: el estudiante no ve nota ni correctas (el cuestionario
    oculta el resultado); solo la confirmación de su entrega."""
    gestion.verificar_y_expirar(intento)
    cuestionario = intento.cuestionario
    terminado = intento.estado != Intento.Estado.EN_CURSO
    revision = terminado and cuestionario.permitir_revision and ver_nota
    nota = terminado and ver_nota
    respuestas_qs = intento.respuestas.select_related('pregunta__categoria', 'opcion').order_by('orden_presentacion')

    respuestas_data = []
    for r in respuestas_qs:
        p = r.pregunta
        opciones_list = gestion.opciones_en_orden(intento, p)

        opciones_data = []
        for op in opciones_list:
            op_dict = {
                'id': op.pk,
                'letra': op.letra,
                'texto': op.texto,
            }
            if revision:
                op_dict['es_correcta'] = op.es_correcta
            opciones_data.append(op_dict)

        r_dict = {
            'id': r.pk,
            'pregunta': {
                'id': p.pk,
                'enunciado': p.enunciado,
                'texto_base': p.texto_base,
                'tipo': p.tipo,
                'puntaje': r.puntaje_posible,
            },
            'orden_presentacion': r.orden_presentacion,
            'opcion_seleccionada': r.opcion_id,
            'marcada_revision': r.marcada_revision,
            'opciones': opciones_data,
        }
        if revision:
            r_dict['es_correcta'] = r.es_correcta
            r_dict['puntaje_obtenido'] = r.puntaje_obtenido
            r_dict['pregunta']['retroalimentacion'] = p.retroalimentacion
        respuestas_data.append(r_dict)

    return {
        'id': intento.pk,
        'cuestionario': cuestionario.pk,
        'nombre_cuestionario': cuestionario.nombre,
        'numero_intento': intento.numero_intento,
        'estado': intento.estado,
        'fecha_inicio': intento.fecha_inicio,
        'fecha_vencimiento': intento.fecha_vencimiento,
        'fecha_fin': intento.fecha_fin,
        'duracion_segundos': intento.duracion_segundos,
        'puntaje_total': intento.puntaje_total,
        'puntaje_obtenido': intento.puntaje_obtenido if nota else None,
        'calificacion': intento.calificacion if nota else None,
        'calificacion_maxima': cuestionario.calificacion_maxima,
        'calificacion_aprobacion': cuestionario.calificacion_aprobacion,
        'aprobado': intento.aprobado if nota else None,
        'permitir_revision': cuestionario.permitir_revision,
        'resultado_visible': ver_nota,
        'preguntas_respondidas': sum(1 for r in respuestas_data if r['opcion_seleccionada']),
        'mensaje': (None if ver_nota or not terminado
                    else 'Tu entrega fue registrada; el resultado se publicará más adelante.'),
        'respuestas': respuestas_data,
    }


def datos_resultado(intento, ver_nota=True):
    gestion.verificar_y_expirar(intento)
    return datos_intento(intento, detallado=True, ver_nota=ver_nota)


class IntentoViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    queryset = Intento.objects.all()

    def get_funcionalidades(self):
        if self.action in ('create', 'responder', 'finalizar'):
            return ['presentar_evaluaciones']
        return ['presentar_evaluaciones', 'consultar_resultados', 'ver_calificacion_propia']

    def get_object_seguro(self, pk, solo_propietario=False):
        """Intento del usuario. Quien consulta resultados puede VER intentos
        ajenos, pero responder y finalizar es solo del dueño."""
        intento = get_object_or_404(Intento.objects.select_related('cuestionario'), pk=pk)
        usuario = self.request.user
        es_propietario = (intento.codigo_participante == usuario.username)
        tiene_resultado = (tiene_alguna(usuario, ['consultar_resultados']) and not solo_propietario
                           and acceso.puede_gestionar(usuario, intento.cuestionario))
        if not (es_propietario or tiene_resultado):
            raise Http404('Intento no encontrado.')
        gestion.verificar_y_expirar(intento)
        return intento

    def create(self, request):
        cuestionario_id = request.data.get('cuestionario')
        if not cuestionario_id:
            return Response({'detail': 'Envíe el id del cuestionario en "cuestionario".'},
                            status=status.HTTP_400_BAD_REQUEST)
        cuestionario = get_object_or_404(Cuestionario, pk=cuestionario_id)
        usuario = request.user
        ahora = gestion.ahora_colombia()
        gestion.actualizar_estados(ahora)
        en_curso = Intento.objects.filter(
            cuestionario=cuestionario, codigo_participante=usuario.username, estado=Intento.Estado.EN_CURSO
        ).first()
        if en_curso:
            gestion.verificar_y_expirar(en_curso, ahora)
            if en_curso.estado == Intento.Estado.EN_CURSO:
                return Response(datos_intento(en_curso, detallado=True), status=status.HTTP_200_OK)

        try:
            intento = gestion.iniciar_intento(cuestionario, usuario, ahora, clave=request.data.get('clave'))
        except gestion.ClaveIncorrecta as error:
            return Response({'detail': str(error)}, status=status.HTTP_403_FORBIDDEN)
        except gestion.ReglaCuestionario as error:
            return Response({'detail': str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(datos_intento(intento, detallado=True), status=status.HTTP_201_CREATED)

    def ver_nota(self, intento):
        return acceso.nota_visible_para(self.request.user, intento)

    def retrieve(self, request, pk=None):
        intento = self.get_object_seguro(pk)
        return Response(datos_intento(intento, detallado=True, ver_nota=self.ver_nota(intento)))

    @action(detail=True, methods=['post'])
    def responder(self, request, pk=None):
        intento = self.get_object_seguro(pk, solo_propietario=True)
        pregunta_id = request.data.get('pregunta')
        opcion_id = request.data.get('opcion')
        marcada_revision = request.data.get('marcada_revision')
        if not pregunta_id:
            return Response({'detail': 'Envíe "pregunta".'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            gestion.responder_pregunta(intento, pregunta_id, opcion_id, marcada_revision)
        except gestion.ReglaCuestionario as error:
            return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_intento(intento, detallado=True))

    @action(detail=True, methods=['post'])
    def finalizar(self, request, pk=None):
        intento = self.get_object_seguro(pk, solo_propietario=True)
        # Idempotente: un segundo envío devuelve la misma entrega (sin recalcular)
        intento = gestion.finalizar_intento(intento)
        datos = datos_resultado(intento, ver_nota=self.ver_nota(intento))
        datos['ya_entregado'] = intento.ya_entregado
        return Response(datos)

    @action(detail=True, methods=['get'])
    def resultado(self, request, pk=None):
        intento = self.get_object_seguro(pk)
        if intento.estado == Intento.Estado.EN_CURSO:
            return Response({'detail': 'El intento aún está en curso.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(datos_resultado(intento, ver_nota=self.ver_nota(intento)))
