"""
M13 Períodos y cursos (funcionalidad gestionar_usuarios): períodos
académicos, sus cursos y la matrícula de estudiantes. Son los filtros de los
reportes (cuestionarios/reportes/consultas.py).

No hay vistas para borrar: un período o curso se desactiva. Borrar lo hace
solo el administrador de Django (superusuarios) o `cargar_datos_reportes
--limpiar` con los datos demo.
"""
from django.contrib import messages
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, FormView, ListView, UpdateView

from academico.models import Curso, Matricula, PeriodoAcademico

from .forms_academico import CursoForm, MatricularForm, PeriodoForm
from .permisos import ModuloRequeridoMixin, permiso_requerido


class PeriodoListView(ModuloRequeridoMixin, ListView):
    modulo = 'M13'
    template_name = 'cuestionarios/periodo_list.html'
    context_object_name = 'periodos'

    def get_queryset(self):
        cursos = Curso.objects.annotate(num_matriculas=Count('matriculas')).order_by('nombre')
        return (PeriodoAcademico.objects.annotate(num_cursos=Count('cursos', distinct=True),
                                                  num_matriculas=Count('matriculas', distinct=True))
                .prefetch_related(Prefetch('cursos', queryset=cursos)))

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        periodos = contexto['periodos']
        contexto['resumen'] = {
            'periodos': len(periodos),
            'activos': sum(1 for p in periodos if p.activo),
            'cursos': sum(p.num_cursos for p in periodos),
            'matriculas': sum(p.num_matriculas for p in periodos),
        }
        return contexto


class PeriodoGuardarMixin(ModuloRequeridoMixin):
    modulo = 'M13'
    model = PeriodoAcademico
    form_class = PeriodoForm
    template_name = 'cuestionarios/periodo_form.html'
    context_object_name = 'periodo'
    mensaje = ''

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        messages.success(self.request, self.mensaje.format(periodo=self.object))
        return respuesta

    def get_success_url(self):
        return reverse('cuestionarios:periodo_lista')


class PeriodoCreateView(PeriodoGuardarMixin, CreateView):
    mensaje = 'Período {periodo} creado. Ahora agréguele cursos.'


class PeriodoUpdateView(PeriodoGuardarMixin, UpdateView):
    mensaje = 'Período {periodo} actualizado.'


class CursoGuardarMixin(ModuloRequeridoMixin):
    modulo = 'M13'
    model = Curso
    form_class = CursoForm
    template_name = 'cuestionarios/curso_form.html'
    context_object_name = 'curso'
    mensaje = ''

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        messages.success(self.request, self.mensaje.format(curso=self.object))
        return respuesta

    def get_success_url(self):
        return reverse('cuestionarios:curso_detalle', args=[self.object.pk])


class CursoCreateView(CursoGuardarMixin, CreateView):
    mensaje = 'Curso {curso} creado. Ahora matricule a sus estudiantes.'

    def get_initial(self):
        periodo = self.request.GET.get('periodo', '')
        return {'periodo': periodo} if periodo.isdigit() else {}


class CursoUpdateView(CursoGuardarMixin, UpdateView):
    mensaje = 'Curso {curso} actualizado.'


class CursoDetalleView(ModuloRequeridoMixin, FormView):
    """Estudiantes matriculados en el curso y formulario para matricular."""
    modulo = 'M13'
    template_name = 'cuestionarios/curso_detalle.html'
    form_class = MatricularForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and self.tiene_permiso(request.user):
            self.curso = get_object_or_404(Curso.objects.select_related('periodo'), pk=kwargs['pk'])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['curso'] = self.curso
        return kwargs

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['curso'] = self.curso
        contexto['matriculas'] = (self.curso.matriculas.select_related('estudiante')
                                  .order_by('estudiante__last_name', 'estudiante__first_name'))
        return contexto

    def form_valid(self, form):
        nuevas = form.save()
        messages.success(self.request, f'{len(nuevas)} estudiante(s) matriculado(s) en {self.curso.nombre}.')
        return redirect('cuestionarios:curso_detalle', pk=self.curso.pk)


@permiso_requerido(modulo='M13')
@require_POST
def matricula_quitar(request, pk):
    """Quita una matrícula. Los intentos del estudiante no se tocan: solo
    dejan de aparecer en ese curso en los reportes."""
    matricula = get_object_or_404(Matricula.objects.select_related('curso', 'estudiante'), pk=pk)
    curso = matricula.curso
    matricula.delete()
    messages.warning(request, f'{matricula.estudiante.username} ya no está matriculado(a) en {curso.nombre}.')
    return redirect('cuestionarios:curso_detalle', pk=curso.pk)
