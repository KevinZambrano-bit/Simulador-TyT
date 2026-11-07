from django.apps import AppConfig


class AcademicoConfig(AppConfig):
    """Períodos académicos, cursos y matrículas (tablas propias, por
    migración). Es una app aparte por la misma razón que `seguridad`: sus
    migraciones corren después de las de auth (Matricula apunta a User) y no
    dependen de las 9 tablas del simulador ni del test runner de cuestionarios."""
    default_auto_field = "django.db.models.BigAutoField"
    name = "academico"
    verbose_name = "Académico"
