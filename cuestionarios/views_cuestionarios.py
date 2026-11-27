"""
M10 Cuestionarios (funcionalidad configurar_cuestionarios).

- CuestionarioListView        lista con estado, fechas, preguntas, puntaje e intentos
- CuestionarioCreateView / UpdateView   datos, fechas, duración, intentos y notas
- CuestionarioPreguntasView   preguntas del cuestionario + buscador del banco
- cuestionario_agregar / quitar / mover / puntaje   acciones POST sobre preguntas
- cuestionario_activar / desactivar

Las reglas están en gestion_cuestionarios.py (las comparte la API).

Propiedad (evaluaciones/acceso.py): un docente solo ve y gestiona los
cuestionarios que creó; el administrador ve todos. Un cuestionario ajeno da
403 en el servidor, aunque se escriba la URL a mano.
"""
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, TemplateView, UpdateView

from evaluaciones import acceso
from evaluaciones.forms import ConfiguracionForm
from evaluaciones.models import ConfiguracionCuestionario

from . import gestion_cuestionarios as gestion
from .forms import CuestionarioForm
from .models import Categoria, Cuestionario, CuestionarioPregunta, Intento, Pregunta
from .permisos import ModuloRequeridoMixin, permiso_requerido, tiene_alguna
from .utils import mensaje_error_bd

Estado = Cuestionario.Estado


def _a_preguntas(pk):
    return redirect('cuestionarios:cuestionario_preguntas', pk=pk)


class CuestionarioListView(ModuloRequeridoMixin, ListView):
    modulo = 'M10'
    template_name = 'cuestionarios/cuestionario_list.html'
    context_object_name = 'cuestionarios'
    paginate_by = 10

    def get_queryset(self):
        gestion.actualizar_estados()  # PROGRAMADO -> DISPONIBLE -> CERRADO según las fechas
        visibles = acceso.cuestionarios_visibles(self.request.user)
        cuestionarios = (gestion.con_totales(visibles).select_related('configuracion__creado_por')
                         .order_by('-fecha_apertura', '-id'))
        filtros = self.request.GET
        if filtros.get('estado') in Estado.values:
            cuestionarios = cuestionarios.filter(estado=filtros['estado'])
        texto = filtros.get('q', '').strip()
        if texto:
            cuestionarios = cuestionarios.filter(nombre__icontains=texto)
        return cuestionarios

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        por_estado = dict(acceso.cuestionarios_visibles(self.request.user).order_by()
                          .values_list('estado').annotate(n=Count('id')))
        contexto['por_estado'] = [{'estado': valor, 'nombre': nombre, 'cantidad': por_estado.get(valor, 0)}
                                  for valor, nombre in Estado.choices]
        contexto['estados'] = Estado.choices
        contexto['filtros'] = self.request.GET
        contexto['ve_todos'] = acceso.ve_todos(self.request.user)
        ahora = gestion.ahora_colombia()
        for cuestionario in contexto['cuestionarios']:
            cuestionario.disponible = gestion.disponibilidad(cuestionario, ahora)
        return contexto


class CuestionarioGuardarMixin(ModuloRequeridoMixin):
    modulo = 'M10'
    model = Cuestionario
    form_class = CuestionarioForm
    template_name = 'cuestionarios/cuestionario_form.html'
    context_object_name = 'cuestionario'
    mensaje_exito = ''

    def get_form_config(self):
        """Formulario de la configuración (dueño, eje, contraseña, cursos)."""
        if getattr(self, '_form_config', None) is None:
            instancia = (acceso.configuracion_de(self.object) if self.object and self.object.pk
                         else ConfiguracionCuestionario())
            datos = self.request.POST if self.request.method == 'POST' else None
            self._form_config = ConfiguracionForm(datos, instance=instancia)
        return self._form_config

    def form_valid(self, form):
        form_config = self.get_form_config()
        if not form_config.is_valid():
            return self.form_invalid(form)
        try:
            with transaction.atomic():
                self.object = form.save()
                configuracion = form_config.save(commit=False)
                configuracion.cuestionario = self.object
                if configuracion.creado_por_id is None:
                    configuracion.creado_por = self.request.user  # el dueño es quien lo crea
                configuracion.save()
                form_config.save_m2m()
        except (IntegrityError, OperationalError) as error:
            # Lo que se escape a Django lo rechaza el CHECK de MariaDB
            form.add_error(None, f'La base de datos rechazó el cuestionario: {mensaje_error_bd(error)}')
            return self.form_invalid(form)
        gestion.actualizar_estados()  # si cambiaron las fechas de uno activo
        messages.success(self.request, self.mensaje_exito)
        return _a_preguntas(self.object.pk)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['form_config'] = self.get_form_config()
        if self.object and self.object.pk:
            contexto['num_intentos'] = self.object.intentos.count()
        return contexto


class CuestionarioCreateView(CuestionarioGuardarMixin, CreateView):
    mensaje_exito = 'Cuestionario creado en borrador. Ahora agregue sus preguntas y actívelo.'

    def get_initial(self):
        return {'tiempo_limite_minutos': 60, 'intentos_permitidos': 1,
                'calificacion_maxima': '5.00', 'calificacion_aprobacion': '3.00', 'permitir_revision': True}


