"""
API REST del parcial final, documentada con OpenAPI (drf-spectacular).

    GET   /api/simulacros/        cuestionarios para el usuario según su rol
    GET   /api/preguntas/         banco de preguntas (docente / administrador)
    GET   /api/preguntas/{id}/    una pregunta
    PATCH /api/preguntas/{id}/    actualizar una pregunta
    POST  /api/intentos/          registrar un intento (en api.IntentoViewSet)
    GET   /api/resultados/        intentos terminados según el rol
    GET   /api/reportes/          módulo de reportes (mismos filtros y consultas)

No hay lógica nueva de negocio: se reutilizan evaluaciones/acceso.py
(propiedad y visibilidad), PreguntaForm + OpcionFormSet + views.guardar_pregunta
(validaciones, hash_unico y orden de guardado), y reportes/filtros.py +
consultas.py (las mismas cifras que la pantalla de reportes).

Autenticación: 'Authorization: Bearer <access>' (POST /api/token/).
"""
from decimal import Decimal

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.html import strip_tags
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view, inline_serializer,
)
from rest_framework import serializers, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from evaluaciones import acceso
from evaluaciones.models import DetallePregunta

from .api import TieneFuncionalidad
from .forms import OpcionFormSet, PreguntaForm
from .models import Intento, Pregunta
from .permisos import tiene_alguna
from .reportes import consultas
from .reportes.filtros import CONSULTAS, filas_de_consulta, leer_filtros
from .utils import LETRAS
from .views import guardar_pregunta

GESTION = ['configurar_cuestionarios', 'consultar_resultados']

# ----------------------------------------------------------- documentación

ERROR = inline_serializer('Error', {'detail': serializers.CharField()})
R401 = OpenApiResponse(ERROR, description='Sin token, token vencido o inválido.', examples=[
    OpenApiExample('Sin token', value={'detail': 'Las credenciales de autenticación no se proveyeron.'})])
R403 = OpenApiResponse(ERROR, description='El rol no tiene la funcionalidad (o el recurso es de otro docente).',
                       examples=[OpenApiExample('Sin permiso', value={
                           'detail': 'Su rol no tiene permiso para usar esta funcionalidad.'})])
R404 = OpenApiResponse(ERROR, description='No existe o no es visible para el usuario.',
                       examples=[OpenApiExample('No encontrado', value={'detail': 'No encontrado.'})])


def paginado(nombre, item):
    return inline_serializer(nombre, {
        'count': serializers.IntegerField(), 'next': serializers.URLField(allow_null=True),
        'previous': serializers.URLField(allow_null=True), 'results': item(many=True)})


PAGINA = OpenApiParameter('page', OpenApiTypes.INT, description='Página (20 resultados por página).')


class SimulacroSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nombre = serializers.CharField()
    descripcion = serializers.CharField(allow_null=True)
    estado = serializers.CharField()
    fecha_apertura = serializers.DateTimeField()
    fecha_cierre = serializers.DateTimeField()
    tiempo_limite_minutos = serializers.IntegerField()
    intentos_permitidos = serializers.IntegerField()
    calificacion_maxima = serializers.DecimalField(max_digits=5, decimal_places=2)
    calificacion_aprobacion = serializers.DecimalField(max_digits=5, decimal_places=2)
    num_preguntas = serializers.IntegerField()
    intentos_usados = serializers.IntegerField(required=False, help_text='Solo para el estudiante.')
    intentos_restantes = serializers.IntegerField(required=False, help_text='Solo para el estudiante.')
    requiere_clave = serializers.BooleanField(required=False, help_text='Solo para el estudiante.')
    dueno = serializers.CharField(required=False, allow_null=True, help_text='Solo docente/administrador.')


class OpcionSerializer(serializers.Serializer):
    letra = serializers.CharField()
    texto = serializers.CharField()
    es_correcta = serializers.BooleanField()


class PreguntaSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    categoria = inline_serializer('Eje', {'id': serializers.IntegerField(), 'nombre': serializers.CharField()})
    tipo = serializers.ChoiceField(choices=Pregunta.Tipo.choices)
    texto_base = serializers.CharField(allow_null=True)
    enunciado = serializers.CharField()
    retroalimentacion = serializers.CharField(allow_null=True)
    puntaje = serializers.DecimalField(max_digits=6, decimal_places=2)
    dificultad = serializers.CharField(allow_blank=True)
    activa = serializers.BooleanField()
    hash_unico = serializers.CharField()
    respuestas_registradas = serializers.IntegerField()
    opciones = OpcionSerializer(many=True)


class PreguntaPatchSerializer(serializers.Serializer):
    """Solo los campos que se envían cambian; el resto conserva su valor."""
    categoria = serializers.IntegerField(required=False, help_text='id de la categoría (eje temático).')
    tipo = serializers.ChoiceField(choices=Pregunta.Tipo.choices, required=False)
    texto_base = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    enunciado = serializers.CharField(required=False)
    retroalimentacion = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    puntaje = serializers.DecimalField(max_digits=6, decimal_places=2, required=False)
    dificultad = serializers.ChoiceField(choices=[('', 'Sin indicar')] + DetallePregunta.Dificultad.choices,
                                         required=False)
    opciones = serializers.ListField(child=serializers.CharField(allow_blank=True), max_length=4, required=False,
                                     help_text='Textos de A, B, C y D en orden ("" quita la opción).')
    respuesta_correcta = serializers.ChoiceField(choices=LETRAS, required=False)


class ResultadoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    cuestionario = serializers.IntegerField()
    nombre_cuestionario = serializers.CharField()
    codigo_participante = serializers.CharField()
    nombre_participante = serializers.CharField()
    numero_intento = serializers.IntegerField()
    estado = serializers.CharField()
    fecha_inicio = serializers.DateTimeField()
    fecha_fin = serializers.DateTimeField(allow_null=True)
    calificacion = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    calificacion_maxima = serializers.DecimalField(max_digits=5, decimal_places=2)
    nota_5 = serializers.DecimalField(max_digits=4, decimal_places=2, allow_null=True,
                                      help_text='Nota en escala 0 a 5 (misma regla de los reportes).')
    aprobado = serializers.BooleanField(allow_null=True)
    mensaje = serializers.CharField(allow_null=True)


# --------------------------------------------------------------- simulacros

