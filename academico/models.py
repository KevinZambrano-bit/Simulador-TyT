"""
Período académico, curso y matrícula: los filtros de los reportes.

Tablas nuevas (managed = True, migración 0001 de esta app). No tocan las 9
tablas del simulador: un intento se une con estos datos por el código del
participante (intentos.codigo_participante = auth_user.username), ver
cuestionarios/reportes/consultas.py.

Reglas (en clean() y, cuando se puede, también en la base):
- PeriodoAcademico: fecha_fin > fecha_inicio (CHECK), la fecha de inicio
  cae en su año y ningún período se cruza con otro, ni del mismo año ni de
  otro. Así cada intento cae como máximo en UN período.
- Matricula: un estudiante está en un solo curso por período. La matrícula
  guarda una copia del período del curso para que un índice único
  (estudiante, periodo) lo garantice también en MariaDB.
"""
from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


def _fecha(valor):
    return valor.strftime('%d/%m/%Y')


class PeriodoAcademico(models.Model):
    anio = models.PositiveSmallIntegerField('año')
    nombre = models.CharField(max_length=20, help_text='Ej. 2026-1')
    fecha_inicio = models.DateField('fecha de inicio')
    fecha_fin = models.DateField('fecha de fin')
    activo = models.BooleanField(default=True)
    # Lo crea `cargar_datos_reportes`; `--limpiar` borra solo estos (y con
    # ellos sus cursos y matrículas). No se edita desde las pantallas.
    es_demo = models.BooleanField('datos de demostración', default=False, editable=False)

    class Meta:
        db_table = 'periodos_academicos'
        ordering = ['-anio', '-fecha_inicio']
        verbose_name = 'período académico'
        verbose_name_plural = 'períodos académicos'
        constraints = [
            models.UniqueConstraint(fields=['anio', 'nombre'], name='uq_periodo_anio_nombre',
                                    violation_error_message='Ya existe un período con ese nombre en ese año.'),
            models.CheckConstraint(condition=Q(fecha_fin__gt=F('fecha_inicio')), name='ck_periodo_fechas',
                                   violation_error_message='La fecha de fin debe ser posterior a la fecha de inicio.'),
        ]

    def __str__(self):
        return self.nombre

    def contiene(self, fecha):
        """¿La fecha (date o datetime) cae dentro del período? Los dos extremos cuentan."""
        if hasattr(fecha, 'date'):
            fecha = fecha.date()
        return self.fecha_inicio <= fecha <= self.fecha_fin

    def clean(self):
        errores = {}
        self.nombre = ' '.join((self.nombre or '').split())
        if not self.nombre:
            errores['nombre'] = 'Escriba el nombre del período (ej. 2026-1).'
        if self.fecha_inicio and self.fecha_fin:
            if self.fecha_fin <= self.fecha_inicio:
                errores['fecha_fin'] = 'La fecha de fin debe ser posterior a la fecha de inicio.'
            elif self.anio and self.fecha_inicio.year != self.anio:
                errores['fecha_inicio'] = (f'La fecha de inicio ({_fecha(self.fecha_inicio)}) debe caer en el '
                                           f'año {self.anio}.')
            else:
                cruce = (PeriodoAcademico.objects.exclude(pk=self.pk)
                         .filter(fecha_inicio__lte=self.fecha_fin, fecha_fin__gte=self.fecha_inicio)
                         .order_by('fecha_inicio').first())
                if cruce:
                    errores['__all__'] = (
                        f'Las fechas se cruzan con el período {cruce.nombre} '
                        f'({_fecha(cruce.fecha_inicio)} a {_fecha(cruce.fecha_fin)}). '
                        'Los períodos no pueden traslaparse: cada intento debe caer en un solo período.')
        if errores:
            raise ValidationError(errores)


class Curso(models.Model):
    nombre = models.CharField(max_length=60, help_text='Ej. Sexto A')
    # CASCADE: al borrar un período se borran sus cursos (y sus matrículas).
    periodo = models.ForeignKey(PeriodoAcademico, on_delete=models.CASCADE, related_name='cursos',
                                verbose_name='período')
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = 'cursos'
        ordering = ['periodo__fecha_inicio', 'nombre']
        constraints = [models.UniqueConstraint(
            fields=['periodo', 'nombre'], name='uq_curso_periodo_nombre',
            violation_error_message='Ya existe un curso con ese nombre en ese período.')]

    def __str__(self):
        return f'{self.nombre} ({self.periodo})'

    def clean(self):
        self.nombre = ' '.join((self.nombre or '').split())
        if not self.nombre:
            raise ValidationError({'nombre': 'Escriba el nombre del curso (ej. Sexto A).'})


class Matricula(models.Model):
    curso = models.ForeignKey(Curso, on_delete=models.CASCADE, related_name='matriculas')
    estudiante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='matriculas')
    # Copia de curso.periodo (se llena sola en save) para el índice único
    # (estudiante, periodo): un solo curso por período, también en la base.
    periodo = models.ForeignKey(PeriodoAcademico, on_delete=models.CASCADE, related_name='matriculas',
                                editable=False)
    fecha = models.DateField('fecha de matrícula', default=date.today)

    class Meta:
        db_table = 'matriculas'
        ordering = ['curso', 'estudiante__username']
        verbose_name = 'matrícula'
        constraints = [
            models.UniqueConstraint(fields=['curso', 'estudiante'], name='uq_matricula_curso_estudiante',
                                    violation_error_message='El estudiante ya está matriculado en ese curso.'),
            models.UniqueConstraint(fields=['estudiante', 'periodo'], name='uq_matricula_estudiante_periodo',
                                    violation_error_message='El estudiante ya tiene matrícula en ese período: '
                                                            'solo puede estar en un curso por período.'),
        ]

    def __str__(self):
        return f'{self.estudiante.username} en {self.curso}'

    def clean(self):
        if not (self.curso_id and self.estudiante_id):
            return
        self.periodo_id = self.curso.periodo_id
        otra = (Matricula.objects.exclude(pk=self.pk).select_related('curso')
                .filter(estudiante_id=self.estudiante_id, periodo_id=self.periodo_id).first())
        if otra:
            nombre = self.estudiante.get_full_name() or self.estudiante.username
            if otra.curso_id == self.curso_id:
                mensaje = f'{nombre} ({self.estudiante.username}) ya está matriculado(a) en {otra.curso.nombre}.'
            else:
                mensaje = (f'{nombre} ({self.estudiante.username}) ya está matriculado(a) en {otra.curso.nombre} '
                           f'del período {self.curso.periodo}: solo puede estar en un curso por período.')
            raise ValidationError(mensaje)

    def save(self, *args, **kwargs):
        self.periodo_id = self.curso.periodo_id
        super().save(*args, **kwargs)
