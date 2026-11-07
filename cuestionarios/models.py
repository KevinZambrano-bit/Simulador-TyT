"""
Modelos del Simulador Saber TyT.

La base de datos se crea con el script SQL del Avance 2, que tiene los CHECK,
los triggers y la FK compuesta que Django no sabe crear. Por eso todos los
modelos usan managed = False: Django lee y escribe en las tablas, pero no las
crea, no las modifica y no las borra con sus migraciones.

Los modelos se generaron con `python manage.py inspectdb` y luego se
ajustaron a mano: nombres en singular, BooleanField, choices, related_name,
on_delete igual al del script y __str__.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Categoria(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    descripcion = models.CharField(max_length=255, blank=True, null=True)
    activa = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = 'categorias'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class Pregunta(models.Model):
    class Tipo(models.TextChoices):
        MULTIPLE = 'MULTIPLE', 'Selección múltiple'
        VERDADERO_FALSO = 'VERDADERO_FALSO', 'Verdadero o falso'

    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name='preguntas')
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    texto_base = models.TextField(blank=True, null=True)
    enunciado = models.TextField()
    retroalimentacion = models.TextField(blank=True, null=True)
    puntaje = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('1.00'))
    # SHA-256 de tipo + texto base + enunciado + opciones normalizados.
    # Lo calculara la aplicacion en el Avance 4 y 5.
    hash_unico = models.CharField(max_length=64, unique=True)
    activa = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = 'preguntas'
        ordering = ['id']

    def __str__(self):
        return f'{self.id}. {self.enunciado[:60]}'


class OpcionRespuesta(models.Model):
    class Letra(models.TextChoices):
        A = 'A', 'A'
        B = 'B', 'B'
        C = 'C', 'C'
        D = 'D', 'D'

    pregunta = models.ForeignKey(Pregunta, on_delete=models.CASCADE, related_name='opciones')
    letra = models.CharField(max_length=1, choices=Letra.choices)
    texto = models.TextField()
    es_correcta = models.BooleanField(default=False)
    # La columna marca_correcta (R05) no se declara: es una columna generada
    # que calcula MariaDB, y Django no debe escribir en ella.

    class Meta:
        managed = False
        db_table = 'opciones_respuesta'
        ordering = ['pregunta', 'letra']
        unique_together = [('pregunta', 'letra')]

    def __str__(self):
        marca = ' (correcta)' if self.es_correcta else ''
        return f'{self.letra}. {self.texto[:40]}{marca}'


class Cuestionario(models.Model):
    class Estado(models.TextChoices):
        BORRADOR = 'BORRADOR', 'Borrador'
        PROGRAMADO = 'PROGRAMADO', 'Programado'
        DISPONIBLE = 'DISPONIBLE', 'Disponible'
        CERRADO = 'CERRADO', 'Cerrado'

    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True, null=True)
    fecha_apertura = models.DateTimeField()
    fecha_cierre = models.DateTimeField()
    tiempo_limite_minutos = models.PositiveIntegerField()
    intentos_permitidos = models.PositiveIntegerField(default=1)
    calificacion_maxima = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('5.00'))
    calificacion_aprobacion = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('3.00'))
    mezclar_preguntas = models.BooleanField(default=False)
    mezclar_respuestas = models.BooleanField(default=False)
    permitir_revision = models.BooleanField(default=True)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.BORRADOR)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    preguntas = models.ManyToManyField(
        Pregunta, through='CuestionarioPregunta', related_name='cuestionarios'
    )

    class Meta:
        managed = False
        db_table = 'cuestionarios'
        ordering = ['-fecha_apertura']

    def __str__(self):
        return self.nombre

    def clean(self):
        """Repite en Django las reglas R01 a R04 para mostrar errores claros
        en los formularios antes de que MariaDB rechace el registro."""
        errores = {}
        if self.fecha_apertura and self.fecha_cierre and self.fecha_cierre <= self.fecha_apertura:
            errores['fecha_cierre'] = 'R01: la fecha de cierre debe ser posterior a la apertura.'
        if self.calificacion_maxima is not None and self.calificacion_maxima <= 0:
            errores['calificacion_maxima'] = 'R02: la calificación máxima debe ser mayor que cero.'
        if (self.calificacion_aprobacion is not None and self.calificacion_maxima is not None
                and not (0 <= self.calificacion_aprobacion <= self.calificacion_maxima)):
            errores['calificacion_aprobacion'] = 'R03: la nota para aprobar debe estar entre 0 y la calificación máxima.'
        if self.tiempo_limite_minutos is not None and self.tiempo_limite_minutos <= 0:
            errores['tiempo_limite_minutos'] = 'R04: el tiempo límite debe ser mayor que cero.'
        if self.intentos_permitidos is not None and self.intentos_permitidos <= 0:
            errores['intentos_permitidos'] = 'R04: los intentos permitidos deben ser mayores que cero.'
        if errores:
            raise ValidationError(errores)


class CuestionarioPregunta(models.Model):
    """Tabla intermedia N:M (R07)."""
    cuestionario = models.ForeignKey(Cuestionario, on_delete=models.CASCADE, related_name='items')
    pregunta = models.ForeignKey(Pregunta, on_delete=models.PROTECT, related_name='items_cuestionario')
    orden = models.PositiveIntegerField()
    puntaje_personalizado = models.DecimalField(max_digits=6, decimal_places=2, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'cuestionario_preguntas'
        ordering = ['cuestionario', 'orden']
        unique_together = [('cuestionario', 'pregunta'), ('cuestionario', 'orden')]

    def __str__(self):
        return f'{self.cuestionario} - #{self.orden}'

    @property
    def puntaje(self):
        """Puntaje que vale la pregunta dentro de este cuestionario."""
        return self.puntaje_personalizado or self.pregunta.puntaje


class Importacion(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        CONFIRMADA = 'CONFIRMADA', 'Confirmada'
        CANCELADA = 'CANCELADA', 'Cancelada'
        FALLIDA = 'FALLIDA', 'Fallida'

    cuestionario = models.ForeignKey(Cuestionario, on_delete=models.PROTECT, related_name='importaciones')
    nombre_archivo = models.CharField(max_length=255)
    fecha_importacion = models.DateTimeField(auto_now_add=True)
    total_filas = models.PositiveIntegerField(default=0)
    filas_validas = models.PositiveIntegerField(default=0)
    filas_duplicadas = models.PositiveIntegerField(default=0)
    filas_con_error = models.PositiveIntegerField(default=0)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.PENDIENTE)

    class Meta:
        managed = False
        db_table = 'importaciones'
        ordering = ['-fecha_importacion']

    def __str__(self):
        return f'{self.nombre_archivo} ({self.fecha_importacion:%Y-%m-%d %H:%M})'


class ImportacionFila(models.Model):
    class Resultado(models.TextChoices):
        VALIDA = 'VALIDA', 'Válida'
        DUPLICADA = 'DUPLICADA', 'Duplicada'
        ERROR = 'ERROR', 'Error'

    importacion = models.ForeignKey(Importacion, on_delete=models.CASCADE, related_name='filas')
    fila_excel = models.PositiveIntegerField()
    resultado = models.CharField(max_length=20, choices=Resultado.choices)
    mensaje = models.CharField(max_length=500, blank=True, null=True)
    pregunta = models.ForeignKey(Pregunta, on_delete=models.SET_NULL, blank=True, null=True,
                                 related_name='filas_importadas')

    class Meta:
        managed = False
        db_table = 'importacion_filas'
        ordering = ['importacion', 'fila_excel']
        unique_together = [('importacion', 'fila_excel')]

    def __str__(self):
        return f'Fila {self.fila_excel}: {self.resultado}'


class Intento(models.Model):
    class Estado(models.TextChoices):
        EN_CURSO = 'EN_CURSO', 'En curso'
        FINALIZADO = 'FINALIZADO', 'Finalizado'
        EXPIRADO = 'EXPIRADO', 'Expirado'

    cuestionario = models.ForeignKey(Cuestionario, on_delete=models.PROTECT, related_name='intentos')
    nombre_participante = models.CharField(max_length=150)
    codigo_participante = models.CharField(max_length=50)
    # numero_intento y fecha_vencimiento los calcula el trigger trg_intentos_bi
    numero_intento = models.PositiveIntegerField(default=0, editable=False)
    fecha_inicio = models.DateTimeField(default=timezone.now)
    fecha_vencimiento = models.DateTimeField(blank=True, null=True, editable=False)
    fecha_fin = models.DateTimeField(blank=True, null=True)
    duracion_segundos = models.PositiveIntegerField(blank=True, null=True)
    puntaje_obtenido = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0.00'))
    puntaje_total = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0.00'))
    calificacion = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    aprobado = models.BooleanField(blank=True, null=True)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.EN_CURSO)

    class Meta:
        managed = False
        db_table = 'intentos'
        ordering = ['-fecha_inicio']
        unique_together = [('cuestionario', 'codigo_participante', 'numero_intento')]

    def __str__(self):
        return f'{self.nombre_participante} - {self.cuestionario} (intento {self.numero_intento})'

    def save(self, *args, **kwargs):
        nuevo = self._state.adding
        super().save(*args, **kwargs)
        if nuevo:
            # Trae los valores que el trigger calculo al insertar
            self.refresh_from_db(fields=['numero_intento', 'fecha_vencimiento'])


class RespuestaIntento(models.Model):
    """Una fila por cada pregunta del intento (R09). opcion = None significa
    que la pregunta quedo sin responder."""
    intento = models.ForeignKey(Intento, on_delete=models.CASCADE, related_name='respuestas')
    pregunta = models.ForeignKey(Pregunta, on_delete=models.PROTECT, related_name='respuestas')
    # En MariaDB esta FK es compuesta (pregunta_id, opcion_id): la base
    # rechaza una opcion que no pertenezca a la pregunta.
    opcion = models.ForeignKey(OpcionRespuesta, on_delete=models.PROTECT, blank=True, null=True,
                               related_name='respuestas')
    orden_presentacion = models.PositiveIntegerField()
    es_correcta = models.BooleanField(blank=True, null=True)
    puntaje_posible = models.DecimalField(max_digits=6, decimal_places=2)
    puntaje_obtenido = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('0.00'))
    marcada_revision = models.BooleanField(default=False)
    fecha_respuesta = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'respuestas_intento'
        ordering = ['intento', 'orden_presentacion']
        unique_together = [('intento', 'pregunta')]

    def __str__(self):
        return f'{self.intento} - pregunta {self.orden_presentacion}'