@extend_schema_view(list=extend_schema(
    tags=['Simulacros'], summary='Simulacros disponibles para el usuario',
    description=('**Estudiante** (presentar_evaluaciones): los que puede presentar ahora: DISPONIBLE, dentro de '
                 'fechas, con preguntas, con intentos restantes y, si tiene cursos asignados, solo si está '
                 'matriculado (`evaluaciones.acceso.cuestionarios_para_estudiante`).\n\n'
                 '**Docente** (configurar_cuestionarios o consultar_resultados): sus cuestionarios. '
                 '**Administrador**: todos.'),
    parameters=[OpenApiParameter('estado', OpenApiTypes.STR, enum=['BORRADOR', 'PROGRAMADO', 'DISPONIBLE', 'CERRADO'],
                                 description='Solo docente/administrador.'), PAGINA],
    responses={200: paginado('SimulacrosPaginados', SimulacroSerializer), 401: R401, 403: R403},
    examples=[OpenApiExample('Estudiante', response_only=True, value={
        'count': 1, 'next': None, 'previous': None, 'results': [{
            'id': 7, 'nombre': 'Simulacro E2E', 'descripcion': '', 'estado': 'DISPONIBLE',
            'fecha_apertura': '2026-11-27T08:00:00', 'fecha_cierre': '2026-11-28T18:00:00',
            'tiempo_limite_minutos': 30, 'intentos_permitidos': 1, 'calificacion_maxima': '5.00',
            'calificacion_aprobacion': '3.00', 'num_preguntas': 10, 'intentos_usados': 0,
            'intentos_restantes': 1, 'requiere_clave': True}]})],
))
class SimulacroViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['presentar_evaluaciones'] + GESTION
    serializer_class = SimulacroSerializer

    def list(self, request):
        usuario = request.user
        if tiene_alguna(usuario, GESTION):
            cuestionarios = (acceso.cuestionarios_visibles(usuario).select_related('configuracion__creado_por')
                             .annotate(num_preguntas=Count('items')).order_by('-fecha_apertura', '-id'))
            if request.query_params.get('estado'):
                cuestionarios = cuestionarios.filter(estado=request.query_params['estado'])
            pagina = self.paginate_queryset(cuestionarios)
            return self.get_paginated_response([self._de_gestion(c) for c in pagina])
        from .gestion_cuestionarios import actualizar_estados, ahora_colombia
        ahora = ahora_colombia()
        actualizar_estados(ahora)
        pagina = self.paginate_queryset(acceso.cuestionarios_para_estudiante(usuario, ahora))
        return self.get_paginated_response([self._de_estudiante(c) for c in pagina])

    @staticmethod
    def _base(c):
        return {'id': c.pk, 'nombre': c.nombre, 'descripcion': c.descripcion, 'estado': c.estado,
                'fecha_apertura': c.fecha_apertura, 'fecha_cierre': c.fecha_cierre,
                'tiempo_limite_minutos': c.tiempo_limite_minutos, 'intentos_permitidos': c.intentos_permitidos,
                'calificacion_maxima': c.calificacion_maxima, 'calificacion_aprobacion': c.calificacion_aprobacion,
                'num_preguntas': c.num_preguntas}

    def _de_estudiante(self, c):
        return {**self._base(c), 'intentos_usados': c.intentos_usados, 'intentos_restantes': c.intentos_restantes,
                'requiere_clave': c.requiere_clave}

    def _de_gestion(self, c):
        configuracion = getattr(c, 'configuracion', None)
        dueno = configuracion.creado_por if configuracion else None
        return {**self._base(c), 'dueno': dueno.username if dueno else None}


# ---------------------------------------------------------------- preguntas

def datos_pregunta(pregunta):
    return {
        'id': pregunta.pk,
        'categoria': {'id': pregunta.categoria_id, 'nombre': pregunta.categoria.nombre},
        'tipo': pregunta.tipo, 'texto_base': pregunta.texto_base, 'enunciado': pregunta.enunciado,
        'retroalimentacion': pregunta.retroalimentacion, 'puntaje': pregunta.puntaje,
        'dificultad': DetallePregunta.de(pregunta), 'activa': pregunta.activa, 'hash_unico': pregunta.hash_unico,
        'respuestas_registradas': pregunta.respuestas.count(),
        'opciones': [{'letra': o.letra, 'texto': o.texto, 'es_correcta': o.es_correcta}
                     for o in pregunta.opciones.order_by('letra')],
    }


CAMPOS_PREGUNTA = ['categoria', 'tipo', 'texto_base', 'enunciado', 'retroalimentacion', 'puntaje', 'dificultad']
EJEMPLO_PREGUNTA = {
    'id': 12, 'categoria': {'id': 2, 'nombre': 'Razonamiento cuantitativo'}, 'tipo': 'MULTIPLE', 'texto_base': None,
    'enunciado': '¿Cuánto es el 20 % de 150?', 'retroalimentacion': '150 x 20 / 100 = 30.', 'puntaje': '1.00',
    'dificultad': 'BAJA', 'activa': True, 'hash_unico': '5f1c…', 'respuestas_registradas': 0,
    'opciones': [{'letra': 'A', 'texto': '20', 'es_correcta': False}, {'letra': 'B', 'texto': '30', 'es_correcta': True},
                 {'letra': 'C', 'texto': '35', 'es_correcta': False}, {'letra': 'D', 'texto': '15', 'es_correcta': False}],
}


