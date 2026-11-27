"""
Documentación OpenAPI de las vistas de api.py (anteriores al parcial).

Se aplica desde aquí con extend_schema_view para no tocar su lógica: cada
acción recibe tag, resumen, operationId, parámetro {id} y respuestas
genéricas (JSON). POST /api/intentos/ se documenta en detalle porque es una de
las seis operaciones del parcial. Se importa en urls_api.py.
"""
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view, inline_serializer,
)
from rest_framework import serializers

from . import api
from .api_rest import R401, R403, R404, ERROR


class JWTCuentaActivaScheme(OpenApiAuthenticationExtension):
    """La autenticación propia (JWT + cuenta activa) es un JWT Bearer:
    así funciona el botón Authorize de Swagger."""
    target_class = 'cuestionarios.autenticacion_jwt.JWTCuentaActivaAuthentication'
    name = 'jwtAuth'

    def get_security_definition(self, auto_schema):
        return {'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'JWT',
                'description': 'Pegue solo el token "access" de POST /api/token/.'}


ID = OpenApiParameter('id', OpenApiTypes.INT, OpenApiParameter.PATH, description='Identificador.')
JSON = OpenApiTypes.OBJECT


def _accion(tag, operacion, resumen, detalle=False, cuerpo=False, codigo=200, extra=()):
    respuestas = {codigo: OpenApiResponse(JSON, description='JSON con el recurso o la lista.'),
                  401: R401, 403: R403}
    if detalle:
        respuestas[404] = R404
    if cuerpo:
        respuestas[400] = OpenApiResponse(JSON, description='Errores de validación por campo.')
    return extend_schema(tags=[tag], summary=resumen, operation_id=operacion,
                         parameters=([ID] if detalle else []) + list(extra),
                         request=JSON if cuerpo else None, responses=respuestas)


def documentar(clase, tag, prefijo, acciones):
    """acciones: {accion: (resumen, detalle, cuerpo, código)}"""
    extend_schema_view(**{
        accion: _accion(tag, f'{prefijo}_{accion}', resumen, detalle, cuerpo, codigo)
        for accion, (resumen, detalle, cuerpo, codigo) in acciones.items()
    })(clase)


# ------------------------------------------------------------- autenticación

TOKENS = inline_serializer('Tokens', {'access': serializers.CharField(), 'refresh': serializers.CharField()})
extend_schema_view(post=extend_schema(
    tags=['Autenticación'], summary='Obtener token (login)',
    description='Usuario (código) o correo y contraseña. Devuelve `access` (15 min) y `refresh` (1 día).',
    responses={200: TOKENS, 401: OpenApiResponse(ERROR, description='Credenciales incorrectas o cuenta desactivada.')},
    examples=[OpenApiExample('Docente', request_only=True, value={'username': 'DOC-DEMO', 'password': '********'})],
))(api.LoginView)
extend_schema_view(post=extend_schema(
    tags=['Autenticación'], summary='Renovar el access',
    description='Envía el `refresh`; devuelve un `access` y un `refresh` nuevos (el anterior queda en la lista negra).',
    responses={200: TOKENS, 401: OpenApiResponse(ERROR, description='Refresh inválido, vencido o revocado.')},
))(api.RenovarView)
extend_schema_view(post=extend_schema(
    tags=['Autenticación'], summary='Cerrar sesión (revocar el refresh)', auth=[],
    request=inline_serializer('Logout', {'refresh': serializers.CharField()}),
    responses={200: ERROR, 400: OpenApiResponse(ERROR, description='Falta el refresh.'), 401: R401},
))(api.LogoutView)
extend_schema_view(get=extend_schema(
    tags=['Autenticación'], summary='Usuario actual', description='Datos, rol, funcionalidades y módulos.',
    responses={200: OpenApiResponse(JSON, description='Usuario con su rol.'), 401: R401},
))(api.YoView)

# ------------------------------------------------------------------ admin

documentar(api.UsuarioViewSet, 'Usuarios y roles', 'usuarios', {
    'list': ('Listar usuarios', False, False, 200), 'retrieve': ('Ver un usuario', True, False, 200),
    'create': ('Crear usuario', False, True, 201), 'update': ('Reemplazar usuario', True, True, 200),
    'partial_update': ('Editar usuario', True, True, 200), 'activar': ('Activar usuario', True, False, 200),
    'desactivar': ('Desactivar usuario', True, False, 200),
})
documentar(api.RolViewSet, 'Usuarios y roles', 'roles', {
    'list': ('Listar roles', False, False, 200), 'retrieve': ('Ver un rol', True, False, 200),
    'create': ('Crear rol', False, True, 201), 'update': ('Reemplazar rol', True, True, 200),
    'partial_update': ('Editar rol', True, True, 200), 'destroy': ('Borrar rol', True, False, 204),
    'activar': ('Activar rol', True, False, 200), 'desactivar': ('Desactivar rol', True, False, 200),
})

# ---------------------------------------------------------- cuestionarios