class CuestionarioUpdateView(CuestionarioGuardarMixin, UpdateView):
    mensaje_exito = 'Cuestionario actualizado.'

    def get_object(self, queryset=None):
        cuestionario = super().get_object(queryset)
        acceso.exigir_dueno(self.request.user, cuestionario)
        return cuestionario


class CuestionarioPreguntasView(ModuloRequeridoMixin, TemplateView):
    """Preguntas del cuestionario, buscador del banco, disponibilidad y
    acciones de activar/desactivar."""
    modulo = 'M10'
    template_name = 'cuestionarios/cuestionario_preguntas.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        gestion.actualizar_estados()
        cuestionario = get_object_or_404(gestion.con_totales(Cuestionario.objects.all()), pk=kwargs['pk'])
        acceso.exigir_dueno(self.request.user, cuestionario)
        items = list(CuestionarioPregunta.objects.filter(cuestionario=cuestionario)
                     .select_related('pregunta__categoria').order_by('orden'))
        resultados = gestion.preguntas_disponibles(cuestionario, self.request.GET)
        pagina = Paginator(resultados, 10).get_page(self.request.GET.get('page'))
        contexto.update({
            'cuestionario': cuestionario,
            'items': items,
            'inactivas': sum(1 for item in items if not item.pregunta.activa),
            'bloqueo': gestion.bloqueo_por_intentos(cuestionario),
            'disponible': gestion.disponibilidad(cuestionario),
            'abre_en_futuro': cuestionario.fecha_apertura > gestion.ahora_colombia(),
            'resultados': pagina,
            'categorias': Categoria.objects.all(),
            'tipos': Pregunta.Tipo.choices,
            'filtros': self.request.GET,
            'buscando': any(self.request.GET.get(c) for c in ('q', 'categoria', 'tipo', 'page')),
            'configuracion': acceso.configuracion_de(cuestionario),
        })
        return contexto


def _accion(funcion, request, pk, *args, exito=None):
    """Ejecuta una regla de gestion_cuestionarios y muestra su resultado.
    Antes revisa que el cuestionario sea del usuario (403 si no)."""
    cuestionario = get_object_or_404(Cuestionario, pk=pk)
    acceso.exigir_dueno(request.user, cuestionario)
    try:
        resultado = funcion(cuestionario, *args)
    except gestion.ReglaCuestionario as error:
        messages.error(request, str(error))
    except (IntegrityError, OperationalError) as error:
        messages.error(request, f'La base de datos rechazó el cambio: {mensaje_error_bd(error)}')
    else:
        if exito:
            messages.success(request, exito(resultado) if callable(exito) else exito)
    return cuestionario


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_agregar(request, pk):
    ids = [valor for valor in request.POST.getlist('preguntas') if valor.isdigit()]
    if not ids:
        messages.warning(request, 'Marque al menos una pregunta para agregar.')
    else:
        _accion(gestion.agregar, request, pk, ids,
                exito=lambda n: f'{n} pregunta(s) agregada(s) al final del cuestionario.')
    destino = request.POST.get('volver', '')
    url = reverse('cuestionarios:cuestionario_preguntas', args=[pk])
    return redirect(f'{url}?{destino}' if destino else url)


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_quitar(request, pk, pregunta_id):
    _accion(gestion.quitar, request, pk, pregunta_id, exito='Pregunta quitada del cuestionario.')
    return _a_preguntas(pk)


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_mover(request, pk, pregunta_id):
    direccion = 'subir' if request.POST.get('direccion') == 'subir' else 'bajar'
    _accion(gestion.mover, request, pk, pregunta_id, direccion)
    return _a_preguntas(pk)


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_puntaje(request, pk, pregunta_id):
    _accion(gestion.cambiar_puntaje, request, pk, pregunta_id, request.POST.get('puntaje', ''),
            exito='Puntaje actualizado.')
    return _a_preguntas(pk)


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_activar(request, pk):
    def exito(estado):
        if estado == Estado.PROGRAMADO:
            return 'Cuestionario PROGRAMADO: la apertura es futura; se habilitará solo al llegar la fecha.'
        return 'Cuestionario DISPONIBLE: los estudiantes ya lo pueden presentar.'
    _accion(gestion.activar, request, pk, exito=exito)
    return _a_preguntas(pk)


@permiso_requerido(modulo='M10')
@require_POST
def cuestionario_desactivar(request, pk):
    estado = Estado.BORRADOR if request.POST.get('estado') == Estado.BORRADOR else Estado.CERRADO
    _accion(gestion.desactivar, request, pk, estado,
            exito=f'Cuestionario en estado {Estado(estado).label.upper()}: ya no se puede presentar.')
    return _a_preguntas(pk)