@extend_schema_view(
    list=extend_schema(
        tags=['Preguntas'], summary='Banco de preguntas',
        description='Preguntas del banco con sus opciones. Requiere **gestionar_preguntas** (docente o '
                    'administrador); un estudiante recibe 403.',
        parameters=[
            OpenApiParameter('eje', OpenApiTypes.INT, description='id de la categoría (eje temático).'),
            OpenApiParameter('tipo', OpenApiTypes.STR, enum=list(Pregunta.Tipo.values)),
            OpenApiParameter('q', OpenApiTypes.STR, description='Busca en el enunciado y el texto base.'),
            OpenApiParameter('activa', OpenApiTypes.BOOL), PAGINA],
        responses={200: paginado('PreguntasPaginadas', PreguntaSerializer), 401: R401, 403: R403}),
    retrieve=extend_schema(tags=['Preguntas'], summary='Una pregunta',
                           responses={200: PreguntaSerializer, 401: R401, 403: R403, 404: R404}),
    partial_update=extend_schema(
        tags=['Preguntas'], summary='Actualizar una pregunta',
        description=('Cambia solo los campos enviados. Aplica las mismas reglas del formulario: enunciado '
                     'obligatorio, puntaje > 0, R05 (una correcta), R06 (V/F solo A y B), opciones seguidas y '
                     '**recalcula hash_unico** (400 si queda igual a otra pregunta).\n\n'
                     'Si la pregunta ya tiene respuestas de estudiantes, **no** se pueden cambiar el tipo, las '
                     'opciones ni la respuesta correcta (409): cambiarían el sentido de las notas ya calculadas.'),
        request=PreguntaPatchSerializer,
        responses={200: PreguntaSerializer, 400: OpenApiResponse(OpenApiTypes.OBJECT, description='Validación.'),
                   401: R401, 403: R403, 404: R404,
                   409: OpenApiResponse(ERROR, description='Cambio que rompería respuestas históricas.')},
        examples=[
            OpenApiExample('Cambiar enunciado y dificultad', request_only=True,
                           value={'enunciado': '¿Cuánto es el 20 % de 150 pesos?', 'dificultad': 'MEDIA'}),
            OpenApiExample('Cambiar opciones y correcta', request_only=True,
                           value={'opciones': ['20', '30', '35', ''], 'respuesta_correcta': 'B'}),
            OpenApiExample('Pregunta actualizada', response_only=True, status_codes=['200'], value=EJEMPLO_PREGUNTA),
            OpenApiExample('Error de validación', response_only=True, status_codes=['400'],
                           value={'enunciado': ['El enunciado es obligatorio.']}),
        ]),
)
class PreguntaViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['gestionar_preguntas']
    queryset = Pregunta.objects.select_related('categoria').order_by('-id')
    serializer_class = PreguntaSerializer
    http_method_names = ['get', 'patch', 'head', 'options']

    def list(self, request):
        preguntas = self.get_queryset()
        parametros = request.query_params
        if str(parametros.get('eje', '')).isdigit():
            preguntas = preguntas.filter(categoria_id=int(parametros['eje']))
        if parametros.get('tipo') in Pregunta.Tipo.values:
            preguntas = preguntas.filter(tipo=parametros['tipo'])
        if parametros.get('q'):
            texto = parametros['q'].strip()[:100]
            preguntas = preguntas.filter(Q(enunciado__icontains=texto) | Q(texto_base__icontains=texto))
        if parametros.get('activa') in ('true', 'false'):
            preguntas = preguntas.filter(activa=parametros['activa'] == 'true')
        pagina = self.paginate_queryset(preguntas.prefetch_related('opciones'))
        return self.get_paginated_response([datos_pregunta(p) for p in pagina])

    def retrieve(self, request, pk=None):
        return Response(datos_pregunta(get_object_or_404(self.get_queryset(), pk=pk)))

    def partial_update(self, request, pk=None):
        pregunta = get_object_or_404(self.get_queryset(), pk=pk)
        entrada = PreguntaPatchSerializer(data=request.data)
        if not entrada.is_valid():
            return Response(entrada.errors, status=status.HTTP_400_BAD_REQUEST)
        cambios = entrada.validated_data

        actuales = list(pregunta.opciones.order_by('letra'))
        textos = {o.letra: o.texto for o in actuales}
        correcta = next((o.letra for o in actuales if o.es_correcta), '')
        nuevos = dict(textos)
        if 'opciones' in cambios:
            nuevos = {letra: texto.strip() for letra, texto in zip(LETRAS, cambios['opciones'] + [''] * 4)}
        nueva_correcta = cambios.get('respuesta_correcta', correcta)
        nuevo_tipo = cambios.get('tipo', pregunta.tipo)

        # Respuestas históricas: tipo, opciones y correcta quedan fijos
        if pregunta.respuestas.exists():
            con_texto = {letra: texto for letra, texto in nuevos.items() if texto}
            if nuevo_tipo != pregunta.tipo or con_texto != textos or nueva_correcta != correcta:
                return Response({'detail': 'La pregunta ya tiene respuestas de estudiantes: no se pueden cambiar el '
                                           'tipo, las opciones ni la respuesta correcta. Desactívela y cree una '
                                           'nueva.'}, status=status.HTTP_409_CONFLICT)

        # El mismo formulario y formset de la pantalla (mismas validaciones)
        datos = {
            'categoria': cambios.get('categoria', pregunta.categoria_id), 'tipo': nuevo_tipo,
            'texto_base': cambios.get('texto_base', pregunta.texto_base) or '',
            'enunciado': cambios.get('enunciado', pregunta.enunciado),
            'retroalimentacion': cambios.get('retroalimentacion', pregunta.retroalimentacion) or '',
            'puntaje': cambios.get('puntaje', pregunta.puntaje),
            'dificultad': cambios.get('dificultad', DetallePregunta.de(pregunta)),
            'opciones-TOTAL_FORMS': '4', 'opciones-INITIAL_FORMS': str(len(actuales)),
            'opciones-MIN_NUM_FORMS': '0', 'opciones-MAX_NUM_FORMS': '4',
        }
        for indice, letra in enumerate(LETRAS):
            prefijo = f'opciones-{indice}-'
            datos[prefijo + 'letra'] = letra
            datos[prefijo + 'texto'] = nuevos.get(letra, '')
            if letra == nueva_correcta:
                datos[prefijo + 'es_correcta'] = 'on'
            if indice < len(actuales):  # opciones guardadas: siempre seguidas desde la A
                datos[prefijo + 'id'] = actuales[indice].pk
                if not nuevos.get(letra):
                    datos[prefijo + 'DELETE'] = 'on'
        form = PreguntaForm(data=datos, instance=pregunta)
        formset = OpcionFormSet(data=datos, instance=pregunta, tipo=nuevo_tipo, prefix='opciones')
        if not form.is_valid():
            formset.is_valid()  # para informar también los errores de las opciones
            return Response(self._errores(form, formset), status=status.HTTP_400_BAD_REQUEST)
        guardada = guardar_pregunta(form, formset, pregunta)
        if guardada is None:
            return Response(self._errores(form, formset), status=status.HTTP_400_BAD_REQUEST)
        guardada.refresh_from_db()
        return Response(datos_pregunta(guardada))

    @staticmethod
    def _errores(form, formset):
        errores = {campo: lista for campo, lista in form.errors.items() if campo != '__all__'}
        generales = [strip_tags(str(e)) for e in form.non_field_errors()]  # el duplicado trae un enlace HTML
        opciones = [str(e) for e in formset.non_form_errors()]
        for letra, errores_opcion in zip(LETRAS, formset.errors):
            for campo, lista in errores_opcion.items():
                opciones.extend(f'{letra} ({campo}): {e}' for e in lista)
        if generales:
            errores['detail'] = ' '.join(generales)
        if opciones:
            errores['opciones'] = opciones
        return errores or {'detail': 'Datos no válidos.'}