documentar(api.CuestionarioViewSet, 'Cuestionarios', 'cuestionarios', {
    'list': ('Listar mis cuestionarios', False, False, 200), 'retrieve': ('Ver un cuestionario', True, False, 200),
    'create': ('Crear cuestionario (queda en BORRADOR)', False, True, 201),
    'update': ('Reemplazar cuestionario', True, True, 200),
    'partial_update': ('Editar cuestionario', True, True, 200),
    'destroy': ('Borrar cuestionario sin intentos', True, False, 204),
    'activar': ('Activar (DISPONIBLE o PROGRAMADO)', True, False, 200),
    'desactivar': ('Desactivar (BORRADOR o CERRADO)', True, False, 200),
    'disponibilidad': ('¿Se puede presentar ahora?', True, False, 200),
    'iniciar': ('Iniciar un intento (estudiante)', True, False, 201),
})
PREGUNTA_ID = OpenApiParameter('pregunta_id', OpenApiTypes.INT, OpenApiParameter.PATH)
RESPUESTAS_ITEM = {200: JSON, 400: JSON, 401: R401, 403: R403, 404: R404}
extend_schema_view(
    preguntas=[
        extend_schema(methods=['GET'], tags=['Cuestionarios'], summary='Preguntas del cuestionario',
                      operation_id='cuestionarios_preguntas_list', parameters=[ID],
                      responses={200: JSON, 401: R401, 403: R403, 404: R404}),
        extend_schema(methods=['POST'], tags=['Cuestionarios'], summary='Agregar preguntas al cuestionario',
                      operation_id='cuestionarios_preguntas_agregar', parameters=[ID], request=JSON,
                      responses=RESPUESTAS_ITEM),
    ],
    pregunta=[
        extend_schema(methods=['PATCH'], tags=['Cuestionarios'], summary='Cambiar el puntaje de una pregunta',
                      operation_id='cuestionarios_pregunta_puntaje', parameters=[ID, PREGUNTA_ID], request=JSON,
                      responses=RESPUESTAS_ITEM),
        extend_schema(methods=['DELETE'], tags=['Cuestionarios'], summary='Quitar una pregunta del cuestionario',
                      operation_id='cuestionarios_pregunta_quitar', parameters=[ID, PREGUNTA_ID],
                      responses=RESPUESTAS_ITEM),
    ],
)(api.CuestionarioViewSet)
documentar(api.EstudianteCuestionarioViewSet, 'Intentos', 'estudiante_cuestionarios', {
    'list': ('Cuestionarios que el estudiante puede presentar (formato anterior)', False, False, 200),
})

# --------------------------------------------------------------- intentos

INTENTO_ENTRADA = inline_serializer('NuevoIntento', {
    'cuestionario': serializers.IntegerField(help_text='id del cuestionario (de GET /api/simulacros/).'),
    'clave': serializers.CharField(required=False, help_text='Contraseña de la evaluación, si la tiene.'),
})
extend_schema_view(
    create=extend_schema(
        tags=['Intentos'], summary='Registrar (iniciar) un intento', operation_id='intentos_create',
        description=('Solo **presentar_evaluaciones** (estudiante). Usa `gestion_cuestionarios.iniciar_intento`, '
                     'que valida: estado DISPONIBLE, apertura ≤ ahora < cierre, intentos restantes, curso '
                     'asignado (si tiene) y contraseña con `check_password`. Si el estudiante ya tiene un intento '
                     'EN CURSO de ese cuestionario, lo devuelve (200) en lugar de crear otro.\n\n'
                     'La respuesta trae las preguntas **sin** indicar cuál es la correcta.'),
        request=INTENTO_ENTRADA,
        responses={
            201: OpenApiResponse(JSON, description='Intento creado con sus preguntas.'),
            200: OpenApiResponse(JSON, description='Ya tenía un intento en curso: se devuelve ese.'),
            400: OpenApiResponse(ERROR, description='Falta el campo cuestionario.'),
            401: R401,
            403: OpenApiResponse(ERROR, description='Rol sin presentar_evaluaciones, o contraseña incorrecta.'),
            404: R404,
            409: OpenApiResponse(ERROR, description='Cerrado, fuera de fechas, sin intentos o de otro curso.'),
        },
        examples=[
            OpenApiExample('Con contraseña', request_only=True, value={'cuestionario': 7, 'clave': 'Simulacro-2026'}),
            OpenApiExample('Creado', response_only=True, status_codes=['201'], value={
                'id': 31, 'cuestionario': 7, 'nombre_cuestionario': 'Simulacro E2E', 'numero_intento': 1,
                'estado': 'EN_CURSO', 'fecha_inicio': '2026-11-27T09:00:00', 'fecha_vencimiento': '2026-11-27T09:30:00',
                'calificacion': None, 'respuestas': [{'id': 301, 'pregunta': {'id': 12, 'enunciado': '¿…?',
                                                                             'tipo': 'MULTIPLE', 'puntaje': '1.00'},
                                                     'opcion_seleccionada': None, 'opciones': [
                                                         {'id': 41, 'letra': 'A', 'texto': '20'}]}]}),
            OpenApiExample('Contraseña incorrecta', response_only=True, status_codes=['403'],
                           value={'detail': 'La contraseña de la evaluación no es correcta.'}),
            OpenApiExample('Sin intentos', response_only=True, status_codes=['409'],
                           value={'detail': 'Ya usó los 1 intentos permitidos.'}),
        ]),
    retrieve=_accion('Intentos', 'intentos_retrieve', 'Ver un intento (dueño o docente del cuestionario)', True),
    responder=_accion('Intentos', 'intentos_responder', 'Responder una pregunta del intento', True, True),
    finalizar=_accion('Intentos', 'intentos_finalizar', 'Finalizar el intento (idempotente)', True),
    resultado=_accion('Intentos', 'intentos_resultado', 'Resultado del intento terminado', True),
)(api.IntentoViewSet)
