from django.apps import AppConfig


class EvaluacionesConfig(AppConfig):
    """Datos extra de cuestionarios y preguntas (tablas propias, por
    migración): dueño, contraseña, cursos asignados y dificultad. No cambia
    las 9 tablas del simulador. Es una app aparte por la misma razón que
    `seguridad` y `academico` (migraciones propias, después de auth)."""
    default_auto_field = "django.db.models.BigAutoField"
    name = "evaluaciones"
    verbose_name = "Evaluaciones"