# ---------------------------------------------------------------- resultados

@extend_schema_view(list=extend_schema(
    tags=['Resultados'], summary='Intentos terminados',
    description=('Intentos FINALIZADOS o EXPIRADOS.\n\n'
                 '- **Estudiante** (ver_calificacion_propia): los suyos. Si el cuestionario oculta la nota '
                 '(mostrar_resultado = false), `calificacion`, `nota_5` y `aprobado` vienen en null con un mensaje.\n'
                 '- **Docente** (consultar_resultados): los de sus cuestionarios.\n'
                 '- **Administrador**: todos.'),
    parameters=[OpenApiParameter('cuestionario', OpenApiTypes.INT),
                OpenApiParameter('estudiante', OpenApiTypes.STR, description='Código (solo docente/administrador).'),
                PAGINA],
    responses={200: paginado('ResultadosPaginados', ResultadoSerializer), 401: R401, 403: R403},
))
class ResultadoViewSet(viewsets.GenericViewSet):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['ver_calificacion_propia', 'consultar_resultados']
    serializer_class = ResultadoSerializer

    def list(self, request):
        usuario = request.user
        intentos = (Intento.objects.filter(estado__in=consultas.ESTADOS_TERMINADOS).select_related('cuestionario')
                    .order_by('-fecha_inicio', '-id'))
        gestor = tiene_alguna(usuario, ['consultar_resultados'])
        if gestor:
            intentos = intentos.filter(cuestionario__in=acceso.cuestionarios_visibles(usuario))
            if request.query_params.get('estudiante'):
                intentos = intentos.filter(codigo_participante__iexact=request.query_params['estudiante'])
        else:
            intentos = intentos.filter(codigo_participante=usuario.username)
        if str(request.query_params.get('cuestionario', '')).isdigit():
            intentos = intentos.filter(cuestionario_id=int(request.query_params['cuestionario']))
        sin_nota = set() if gestor else acceso.cuestionarios_sin_nota()
        pagina = self.paginate_queryset(intentos)
        return self.get_paginated_response([self._datos(i, i.cuestionario_id not in sin_nota) for i in pagina])

    @staticmethod
    def _datos(intento, ver_nota):
        cuestionario = intento.cuestionario
        return {
            'id': intento.pk, 'cuestionario': cuestionario.pk, 'nombre_cuestionario': cuestionario.nombre,
            'codigo_participante': intento.codigo_participante, 'nombre_participante': intento.nombre_participante,
            'numero_intento': intento.numero_intento, 'estado': intento.estado,
            'fecha_inicio': intento.fecha_inicio, 'fecha_fin': intento.fecha_fin,
            'calificacion': intento.calificacion if ver_nota else None,
            'calificacion_maxima': cuestionario.calificacion_maxima,
            'nota_5': consultas.nota_5(intento.calificacion, cuestionario.calificacion_maxima) if ver_nota else None,
            'aprobado': intento.aprobado if ver_nota else None,
            'mensaje': None if ver_nota else 'Tu entrega fue registrada; el resultado se publicará más adelante.',
        }


