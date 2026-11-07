"""
Test runner para modelos con managed = False.

Problema: los modelos de `cuestionarios` tienen managed = False porque las
tablas las crea el script SQL. Al correr `python manage.py test`, Django crea
una base vacía (test_simulador_tyt) y aplica las migraciones, pero las
migraciones de un modelo no gestionado NO crean tabla. Las pruebas fallarían
con "Table 'test_simulador_tyt.preguntas' doesn't exist".

Solución, solo mientras corren las pruebas:
  1. Se pone managed = True en los modelos no gestionados de la app.
  2. Se desactivan las migraciones de `cuestionarios` (MIGRATION_MODULES =
     None). Así Django crea las tablas directamente desde los modelos, como
     hacía `syncdb`. Si no se hiciera esto, Django seguiría leyendo el
     managed = False guardado en 0001_initial.py y no crearía nada.

La base real (simulador_tyt) no se toca: Django usa una base de pruebas
aparte que crea al empezar y borra al terminar. Los modelos de la aplicación
siguen con managed = False; el cambio dura solo en memoria durante las
pruebas.

Nota: las tablas de prueba salen de los modelos, así que no tienen los CHECK,
triggers ni la columna marca_correcta del script. Por eso las pruebas
comprueban las validaciones de Django, que deben atrapar los errores antes
de llegar a la base.
"""
from django.apps import apps
from django.test.runner import DiscoverRunner
from django.test.utils import override_settings

APPS_CON_TABLAS_DEL_SCRIPT = ['cuestionarios']


class UnmanagedModelTestRunner(DiscoverRunner):

    def setup_test_environment(self, *args, **kwargs):
        self.modelos_no_gestionados = [
            modelo
            for etiqueta in APPS_CON_TABLAS_DEL_SCRIPT
            for modelo in apps.get_app_config(etiqueta).get_models()
            if not modelo._meta.managed
        ]
        for modelo in self.modelos_no_gestionados:
            modelo._meta.managed = True

        self.sin_migraciones = override_settings(
            MIGRATION_MODULES={etiqueta: None for etiqueta in APPS_CON_TABLAS_DEL_SCRIPT}
        )
        self.sin_migraciones.enable()
        super().setup_test_environment(*args, **kwargs)

    def teardown_test_environment(self, *args, **kwargs):
        super().teardown_test_environment(*args, **kwargs)
        self.sin_migraciones.disable()
        for modelo in self.modelos_no_gestionados:
            modelo._meta.managed = False
