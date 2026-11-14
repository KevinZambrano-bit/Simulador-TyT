"""Admin de Django (solo superusuarios)."""
from django.contrib import admin

from .models import ConfiguracionCuestionario, DetallePregunta


@admin.register(ConfiguracionCuestionario)
class ConfiguracionCuestionarioAdmin(admin.ModelAdmin):
    list_display = ('cuestionario', 'creado_por', 'eje', 'mostrar_resultado', 'tiene_clave')
    list_filter = ('mostrar_resultado',)
    exclude = ('clave_acceso',)  # el hash no se edita a mano
    filter_horizontal = ('cursos',)

    @admin.display(boolean=True, description='Contraseña')
    def tiene_clave(self, obj):
        return obj.tiene_clave


@admin.register(DetallePregunta)
class DetallePreguntaAdmin(admin.ModelAdmin):
    list_display = ('pregunta', 'dificultad')
    list_filter = ('dificultad',)
