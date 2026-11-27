"""
Vistas del banco de preguntas (Avance 4).

- Categorías: listar, crear, editar y activar/desactivar.
- Preguntas: listar (con búsqueda, filtros y paginación), ver detalle,
  crear, editar y activar/desactivar. Las opciones A-D se editan en el mismo
  formulario con un inline formset.

No hay vistas para borrar: las preguntas usadas en intentos deben
conservarse, así que solo se desactivan.

Avance 5: importar preguntas desde Excel (vista previa, confirmar, cancelar,
historial y plantilla). La lógica está en importador.py.

Control de acceso: todas las vistas exigen sesión y un rol con permiso sobre
su módulo (M07 categorías, M08 preguntas, M09 importación), según
permisos.MODULOS. El panel de inicio está en views_cuentas.py.
"""
from io import BytesIO

from django.contrib import messages
from django.db import DataError, IntegrityError, OperationalError, transaction
from django.db.models import Count, ProtectedError, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from evaluaciones import acceso
from evaluaciones.models import DetallePregunta

from .forms import CategoriaForm, ImportarForm, OpcionFormSet, PreguntaForm
from .importador import ErrorArchivo, clasificar_filas, confirmar_importacion, contar, crear_plantilla, leer_excel
from .models import Categoria, Importacion, ImportacionFila, OpcionRespuesta, Pregunta
from .permisos import ModuloRequeridoMixin, modulo_requerido
from .utils import calcular_hash_pregunta, mensaje_error_bd


def _volver(request, url_por_defecto):
    """Redirige a la página desde donde se envió el formulario (campo
    'next'), para conservar filtros y página. Solo acepta URLs del sitio."""
    destino = request.POST.get('next')
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return redirect(destino)
    return redirect(url_por_defecto)


# ------------------------------------------------------------ Categorías

class CategoriaListView(ModuloRequeridoMixin, ListView):
    modulo = 'M07'
    model = Categoria
    template_name = 'cuestionarios/categoria_list.html'
    context_object_name = 'categorias'

    def get_queryset(self):
        return Categoria.objects.annotate(num_preguntas=Count('preguntas'))

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        categorias = contexto['categorias']
        contexto['resumen'] = {
            'total': len(categorias),
            'activas': sum(1 for c in categorias if c.activa),
            'inactivas': sum(1 for c in categorias if not c.activa),
            'preguntas': sum(c.num_preguntas for c in categorias),
        }
        return contexto


class CategoriaGuardarMixin(ModuloRequeridoMixin):
    """Comportamiento común de crear y editar categoría."""
    modulo = 'M07'
    model = Categoria
    form_class = CategoriaForm
    template_name = 'cuestionarios/categoria_form.html'
    success_url = reverse_lazy('cuestionarios:categoria_lista')
    mensaje_exito = ''

    def form_valid(self, form):
        try:
            respuesta = super().form_valid(form)
        except (IntegrityError, OperationalError) as error:
            form.add_error(None, f'La base de datos rechazó la categoría: {mensaje_error_bd(error)}')
            return self.form_invalid(form)
        messages.success(self.request, self.mensaje_exito)
        return respuesta


class CategoriaCreateView(CategoriaGuardarMixin, CreateView):
    mensaje_exito = 'Categoría creada.'


class CategoriaUpdateView(CategoriaGuardarMixin, UpdateView):
    mensaje_exito = 'Categoría actualizada.'


@modulo_requerido('M07')
@require_POST
def categoria_cambiar_estado(request, pk):
    """Activa o desactiva una categoría (no se borran)."""
    categoria = get_object_or_404(Categoria, pk=pk)
    categoria.activa = not categoria.activa
    categoria.save(update_fields=['activa'])
    if categoria.activa:
        messages.success(request, f'Categoría "{categoria}" activada.')
    else:
        messages.warning(request, f'Categoría "{categoria}" desactivada. '
                                  'Sus preguntas se conservan, pero no se podrá elegir para preguntas nuevas.')
    return _volver(request, reverse('cuestionarios:categoria_lista'))


# ------------------------------------------------------------- Preguntas

