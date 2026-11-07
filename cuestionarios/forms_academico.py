"""
Formularios de M13 Períodos y cursos. Las reglas (fechas, traslapes, una
matrícula por período) están en academico/models.py (clean): el ModelForm
las ejecuta con full_clean() y muestra sus mensajes junto al campo.
"""
from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from academico.models import Curso, Matricula, PeriodoAcademico

from .forms import EstiloMixin
from .funcionalidades import ESTUDIANTE

FORMATO_FECHA = '%Y-%m-%d'


class PeriodoForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = PeriodoAcademico
        fields = ['anio', 'nombre', 'fecha_inicio', 'fecha_fin', 'activo']
        labels = {'anio': 'Año', 'nombre': 'Nombre', 'fecha_inicio': 'Fecha de inicio', 'fecha_fin': 'Fecha de fin',
                  'activo': 'Período activo'}
        widgets = {
            'anio': forms.NumberInput(attrs={'min': '2000', 'max': '2100'}),
            'nombre': forms.TextInput(attrs={'placeholder': '2026-1'}),
            'fecha_inicio': forms.DateInput(attrs={'type': 'date'}, format=FORMATO_FECHA),
            'fecha_fin': forms.DateInput(attrs={'type': 'date'}, format=FORMATO_FECHA),
        }
        error_messages = {
            'anio': {'required': 'Indique el año.'},
            'nombre': {'required': 'Escriba el nombre del período (ej. 2026-1).'},
            'fecha_inicio': {'required': 'Indique la fecha de inicio.', 'invalid': 'Fecha de inicio no válida.'},
            'fecha_fin': {'required': 'Indique la fecha de fin.', 'invalid': 'Fecha de fin no válida.'},
        }


class CursoForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = Curso
        fields = ['periodo', 'nombre', 'activo']
        labels = {'periodo': 'Período', 'nombre': 'Nombre del curso', 'activo': 'Curso activo'}
        widgets = {'nombre': forms.TextInput(attrs={'placeholder': 'Sexto A'})}
        error_messages = {'periodo': {'required': 'Elija el período.'},
                          'nombre': {'required': 'Escriba el nombre del curso (ej. Sexto A).'}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['periodo'].empty_label = 'Seleccione...'
        if self.instance.pk:
            # Cambiar el período movería matrículas entre períodos: no se permite
            self.fields['periodo'].disabled = True
            self.fields['periodo'].help_text = 'El período de un curso no se cambia (sus matrículas son de ese período).'


class MatricularForm(EstiloMixin, forms.Form):
    """Matricula varios estudiantes a la vez en un curso. Cada matrícula pasa
    por Matricula.full_clean(): un estudiante que ya está en otro curso del
    mismo período se rechaza con su mensaje."""
    estudiantes = forms.ModelMultipleChoiceField(
        label='Estudiantes', queryset=User.objects.none(), widget=forms.CheckboxSelectMultiple,
        error_messages={'required': 'Marque al menos un estudiante.',
                        'invalid_choice': 'Ese estudiante no se puede matricular aquí.'})

    def __init__(self, *args, curso, **kwargs):
        super().__init__(*args, **kwargs)
        self.curso = curso
        # Solo cuentas activas con rol Estudiante que aún no están en ESTE curso.
        # Los que están en otro curso del período se listan y el modelo los rechaza.
        self.fields['estudiantes'].queryset = (
            User.objects.filter(is_active=True, groups__name=ESTUDIANTE, groups__rol_sistema__isnull=False)
            .exclude(matriculas__curso=curso).distinct().order_by('username'))
        self.fields['estudiantes'].label_from_instance = (
            lambda usuario: f'{usuario.username} · {usuario.get_full_name() or "(sin nombre)"}')

    def clean_estudiantes(self):
        estudiantes = self.cleaned_data['estudiantes']
        self.matriculas, errores = [], []
        for estudiante in estudiantes:
            matricula = Matricula(curso=self.curso, estudiante=estudiante)
            try:
                # Matricula.clean() ya revisa los dos índices únicos con un
                # mensaje con el nombre del estudiante: no se repiten.
                matricula.full_clean(validate_unique=False, validate_constraints=False)
            except ValidationError as error:
                errores.extend(error.messages)
            else:
                self.matriculas.append(matricula)
        if errores:
            raise ValidationError(errores)
        return estudiantes

    def save(self):
        for matricula in self.matriculas:
            matricula.save()
        return self.matriculas
