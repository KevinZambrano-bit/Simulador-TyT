"""
Formulario de la configuración del cuestionario. Se muestra junto al
formulario del cuestionario (prefijo "config") en crear y editar.

La contraseña nunca se guarda ni se muestra en texto plano: se guarda el
hash (make_password) y el campo siempre aparece vacío.
"""
from django import forms

from academico.models import Curso
from cuestionarios.forms import EstiloMixin
from cuestionarios.models import Categoria

from .models import ConfiguracionCuestionario

LARGO_MINIMO_CLAVE = 4


class ConfiguracionForm(EstiloMixin, forms.ModelForm):
    clave = forms.CharField(
        label='Contraseña de acceso (opcional)', required=False, strip=False, max_length=128,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
        help_text='Si la escribe, el estudiante debe digitarla para iniciar la evaluación.')
    quitar_clave = forms.BooleanField(label='Quitar la contraseña actual', required=False)

    class Meta:
        model = ConfiguracionCuestionario
        fields = ['eje', 'tematica', 'mostrar_resultado', 'cursos']
        labels = {
            'eje': 'Asignatura o eje temático (opcional)',
            'tematica': 'Temática (texto adicional, opcional)',
            'mostrar_resultado': 'Mostrar la nota al estudiante al terminar',
            'cursos': 'Cursos asignados (opcional)',
        }
        help_texts = {
            'mostrar_resultado': 'Si se desactiva, el estudiante solo ve que su entrega quedó registrada.',
            'cursos': 'Sin cursos, la ven todos los estudiantes. Con cursos, solo sus matriculados.',
        }
        widgets = {'cursos': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('prefix', 'config')
        super().__init__(*args, **kwargs)
        self.fields['eje'].queryset = Categoria.objects.filter(activa=True).order_by('nombre')
        self.fields['eje'].empty_label = 'Sin asignar'
        self.fields['cursos'].queryset = (Curso.objects.filter(activo=True).select_related('periodo')
                                          .order_by('-periodo__fecha_inicio', 'nombre'))
        self.fields['cursos'].label_from_instance = lambda curso: f'{curso.nombre} ({curso.periodo})'
        if self.instance.pk and self.instance.tiene_clave:
            self.fields['clave'].help_text = ('Esta evaluación ya tiene contraseña. Déjela vacía para conservarla, '
                                              'escriba otra para cambiarla o marque "Quitar la contraseña".')
        else:
            del self.fields['quitar_clave']

    def clean_clave(self):
        clave = self.cleaned_data.get('clave') or ''
        if clave and len(clave) < LARGO_MINIMO_CLAVE:
            raise forms.ValidationError(f'La contraseña debe tener al menos {LARGO_MINIMO_CLAVE} caracteres.')
        if clave and not clave.strip():
            raise forms.ValidationError('La contraseña no puede ser solo espacios.')
        return clave

    def clean(self):
        datos = super().clean()
        if datos.get('quitar_clave') and datos.get('clave'):
            raise forms.ValidationError('Escriba una contraseña nueva o marque "Quitar la contraseña", no las dos.')
        return datos

    def save(self, commit=True):
        configuracion = super().save(commit=False)
        if self.cleaned_data.get('quitar_clave'):
            configuracion.poner_clave('')
        elif self.cleaned_data.get('clave'):
            configuracion.poner_clave(self.cleaned_data['clave'])
        if commit:
            configuracion.save()
            self.save_m2m()
        return configuracion