class PreguntaListView(ModuloRequeridoMixin, ListView):
    """Lista con búsqueda por texto y filtros por categoría, tipo y estado."""
    modulo = 'M08'
    model = Pregunta
    template_name = 'cuestionarios/pregunta_list.html'
    context_object_name = 'preguntas'
    paginate_by = 10

    def get_queryset(self):
        preguntas = Pregunta.objects.select_related('categoria').annotate(num_opciones=Count('opciones'))
        filtros = self.request.GET

        texto = filtros.get('q', '').strip()
        if texto:
            # Busca en el enunciado o en el texto base
            preguntas = preguntas.filter(Q(enunciado__icontains=texto) | Q(texto_base__icontains=texto))

        categoria = filtros.get('categoria', '')
        if categoria.isdigit():
            preguntas = preguntas.filter(categoria_id=categoria)

        tipo = filtros.get('tipo', '')
        if tipo in Pregunta.Tipo.values:
            preguntas = preguntas.filter(tipo=tipo)

        estado = filtros.get('estado', '')
        if estado == 'activa':
            preguntas = preguntas.filter(activa=True)
        elif estado == 'inactiva':
            preguntas = preguntas.filter(activa=False)

        return preguntas.order_by('-id')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['categorias'] = Categoria.objects.all()
        contexto['tipos'] = Pregunta.Tipo.choices
        contexto['filtros'] = self.request.GET
        contexto['totales'] = Pregunta.objects.aggregate(
            total=Count('id'),
            activas=Count('id', filter=Q(activa=True)),
            multiple=Count('id', filter=Q(tipo=Pregunta.Tipo.MULTIPLE)),
            verdadero_falso=Count('id', filter=Q(tipo=Pregunta.Tipo.VERDADERO_FALSO)),
        )
        return contexto


class PreguntaDetailView(ModuloRequeridoMixin, DetailView):
    modulo = 'M08'
    model = Pregunta
    template_name = 'cuestionarios/pregunta_detail.html'
    context_object_name = 'pregunta'

    def get_queryset(self):
        return Pregunta.objects.select_related('categoria').prefetch_related('opciones')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['num_cuestionarios'] = self.object.items_cuestionario.count()
        contexto['num_respuestas'] = self.object.respuestas.count()
        dificultad = DetallePregunta.de(self.object)
        contexto['dificultad'] = DetallePregunta.Dificultad(dificultad).label if dificultad else ''
        return contexto


class PreguntaGuardarMixin(ModuloRequeridoMixin):
    """Lógica común de crear y editar pregunta: el formulario principal
    (PreguntaForm) y el formset de opciones (OpcionFormSet) se validan y se
    guardan juntos."""
    modulo = 'M08'
    model = Pregunta
    form_class = PreguntaForm
    template_name = 'cuestionarios/pregunta_form.html'
    mensaje_exito = ''

    def get_formset(self, tipo=None):
        """Crea el formset de opciones. En POST se llena con los datos
        enviados; `tipo` se usa para las reglas de R06 y de cantidad."""
        kwargs = {'instance': self.object or Pregunta(), 'tipo': tipo, 'prefix': 'opciones'}
        if self.request.method == 'POST':
            kwargs['data'] = self.request.POST
        return OpcionFormSet(**kwargs)

    def get_context_data(self, **kwargs):
        if 'formset' not in kwargs:
            kwargs['formset'] = self.get_formset()
        return super().get_context_data(**kwargs)

    def mostrar_errores(self, form, formset):
        return self.render_to_response(self.get_context_data(form=form, formset=formset))

    def form_invalid(self, form):
        # El formulario principal tiene errores: también se valida el formset
        # para mostrar todos los errores en una sola pasada.
        formset = self.get_formset(tipo=form.data.get('tipo'))
        formset.is_valid()
        return self.mostrar_errores(form, formset)

    def form_valid(self, form):
        formset = self.get_formset(tipo=form.cleaned_data['tipo'])
        pregunta = guardar_pregunta(form, formset, self.object)
        if pregunta is None:
            return self.mostrar_errores(form, formset)
        self.object = pregunta
        messages.success(self.request, self.mensaje_exito)
        return redirect('cuestionarios:pregunta_detalle', pk=self.object.pk)


