"""
Roles configurables.

La tabla roles_sistema la crea Django (managed = True, migración 0001 de esta
app). No toca las 9 tablas del simulador.
"""
from django.contrib.auth.models import Group
from django.db import models

from cuestionarios.funcionalidades import PERMISOS_META


class RolSistema(models.Model):
    """Datos extra de un rol. El rol es un Group de Django: sus permisos
    (las funcionalidades de cuestionarios/funcionalidades.py) se guardan en
    auth_group_permissions.

    Si activo = False, sus usuarios no tienen ninguna funcionalidad
    (cuestionarios/backends.py). Los predeterminados (Administrador y
    Estudiante) no se pueden borrar ni desactivar (cuestionarios/reglas.py).
    """
    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name='rol_sistema')
    descripcion = models.CharField(max_length=255, blank=True)
    activo = models.BooleanField(default=True)
    es_predeterminado = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'roles_sistema'
        ordering = ['-es_predeterminado', 'group__name']
        verbose_name = 'rol del sistema'
        verbose_name_plural = 'roles del sistema'
        # Las funcionalidades: un permiso de Django por cada una
        # ('seguridad.<codename>'). Sin los permisos por defecto
        # (add/change/delete/view_rolsistema).
        default_permissions = ()
        permissions = PERMISOS_META

    def __str__(self):
        return self.group.name

    @property
    def nombre(self):
        return self.group.name