# ------------------------------------------------------------------ reportes

def _json(valor):
    return str(valor) if isinstance(valor, Decimal) else valor


def _fila(fila):
    """Fila de cualquiera de las 7 consultas como dict JSON."""
    if isinstance(fila, dict):
        return {clave: _json(valor) for clave, valor in fila.items()}
    datos = {
        'id': fila.pk, 'anio': fila.anio, 'periodo': fila.periodo_nombre, 'curso': fila.curso_nombre,
        'codigo_participante': fila.codigo_participante, 'nombre_participante': fila.nombre_participante,
        'cuestionario': fila.cuestionario.nombre, 'fecha_inicio': fila.fecha_inicio, 'estado': fila.estado,
        'nota_5': _json(fila.nota_5), 'aprobado': fila.aprobado,
    }
    for extra in ('preguntas', 'respondidas', 'aciertos', 'errores'):
        if hasattr(fila, extra):
            datos[extra] = getattr(fila, extra)
    return datos


class ReportesAPIView(APIView):
    permission_classes = (IsAuthenticated, TieneFuncionalidad)
    funcionalidades = ['consultar_resultados']

    @extend_schema(
        tags=['Reportes'], summary='Consultas y reportes',
        description=('Mismos filtros (reportes/filtros.leer_filtros) y consultas (reportes/consultas.py) que la '
                     'pantalla de reportes. Notas en escala 0 a 5; solo los intentos terminados cuentan para '
                     'promedios. El docente solo ve sus cuestionarios; el administrador, todos. Un filtro que no '
                     'existe o no es compatible se descarta y se informa en `avisos`.'),
        parameters=[
            OpenApiParameter('anio', OpenApiTypes.INT, description='Año del período (ej. 2026).'),
            OpenApiParameter('periodo', OpenApiTypes.INT, description='id del período académico.'),
            OpenApiParameter('curso', OpenApiTypes.INT, description='id del curso.'),
            OpenApiParameter('eje', OpenApiTypes.INT, description='id de la categoría (eje temático).'),
            OpenApiParameter('estudiante', OpenApiTypes.STR, description='Código del estudiante.'),
            OpenApiParameter('q', OpenApiTypes.STR, description='Parte del nombre o del código.'),
            OpenApiParameter('consulta', OpenApiTypes.STR, enum=[c for c, _ in CONSULTAS],
                             description='Consulta (por defecto consolidado).'),
            OpenApiParameter('orden', OpenApiTypes.STR, enum=list(consultas.ORDENES)), PAGINA],
        responses={200: inline_serializer('Reporte', {
            'consulta': serializers.CharField(), 'descripcion': serializers.CharField(),
            'filtros': serializers.DictField(), 'avisos': serializers.ListField(child=serializers.CharField()),
            'indicadores': serializers.DictField(), 'indicadores_eje': serializers.DictField(allow_null=True),
            'count': serializers.IntegerField(), 'next': serializers.URLField(allow_null=True),
            'previous': serializers.URLField(allow_null=True),
            'results': serializers.ListField(child=serializers.DictField())}), 401: R401, 403: R403},
        examples=[OpenApiExample('Por curso 2026', response_only=True, value={
            'consulta': 'cursos', 'descripcion': 'Año: 2026 · Período: Todos · Curso: Todos · Eje: Todos · '
                                                 'Estudiante: Todos',
            'filtros': {'anio': '2026', 'consulta': 'cursos'}, 'avisos': [],
            'indicadores': {'total': 30, 'terminados': 29, 'en_curso': 1, 'estudiantes': 8, 'aprobados': 17,
                            'promedio_nota_5': '3.21', 'minimo_nota_5': '1.25', 'maximo_nota_5': '5.00',
                            'porcentaje_aprobados': '58.6'},
            'indicadores_eje': None, 'count': 1, 'next': None, 'previous': None,
            'results': [{'anio': 2026, 'periodo_nombre': '2026-1', 'curso_id': 3, 'curso_nombre': 'Sexto A',
                         'estudiantes': 4, 'intentos': 8, 'aprobados': 5, 'promedio': '3.40', 'minimo': '2.00',
                         'maximo': '4.50', 'porcentaje_aprobados': '62.5'}]})],
    )
    def get(self, request):
        filtros = leer_filtros(request.query_params, request.user)
        intentos, respuestas = filtros.intentos(), filtros.respuestas()
        indicadores = {clave: _json(valor) for clave, valor in consultas.resumen(intentos).items()}
        indicadores_eje = None
        if filtros.eje:
            indicadores_eje = {clave: _json(v) for clave, v in consultas.indicadores_eje(respuestas).items()}
        from rest_framework.pagination import PageNumberPagination
        paginador = PageNumberPagination()
        pagina = paginador.paginate_queryset(list(filas_de_consulta(filtros)), request, view=self)
        respuesta = paginador.get_paginated_response([_fila(f) for f in pagina])
        respuesta.data = {
            'consulta': filtros.consulta, 'descripcion': filtros.descripcion(),
            'filtros': {clave: valor for clave, valor in filtros.seleccion().items() if valor},
            'avisos': filtros.avisos, 'indicadores': indicadores, 'indicadores_eje': indicadores_eje,
            **respuesta.data,
        }
        return respuesta