def guardar_pregunta(form, formset, instancia=None):
    """Valida el formset y el duplicado y guarda la pregunta con sus opciones.

    La usan las pantallas (crear y editar) y la API (PATCH /api/preguntas/<id>/).
    Devuelve la pregunta guardada, o None: en ese caso los errores quedan en
    el formulario (form.non_field_errors) o en el formset.
    """
    if not formset.is_valid():
        return None
    datos = form.cleaned_data
    # Duplicados: el hash se calcula con los textos ya normalizados
    hash_unico = calcular_hash_pregunta(
        datos['tipo'], datos['texto_base'], datos['enunciado'], formset.textos_opciones
    )
    repetida = Pregunta.objects.filter(hash_unico=hash_unico)
    if instancia and instancia.pk:
        repetida = repetida.exclude(pk=instancia.pk)  # no compararse consigo misma
    repetida = repetida.first()
    if repetida:
        form.add_error(None, format_html(
            'Ya existe una pregunta igual: <a href="{}" class="font-semibold underline">pregunta #{}</a>.',
            reverse('cuestionarios:pregunta_detalle', args=[repetida.pk]), repetida.pk,
        ))
        return None
    try:
        return _guardar_pregunta_y_opciones(form, formset, hash_unico)
    except ProtectedError:
        form.add_error(None, 'No se puede quitar una opción que ya fue respondida en un intento. '
                             'Desactive la pregunta y cree una nueva.')
    except (IntegrityError, OperationalError) as error:
        # Lo que la base rechace (CHECK, trigger, índice único) se muestra
        # como mensaje del formulario y no como pantalla de error.
        form.add_error(None, f'La base de datos rechazó la pregunta: {mensaje_error_bd(error)}')
    return None


@transaction.atomic
def _guardar_pregunta_y_opciones(form, formset, hash_unico):
    """Guarda la pregunta y sus opciones en una sola transacción: si algo
    falla, MariaDB deshace todo y no quedan preguntas a medias.

    El orden importa por las reglas de la base:
      1. Quitar las opciones marcadas, antes de cambiar el tipo (el
         trigger trg_preguntas_bu no deja pasar a VERDADERO_FALSO una
         pregunta que todavía tenga C o D).
      2. Desmarcar todas las opciones. El índice único
         (pregunta_id, marca_correcta) admite una sola correcta; si se
         marcara la nueva antes de desmarcar la vieja, habría dos por un
         instante y la base rechazaría el UPDATE.
      3. Guardar la pregunta.
      4. Guardar las opciones, todas como incorrectas.
      5. Marcar la opción correcta.
    """
    pregunta = form.save(commit=False)
    pregunta.hash_unico = hash_unico

    if pregunta.pk:
        for opcion_form in formset.deleted_forms:
            if opcion_form.instance.pk:
                opcion_form.instance.delete()                                 # paso 1
        OpcionRespuesta.objects.filter(pregunta=pregunta).update(es_correcta=False)  # paso 2

    pregunta.save()                                                           # paso 3

    for opcion_form in formset.forms:                                         # paso 4
        datos = getattr(opcion_form, 'cleaned_data', None)
        if not datos or datos.get('DELETE'):
            continue  # fila vacía o quitada
        opcion = opcion_form.save(commit=False)
        opcion.pregunta = pregunta
        opcion.es_correcta = False
        opcion.save()

    OpcionRespuesta.objects.filter(                                           # paso 5
        pregunta=pregunta, letra=formset.letra_correcta
    ).update(es_correcta=True)
    DetallePregunta.guardar(pregunta, form.cleaned_data.get('dificultad'))  # tabla propia
    return pregunta


class PreguntaCreateView(PreguntaGuardarMixin, CreateView):
    mensaje_exito = 'Pregunta creada.'

    def get_initial(self):
        # Permite llegar con la categoría ya elegida: ?categoria=3
        inicial = super().get_initial()
        if self.request.GET.get('categoria', '').isdigit():
            inicial['categoria'] = self.request.GET['categoria']
        inicial['tipo'] = Pregunta.Tipo.MULTIPLE
        return inicial


class PreguntaUpdateView(PreguntaGuardarMixin, UpdateView):
    mensaje_exito = 'Pregunta actualizada.'


@modulo_requerido('M08')
@require_POST
def pregunta_cambiar_estado(request, pk):
    """Activa o desactiva una pregunta. No se borra porque puede estar en
    cuestionarios o en intentos ya presentados."""
    pregunta = get_object_or_404(Pregunta, pk=pk)
    pregunta.activa = not pregunta.activa
    pregunta.save(update_fields=['activa', 'fecha_actualizacion'])
    if pregunta.activa:
        messages.success(request, f'Pregunta #{pregunta.pk} activada.')
    else:
        messages.warning(request, f'Pregunta #{pregunta.pk} desactivada.')
    return _volver(request, reverse('cuestionarios:pregunta_detalle', args=[pk]))


