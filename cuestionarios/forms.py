"""
Formularios del banco de preguntas (Avance 4).

Las reglas se validan aquí, en Django, para mostrar mensajes claros en
español. Las reglas de la pregunta están en validaciones.py porque también
las usa la importación desde Excel (Avance 5). MariaDB tiene las mismas reglas (CHECK, triggers e índices únicos)
como segunda barrera: si algo se escapa, la base lo rechaza y la vista lo
muestra como error del formulario.
"""
from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from evaluaciones.models import DetallePregunta

from .models import Categoria, Cuestionario, OpcionRespuesta, Pregunta
from .utils import LETRAS
from .validaciones import validar_enunciado, validar_opciones, validar_puntaje


class EstiloMixin:
    """Pone las clases CSS del diseño (definidas con Tailwind en
    componentes/_estilos.html) a todos los campos del formulario. Así los
    formularios no repiten clases y las plantillas solo escriben {{ campo }}.
    Conserva las clases que ya traiga el widget (ej. 'marca-correcta')."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            aplicar_estilo(campo.widget)


def aplicar_estilo(widget):
    if isinstance(widget, forms.HiddenInput):
        return
    # Casillas (sueltas o en lista, como CheckboxSelectMultiple): 16 px, nunca 'campo',
    # que es block + w-full y estiraría cada casilla al ancho de la fila.
    if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)):
        clase = 'casilla'
    elif isinstance(widget, forms.FileInput):
        clase = 'campo-archivo'
    else:
        clase = 'campo'
    actuales = widget.attrs.get('class', '').split()
    if clase not in actuales:
        widget.attrs['class'] = ' '.join([clase] + actuales)


class CategoriaForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'descripcion']
        labels = {'nombre': 'Nombre', 'descripcion': 'Descripción'}
        error_messages = {
            'nombre': {'unique': 'Ya existe una categoría con ese nombre.'},
        }

    def clean_nombre(self):
        # Igual que el CHECK ck_categorias_nombre: no se acepta solo espacios
        nombre = ' '.join(self.cleaned_data['nombre'].split())
        if not nombre:
            raise forms.ValidationError('El nombre es obligatorio.')
        return nombre


class PreguntaForm(EstiloMixin, forms.ModelForm):
    # No es columna de la tabla preguntas: se guarda en detalles_pregunta
    dificultad = forms.ChoiceField(
        label='Dificultad (opcional)', required=False,
        choices=[('', 'Sin indicar')] + list(DetallePregunta.Dificultad.choices))

    class Meta:
        model = Pregunta
        fields = ['categoria', 'tipo', 'texto_base', 'enunciado', 'retroalimentacion', 'puntaje']
        labels = {
            'categoria': 'Categoría',
            'tipo': 'Tipo de pregunta',
            'texto_base': 'Texto base (lectura, opcional)',
            'enunciado': 'Enunciado',
            'retroalimentacion': 'Retroalimentación (opcional)',
            'puntaje': 'Puntaje',
        }
        widgets = {
            'texto_base': forms.Textarea(attrs={'rows': 3}),
            'enunciado': forms.Textarea(attrs={'rows': 3}),
            'retroalimentacion': forms.Textarea(attrs={'rows': 2}),
            'puntaje': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
        }
        error_messages = {
            'enunciado': {'required': 'El enunciado es obligatorio.'},
            'categoria': {'required': 'Seleccione una categoría.'},
            'tipo': {'required': 'Seleccione el tipo de pregunta.'},
            'puntaje': {'required': 'El puntaje es obligatorio.'},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo se ofrecen categorías activas; al editar se conserva la actual
        # aunque esté inactiva, para no obligar a cambiarla.
        categorias = Categoria.objects.filter(activa=True)
        if self.instance.pk:
            categorias = categorias | Categoria.objects.filter(pk=self.instance.categoria_id)
        self.fields['categoria'].queryset = categorias.distinct()
        self.fields['categoria'].empty_label = 'Seleccione...'
        if self.instance.pk:
            self.fields['dificultad'].initial = DetallePregunta.de(self.instance)

    def clean_enunciado(self):
        # Regla compartida con la importación (validaciones.py)
        return validar_enunciado(self.cleaned_data.get('enunciado'))

    def clean_texto_base(self):
        # Un texto base vacío se guarda como NULL, no como ''
        return (self.cleaned_data.get('texto_base') or '').strip() or None

    def clean_retroalimentacion(self):
        return (self.cleaned_data.get('retroalimentacion') or '').strip() or None

    def clean_puntaje(self):
        # Regla compartida con la importación (validaciones.py)
        return validar_puntaje(self.cleaned_data.get('puntaje'))


class OpcionForm(EstiloMixin, forms.ModelForm):
    """Una fila del formset: una opción (A, B, C o D) de la pregunta."""

    class Meta:
        model = OpcionRespuesta
        fields = ['letra', 'texto', 'es_correcta']
        labels = {'texto': 'Texto de la opción', 'es_correcta': 'Correcta'}
        widgets = {
            # La letra no la escribe el usuario: la fija la posición de la fila
            'letra': forms.HiddenInput(),
            'texto': forms.Textarea(attrs={'rows': 1}),
            # 'marca-correcta' la usa el JavaScript de pregunta_form.html
            'es_correcta': forms.CheckboxInput(attrs={'class': 'marca-correcta'}),
        }

    def __init__(self, *args, letra_inicial=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # Una opción guardada no cambia de letra: así no se choca con el
            # índice único (pregunta_id, letra) de la base.
            self.fields['letra'].disabled = True
        elif letra_inicial:
            self.fields['letra'].initial = letra_inicial
        letra = self.instance.letra if self.instance.pk else letra_inicial
        self.fields['texto'].error_messages['required'] = f'Escriba el texto de la opción {letra}.'

    def clean_texto(self):
        texto = (self.cleaned_data.get('texto') or '').strip()
        if not texto:
            raise forms.ValidationError(f'Escriba el texto de la opción {self.cleaned_data.get("letra") or ""}.')
        return texto


class BaseOpcionFormSet(BaseInlineFormSet):
    """Formset de las opciones de una pregunta.

    En clean() se revisan TODAS las opciones juntas (R05, R06, cantidad y
    orden de letras) con validar_opciones() de validaciones.py. El tipo de pregunta viene del formulario
    principal, por eso la vista lo pasa en el parámetro `tipo`.
    """

    def __init__(self, *args, tipo=None, **kwargs):
        self.tipo = tipo
        super().__init__(*args, **kwargs)

    def add_fields(self, form, index):
        super().add_fields(form, index)
        # La casilla "Quitar" la agrega el formset después de crear el form
        if 'DELETE' in form.fields:
            aplicar_estilo(form.fields['DELETE'].widget)

    def get_form_kwargs(self, index):
        """Asigna la letra a cada fila nueva.

        Las filas existentes ya tienen su letra. Las nuevas toman, en orden,
        las letras que la pregunta todavía no usa (si tiene A y B, las filas
        vacías serán C y D).
        """
        kwargs = super().get_form_kwargs(index)
        if index is None:  # plantilla vacía (empty_form): no lleva letra
            return kwargs
        usadas = [opcion.letra for opcion in self.get_queryset()]
        libres = [letra for letra in LETRAS if letra not in usadas]
        posicion = index - len(usadas)
        if 0 <= posicion < len(libres):
            kwargs['letra_inicial'] = libres[posicion]
        return kwargs

    def clean(self):
        super().clean()
        # Si alguna fila ya tiene errores propios (por ejemplo, falta el
        # texto), se muestran esos primero.
        if any(self.errors):
            return

        # 1. Reunir las opciones que quedarán guardadas: se ignoran las filas
        #    vacías que nadie llenó y las marcadas para quitar.
        opciones = []
        for form in self.forms:
            datos = getattr(form, 'cleaned_data', None)
            if not datos or datos.get('DELETE'):
                continue
            opciones.append((datos['letra'], datos['texto'], datos.get('es_correcta', False)))

        # 2. Reglas R05, R06, cantidad y orden de letras: las mismas que usa
        #    la importación desde Excel (validaciones.py). Si fallan, lanzan
        #    ValidationError y Django las muestra arriba de las opciones.
        # Se guardan los textos en orden de letra (para el hash) y la letra
        # correcta (para guardar).
        self.textos_opciones, self.letra_correcta = validar_opciones(self.tipo, opciones)


# inlineformset_factory crea un formset de OpcionRespuesta "colgado" de una
# Pregunta (usa la FK pregunta). Con max_num=4 y extra=4 siempre se ven
# 4 filas: las opciones que ya existen más filas vacías hasta completar A-D.
OpcionFormSet = inlineformset_factory(
    Pregunta,
    OpcionRespuesta,
    form=OpcionForm,
    formset=BaseOpcionFormSet,
    extra=4,
    max_num=4,
    absolute_max=4,
    validate_max=True,
    can_delete=True,         # casilla "Quitar" en las opciones ya guardadas
    can_delete_extra=False,  # las filas nuevas no necesitan esa casilla
)


# ------------------------------------------------- Importación (Avance 5)

TAMANO_MAXIMO_EXCEL = 2 * 1024 * 1024  # 2 MB


class ImportarForm(EstiloMixin, forms.Form):
    archivo = forms.FileField(
        label='Archivo de Excel (.xlsx)',
        widget=forms.ClearableFileInput(attrs={'accept': '.xlsx'}),
        error_messages={'required': 'Seleccione el archivo de Excel.'},
    )
    cuestionario = forms.ModelChoiceField(
        label='Cuestionario de destino',
        queryset=Cuestionario.objects.all(),
        empty_label='Seleccione...',
        error_messages={'required': 'Seleccione el cuestionario de destino.'},
    )

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        if usuario is not None:
            # Solo los cuestionarios del docente (el administrador ve todos)
            from evaluaciones.acceso import cuestionarios_visibles
            self.fields['cuestionario'].queryset = cuestionarios_visibles(usuario)
        self.fields['cuestionario'].label_from_instance = (
            lambda c: f'{c.nombre} ({c.get_estado_display()})')

    def clean_archivo(self):
        archivo = self.cleaned_data['archivo']
        # Solo .xlsx: openpyxl no lee el formato antiguo .xls ni .csv
        if not archivo.name.lower().endswith('.xlsx'):
            raise forms.ValidationError('Solo se aceptan archivos de Excel con extensión .xlsx.')
        if archivo.size > TAMANO_MAXIMO_EXCEL:
            megas = archivo.size / (1024 * 1024)
            raise forms.ValidationError(f'El archivo pesa {megas:.1f} MB; el máximo es 2 MB.')
        return archivo


# ------------------------------------------------- Cuestionarios (M10)

FORMATO_DATETIME_LOCAL = '%Y-%m-%dT%H:%M'


class CampoFecha(forms.DateTimeField):
    """Fecha y hora con <input type="datetime-local">, en hora de Colombia
    (USE_TZ = False: lo que se escribe es lo que se guarda)."""
    widget = forms.DateTimeInput(attrs={'type': 'datetime-local'}, format=FORMATO_DATETIME_LOCAL)
    input_formats = [FORMATO_DATETIME_LOCAL, '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S']


class CuestionarioForm(EstiloMixin, forms.ModelForm):
    """Crear y editar un cuestionario. El estado no se edita aquí: lo cambian
    Activar y Desactivar. R01 a R04 los valida Cuestionario.clean() (lo llama
    el ModelForm) con los mismos mensajes del CHECK de MariaDB."""
    fecha_apertura = CampoFecha(label='Apertura', error_messages={
        'required': 'Indique la fecha y hora de apertura.', 'invalid': 'Fecha de apertura no válida.'})
    fecha_cierre = CampoFecha(label='Cierre', error_messages={
        'required': 'Indique la fecha y hora de cierre.', 'invalid': 'Fecha de cierre no válida.'})

    class Meta:
        model = Cuestionario
        fields = ['nombre', 'descripcion', 'fecha_apertura', 'fecha_cierre', 'tiempo_limite_minutos',
                  'intentos_permitidos', 'calificacion_maxima', 'calificacion_aprobacion',
                  'mezclar_preguntas', 'mezclar_respuestas', 'permitir_revision']
        labels = {
            'nombre': 'Nombre',
            'descripcion': 'Descripción (opcional)',
            'tiempo_limite_minutos': 'Duración (minutos)',
            'intentos_permitidos': 'Intentos permitidos',
            'calificacion_maxima': 'Nota máxima',
            'calificacion_aprobacion': 'Nota para aprobar',
            'mezclar_preguntas': 'Mezclar el orden de las preguntas',
            'mezclar_respuestas': 'Mezclar el orden de las opciones',
            'permitir_revision': 'Permitir revisar las respuestas al terminar',
        }
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 2}),
            'tiempo_limite_minutos': forms.NumberInput(attrs={'min': '1'}),
            'intentos_permitidos': forms.NumberInput(attrs={'min': '1'}),
            'calificacion_maxima': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
            'calificacion_aprobacion': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
        }
        error_messages = {
            'nombre': {'required': 'Escriba el nombre del cuestionario.'},
            'tiempo_limite_minutos': {'required': 'Indique la duración en minutos.'},
            'intentos_permitidos': {'required': 'Indique cuántos intentos se permiten.'},
            'calificacion_maxima': {'required': 'Indique la nota máxima.'},
            'calificacion_aprobacion': {'required': 'Indique la nota para aprobar.'},
        }

    def clean_nombre(self):
        # Igual que el CHECK ck_cuest_nombre: no se acepta solo espacios
        nombre = ' '.join((self.cleaned_data.get('nombre') or '').split())
        if not nombre:
            raise forms.ValidationError('Escriba el nombre del cuestionario.')
        return nombre

    def clean_descripcion(self):
        return (self.cleaned_data.get('descripcion') or '').strip() or None
