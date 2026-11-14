"""
Migración de datos: crea la configuración de los cuestionarios que ya
existían, con dueño = el primer administrador (superusuario o rol
Administrador, el de menor id). No modifica las tablas del simulador: solo
inserta filas en configuraciones_cuestionario.
"""
from django.db import migrations
from django.db.models import Q


def crear_configuraciones(apps, schema_editor):
    Cuestionario = apps.get_model('cuestionarios', 'Cuestionario')
    Configuracion = apps.get_model('evaluaciones', 'ConfiguracionCuestionario')
    User = apps.get_model('auth', 'User')
    administrador = (User.objects.filter(Q(is_superuser=True) | Q(groups__name='Administrador'))
                     .order_by('pk').first())
    con_configuracion = set(Configuracion.objects.values_list('cuestionario_id', flat=True))
    Configuracion.objects.bulk_create([
        Configuracion(cuestionario_id=pk, creado_por=administrador)
        for pk in Cuestionario.objects.values_list('pk', flat=True) if pk not in con_configuracion
    ])


def deshacer(apps, schema_editor):
    """Al revertir se borran solo las configuraciones sin contraseña ni
    cursos (las que creó esta migración)."""
    Configuracion = apps.get_model('evaluaciones', 'ConfiguracionCuestionario')
    Configuracion.objects.filter(clave_acceso='', cursos__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('evaluaciones', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [migrations.RunPython(crear_configuraciones, deshacer)]