# ------------------------------------------------ Importación (Avance 5)

def _clave_sesion(pk):
    """Clave de la sesión donde esperan las filas de una vista previa."""
    return f'importacion_{pk}'


def _recortar(mensaje):
    # La columna importacion_filas.mensaje es VARCHAR(500)
    if mensaje and len(mensaje) > 500:
        return mensaje[:497] + '...'
    return mensaje


def _importaciones_visibles(usuario):
    """Importaciones hacia los cuestionarios del usuario (admin: todas)."""
    return Importacion.objects.filter(cuestionario__in=acceso.cuestionarios_visibles(usuario))


@modulo_requerido('M09')
def importar(request):
    """Paso 1: subir el archivo y elegir el cuestionario.

    Lee y clasifica las filas, registra la Importacion en PENDIENTE con una
    ImportacionFila por fila, guarda el contenido en la sesión y lleva a la
    vista previa. Todavía no se crea ninguna pregunta.
    """
    form = ImportarForm(request.POST or None, request.FILES or None, usuario=request.user)
    if request.method == 'POST' and form.is_valid():
        archivo = form.cleaned_data['archivo']
        try:
            filas = leer_excel(archivo)
        except ErrorArchivo as error:
            form.add_error('archivo', str(error))
        else:
            resultados = clasificar_filas(filas)
            totales = contar(resultados)
            try:
                with transaction.atomic():
                    importacion = Importacion.objects.create(
                        cuestionario=form.cleaned_data['cuestionario'],
                        nombre_archivo=archivo.name[:255],
                        total_filas=totales['total'],
                        filas_validas=totales['VALIDA'],
                        filas_duplicadas=totales['DUPLICADA'],
                        filas_con_error=totales['ERROR'],
                        estado=Importacion.Estado.PENDIENTE,
                    )
                    # R10: cada fila queda registrada; las de ERROR y
                    # DUPLICADA siempre con su mensaje.
                    ImportacionFila.objects.bulk_create([
                        ImportacionFila(
                            importacion=importacion,
                            fila_excel=resultado['fila'],
                            resultado=resultado['resultado'],
                            mensaje=_recortar(resultado['mensaje']),
                            pregunta_id=resultado['pregunta_id'],  # duplicadas del banco
                        )
                        for resultado in resultados
                    ])
            except (IntegrityError, OperationalError, DataError) as error:
                form.add_error(None, f'La base de datos rechazó el registro de la importación: {mensaje_error_bd(error)}')
            else:
                # El contenido de las filas espera en la sesión (JSON) hasta
                # que el usuario confirme o cancele.
                request.session[_clave_sesion(importacion.pk)] = resultados
                messages.info(request, 'Revise la vista previa y confirme o cancele la importación.')
                return redirect('cuestionarios:importacion_detalle', pk=importacion.pk)
    return render(request, 'cuestionarios/importar.html', {'form': form})


class ImportacionListView(ModuloRequeridoMixin, ListView):
    """Historial de importaciones."""
    modulo = 'M09'
    model = Importacion
    template_name = 'cuestionarios/importacion_list.html'
    context_object_name = 'importaciones'
    paginate_by = 10

    def get_queryset(self):
        return (_importaciones_visibles(self.request.user).select_related('cuestionario')
                .order_by('-fecha_importacion', '-id'))

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        por_estado = dict(_importaciones_visibles(self.request.user).order_by().values_list('estado').annotate(n=Count('id')))
        contexto['por_estado'] = [
            {'estado': valor, 'nombre': nombre, 'cantidad': por_estado.get(valor, 0)}
            for valor, nombre in Importacion.Estado.choices
        ]
        return contexto


