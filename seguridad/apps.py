from django.apps import AppConfig


class SeguridadConfig(AppConfig):
    """Tablas propias de la seguridad (roles configurables). Tiene sus
    propias migraciones, que corren después de las de auth; así no depende
    de las 9 tablas del simulador ni del test runner de cuestionarios."""
    default_auto_field = "django.db.models.BigAutoField"
    name = "seguridad"
    verbose_name = "Seguridad"
