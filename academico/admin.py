"""Admin de Django (solo superusuarios, ver cuestionarios/admin.py)."""
from django.contrib import admin

from .models import Curso, Matricula, PeriodoAcademico


class CursoInline(admin.TabularInline):
    model = Curso
    extra = 0


@admin.register(PeriodoAcademico)
class PeriodoAcademicoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'anio', 'fecha_inicio', 'fecha_fin', 'activo', 'es_demo')
    list_filter = ('anio', 'activo', 'es_demo')
    readonly_fields = ('es_demo',)
    inlines = [CursoInline]


class MatriculaInline(admin.TabularInline):
    model = Matricula
    extra = 0
    autocomplete_fields = ['estudiante']


@admin.register(Curso)
class CursoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'periodo', 'activo')
    list_filter = ('periodo', 'activo')
    search_fields = ('nombre', 'periodo__nombre')
    inlines = [MatriculaInline]


@admin.register(Matricula)
class MatriculaAdmin(admin.ModelAdmin):
    list_display = ('estudiante', 'curso', 'periodo', 'fecha')
    list_filter = ('periodo', 'curso')
    search_fields = ('estudiante__username', 'estudiante__first_name', 'estudiante__last_name')
    autocomplete_fields = ['estudiante', 'curso']