class ImportacionDetailView(ModuloRequeridoMixin, DetailView):
    """Vista previa (si está PENDIENTE) o detalle de una importación."""
    modulo = 'M09'
    model = Importacion
    template_name = 'cuestionarios/importacion_detail.html'
    context_object_name = 'importacion'

    def get_object(self, queryset=None):
        importacion = super().get_object(queryset)
        acceso.exigir_dueno(self.request.user, importacion.cuestionario)
        return importacion

    def get_queryset(self):
        return Importacion.objects.select_related('cuestionario')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        pendiente = self.object.estado == Importacion.Estado.PENDIENTE
        resultados = self.request.session.get(_clave_sesion(self.object.pk)) if pendiente else None
        resumenes = {resultado['fila']: resultado['resumen'] for resultado in resultados or []}

        filas = list(self.object.filas.select_related('pregunta__categoria'))
        for fila in filas:
            fila.resumen = resumenes.get(fila.fila_excel)
        contexto['filas'] = filas
        contexto['pendiente'] = pendiente
        contexto['datos_en_sesion'] = resultados is not None
        return contexto


@modulo_requerido('M09')
@require_POST
def importacion_confirmar(request, pk):
    """Paso 2a: confirmar. Todo dentro de transaction.atomic(): si MariaDB
    rechaza algo, no queda ninguna pregunta ni relación a medias."""
    clave = _clave_sesion(pk)
    try:
        with transaction.atomic():
            # select_for_update bloquea la fila de la importación: si llegan
            # dos "Confirmar" al tiempo (doble clic), el segundo espera y
            # luego ve que ya no está PENDIENTE.
            importacion = get_object_or_404(Importacion.objects.select_for_update(), pk=pk)
            acceso.exigir_dueno(request.user, importacion.cuestionario)
            if importacion.estado != Importacion.Estado.PENDIENTE:
                messages.warning(request, f'Esta importación ya está {importacion.get_estado_display().lower()}; '
                                          'no se puede confirmar otra vez.')
                return redirect('cuestionarios:importacion_detalle', pk=pk)
            resultados = request.session.get(clave)
            if resultados is None:
                messages.error(request, 'Los datos de la vista previa ya no están disponibles (la sesión '
                                        'cambió o expiró). Cancele esta importación y cargue el archivo otra vez.')
                return redirect('cuestionarios:importacion_detalle', pk=pk)
            resumen = confirmar_importacion(importacion, resultados)
    except (IntegrityError, OperationalError, DataError) as error:
        # La transacción ya se deshizo; el fallo se registra aparte
        Importacion.objects.filter(pk=pk, estado=Importacion.Estado.PENDIENTE).update(
            estado=Importacion.Estado.FALLIDA)
        request.session.pop(clave, None)
        messages.error(request, 'La base de datos rechazó la importación y no se guardó ninguna pregunta: '
                                f'{mensaje_error_bd(error)}')
        return redirect('cuestionarios:importacion_detalle', pk=pk)

    request.session.pop(clave, None)
    importacion = Importacion.objects.select_related('cuestionario').get(pk=pk)
    messages.success(request, f'Importación confirmada: {resumen["creadas"]} pregunta(s) nueva(s) en el banco. '
                              f'{resumen["relacionadas"]} preguntas vinculadas a "{importacion.cuestionario.nombre}" '
                              f'(ahora tiene {resumen["total_cuestionario"]}).')
    return redirect('cuestionarios:importacion_detalle', pk=pk)


@modulo_requerido('M09')
@require_POST
def importacion_cancelar(request, pk):
    """Paso 2b: cancelar. No se crea ninguna pregunta."""
    with transaction.atomic():
        importacion = get_object_or_404(Importacion.objects.select_for_update(), pk=pk)
        acceso.exigir_dueno(request.user, importacion.cuestionario)
        if importacion.estado != Importacion.Estado.PENDIENTE:
            messages.warning(request, f'Esta importación ya está {importacion.get_estado_display().lower()}.')
        else:
            importacion.estado = Importacion.Estado.CANCELADA
            importacion.save(update_fields=['estado'])
            messages.warning(request, 'Importación cancelada. No se creó ninguna pregunta.')
    request.session.pop(_clave_sesion(pk), None)
    return redirect('cuestionarios:importacion_detalle', pk=pk)


@modulo_requerido('M09')
def descargar_plantilla(request):
    """Entrega la plantilla .xlsx con encabezados y una fila de ejemplo."""
    contenido = BytesIO()
    crear_plantilla().save(contenido)
    respuesta = HttpResponse(
        contenido.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    respuesta['Content-Disposition'] = 'attachment; filename="plantilla_preguntas.xlsx"'
    return respuesta