@permiso_requerido('presentar_evaluaciones')
@require_POST
def iniciar_intento_view(request, pk):
    cuestionario = get_object_or_404(Cuestionario, pk=pk)
    ahora = gestion.ahora_colombia()
    gestion.actualizar_estados(ahora)
    en_curso = Intento.objects.filter(
        cuestionario=cuestionario, codigo_participante=request.user.username, estado=Intento.Estado.EN_CURSO
    ).first()
    if en_curso:
        gestion.verificar_y_expirar(en_curso, ahora)
        if en_curso.estado == Intento.Estado.EN_CURSO:
            return redirect('cuestionarios:examen', pk=en_curso.pk)

    try:
        intento = gestion.iniciar_intento(cuestionario, request.user, ahora, clave=request.POST.get('clave', ''))
    except gestion.ReglaCuestionario as error:
        messages.error(request, f'{cuestionario.nombre}: {error}')
        return redirect('cuestionarios:inicio')
    return redirect('cuestionarios:examen', pk=intento.pk)


def _intento_propio(request, pk):
    """El intento del estudiante que hace la petición. Uno ajeno da 404 (no
    se revela que existe)."""
    intento = get_object_or_404(Intento.objects.select_related('cuestionario'), pk=pk)
    if intento.codigo_participante != request.user.username:
        raise Http404('Intento no encontrado.')
    return intento


@permiso_requerido('presentar_evaluaciones')
def examen_view(request, pk):
    """Pantalla del examen: todas las preguntas del intento en un
    formulario. Si ya venció o terminó, lleva al resultado."""
    intento = _intento_propio(request, pk)
    gestion.verificar_y_expirar(intento)
    if intento.estado != Intento.Estado.EN_CURSO:
        return redirect('cuestionarios:resultado', pk=intento.pk)
    respuestas = list(intento.respuestas.select_related('pregunta').order_by('orden_presentacion'))
    for respuesta in respuestas:
        respuesta.opciones_ordenadas = gestion.opciones_en_orden(intento, respuesta.pregunta)
    return render(request, 'cuestionarios/examen.html', {
        'intento': intento,
        'respuestas': respuestas,
        'respondidas': sum(1 for r in respuestas if r.opcion_id),
        'segundos_restantes': gestion.segundos_restantes(intento),
    })


@permiso_requerido('presentar_evaluaciones')
@require_POST
def intento_responder(request, pk):
    """Guarda las respuestas del formulario (accion=guardar) o las guarda y
    finaliza el intento (accion=finalizar)."""
    intento = _intento_propio(request, pk)
    if request.POST.get('accion') == 'finalizar':
        # Entrega idempotente: un segundo envío (doble clic, recarga) no
        # crea otra entrega ni recalcula la nota; lleva a la misma confirmación.
        try:
            gestion.guardar_respuestas(intento, request.POST)
        except gestion.ReglaCuestionario:
            pass  # ya terminado: sus respuestas no cambian
        intento = gestion.finalizar_intento(intento)
        if intento.ya_entregado:
            messages.info(request, 'Su entrega ya estaba registrada.')
        elif intento.estado == Intento.Estado.EXPIRADO:
            messages.warning(request, 'Se acabó el tiempo: el intento se entregó con las respuestas guardadas.')
        else:
            messages.success(request, 'Entrega registrada.')
        return redirect('cuestionarios:resultado', pk=intento.pk)
    try:
        gestion.guardar_respuestas(intento, request.POST)
    except gestion.ReglaCuestionario as error:
        messages.error(request, str(error))
        return redirect('cuestionarios:resultado', pk=intento.pk)
    messages.success(request, 'Respuestas guardadas.')
    return redirect('cuestionarios:examen', pk=intento.pk)


@permiso_requerido('ver_calificacion_propia', 'consultar_resultados')  # el docente: solo de SUS cuestionarios
def resultado_view(request, pk):
    intento = get_object_or_404(Intento.objects.select_related('cuestionario'), pk=pk)
    es_dueno_del_intento = intento.codigo_participante == request.user.username
    # Quien consulta resultados solo ve intentos de SUS cuestionarios
    puede_consultar = (tiene_alguna(request.user, ['consultar_resultados'])
                       and acceso.puede_gestionar(request.user, intento.cuestionario))
    if not (es_dueno_del_intento or puede_consultar):
        raise Http404('Intento no encontrado.')
    gestion.verificar_y_expirar(intento)
    if intento.estado == Intento.Estado.EN_CURSO:
        return redirect('cuestionarios:examen', pk=intento.pk)
    respuestas = list(intento.respuestas.select_related('pregunta', 'opcion').order_by('orden_presentacion'))
    for respuesta in respuestas:
        respuesta.opciones_ordenadas = gestion.opciones_en_orden(intento, respuesta.pregunta)
    mostrar_nota = acceso.nota_visible_para(request.user, intento)
    return render(request, 'cuestionarios/resultado.html', {
        'intento': intento, 'respuestas': respuestas,
        'mostrar_nota': mostrar_nota,
        # La revisión deja ver las correctas: solo si también se ve la nota
        'mostrar_revision': mostrar_nota and intento.cuestionario.permitir_revision,
        'respondidas': sum(1 for r in respuestas if r.opcion_id),
    })

