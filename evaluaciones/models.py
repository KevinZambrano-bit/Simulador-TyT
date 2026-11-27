"""
Configuración de cada cuestionario y detalle de cada pregunta.

Tablas nuevas (managed = True, migraciones de esta app). Se unen 1 a 1 con
las tablas del simulador, que no cambian:
- configuraciones_cuestionario  ->  cuestionarios
- detalles_pregunta             ->  preguntas
"""
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models

from academico.models import Curso
from cuestionarios.models import Categoria, Cuestionario, Pregunta


class ConfiguracionCuestionario(models.Model):
    cuestionario = models.OneToOneField(Cuestionario, on_delete=models.CASCADE, related_name='configuracion')
    # Dueño. Un docente solo ve, edita y consulta resultados de los suyos; el
    # administrador ve todos. Vacío = sin dueño (solo administradores).
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='cuestionarios_creados', verbose_name='creado por')
    eje = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True,
                            related_name='configuraciones', verbose_name='asignatura o eje temático')
    tematica = models.CharField('temática (texto adicional)', max_length=150, blank=True)
    # Hash de la contraseña de acceso (make_password). Vacío = sin contraseña.
    clave_acceso = models.CharField('contraseña de acceso (hash)', max_length=128, blank=True)
    mostrar_resultado = models.BooleanField('mostrar la nota al terminar', default=True)
    # Vacío = la ven todos los estudiantes; con cursos, solo sus matriculados.
    cursos = models.ManyToManyField(Curso, blank=True, related_name='cuestionarios_asignados',
                                    verbose_name='cursos asignados')
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'configuraciones_cuestionario'
        verbose_name = 'configuración de cuestionario'
        verbose_name_plural = 'configuraciones de cuestionario'

    def __str__(self):
        return f'Configuración de {self.cuestionario}'

    @property
    def tiene_clave(self):
        return bool(self.clave_acceso)

    def poner_clave(self, clave):
        """Guarda la contraseña como hash; vacía la quita."""
        self.clave_acceso = make_password(clave) if clave else ''

    def clave_correcta(self, clave):
        return not self.clave_acceso or check_password(clave or '', self.clave_acceso)


class DetallePregunta(models.Model):
    class Dificultad(models.TextChoices):
        BAJA = 'BAJA', 'Baja'
        MEDIA = 'MEDIA', 'Media'
        ALTA = 'ALTA', 'Alta'

    pregunta = models.OneToOneField(Pregunta, on_delete=models.CASCADE, related_name='detalle')
    dificultad = models.CharField(max_length=5, choices=Dificultad.choices, blank=True)

    class Meta:
        db_table = 'detalles_pregunta'
        verbose_name = 'detalle de pregunta'
        verbose_name_plural = 'detalles de pregunta'

    def __str__(self):
        return f'Pregunta #{self.pregunta_id}: {self.get_dificultad_display() or "sin dificultad"}'

    @classmethod
    def de(cls, pregunta):
        """Dificultad guardada ('BAJA', 'MEDIA', 'ALTA') o ''."""
        return cls.objects.filter(pregunta=pregunta).values_list('dificultad', flat=True).first() or ''

    @classmethod
    def guardar(cls, pregunta, dificultad):
        """Guarda la dificultad; vacía borra el detalle (queda "sin indicar")."""
        if dificultad:
            cls.objects.update_or_create(pregunta=pregunta, defaults={'dificultad': dificultad})
        else:
            cls.objects.filter(pregunta=pregunta).delete()
