from django.contrib import admin

from .models import (
    Categoria, Cuestionario, CuestionarioPregunta, Importacion, ImportacionFila,
    Intento, OpcionRespuesta, Pregunta, RespuestaIntento,
)
from seguridad.models import RolSistema

# El administrador de Django sigue con su login por sesión, pero solo para
# superusuarios: un usuario con is_staff que no sea superusuario no entra.
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser
admin.site.site_header = 'Simulador Saber TyT · Administración de Django'

# El administrador de Django sirve en el Avance 3 como evidencia de que la
# conexion y los modelos funcionan. Las pantallas propias del simulador se
# construyen desde el Avance 4.


class OpcionInline(admin.TabularInline):
    model = OpcionRespuesta
    extra = 0


@admin.register(Pregunta)
class PreguntaAdmin(admin.ModelAdmin):
    list_display = ('id', 'categoria', 'tipo', 'enunciado', 'puntaje', 'activa')
    list_filter = ('categoria', 'tipo', 'activa')
    search_fields = ('enunciado',)
    inlines = [OpcionInline]


class CuestionarioPreguntaInline(admin.TabularInline):
    model = CuestionarioPregunta
    extra = 0


@admin.register(Cuestionario)
class CuestionarioAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'estado', 'fecha_apertura', 'fecha_cierre',
                    'calificacion_maxima', 'calificacion_aprobacion')
    list_filter = ('estado',)
    inlines = [CuestionarioPreguntaInline]


class RespuestaInline(admin.TabularInline):
    model = RespuestaIntento
    extra = 0


@admin.register(Intento)
class IntentoAdmin(admin.ModelAdmin):
    list_display = ('nombre_participante', 'codigo_participante', 'cuestionario',
                    'numero_intento', 'estado', 'calificacion', 'aprobado')
    list_filter = ('estado', 'cuestionario')
    readonly_fields = ('numero_intento', 'fecha_vencimiento')
    inlines = [RespuestaInline]


class FilaInline(admin.TabularInline):
    model = ImportacionFila
    extra = 0


@admin.register(Importacion)
class ImportacionAdmin(admin.ModelAdmin):
    list_display = ('nombre_archivo', 'cuestionario', 'fecha_importacion', 'total_filas',
                    'filas_validas', 'filas_duplicadas', 'filas_con_error', 'estado')
    inlines = [FilaInline]


admin.site.register(Categoria)


@admin.register(RolSistema)
class RolSistemaAdmin(admin.ModelAdmin):
    list_display = ('group', 'activo', 'es_predeterminado', 'fecha_actualizacion')
    list_filter = ('activo', 'es_predeterminado')
