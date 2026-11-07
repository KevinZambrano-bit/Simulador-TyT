"""
python manage.py crear_roles [--demo]

Idempotente (se puede correr las veces que se quiera):

1. Crea o actualiza los permisos de las funcionalidades (funcionalidades.py).
2. Crea los roles predeterminados Administrador y Estudiante con sus
   funcionalidades. Si ya existen no les quita lo que el administrador haya
   configurado; solo garantiza que sigan activos, marcados como
   predeterminados y que el Administrador conserve gestionar_usuarios y
   gestionar_roles.
3. Reemplaza el rol fijo "Docente" del avance anterior (un grupo sin
   RolSistema): sus usuarios pasan al rol personalizado "Docente Evaluador".
4. Los superusuarios sin rol quedan con el rol Administrador.

Con --demo crea además el rol "Docente Evaluador" y las cuentas de
cuentas_demo.py (ADM-001, DOC-014, EST-2031 y la inactiva EST-2044). Las
contraseñas se leen de .env (DEMO_CLAVE_*); si falta alguna no se crea nada.

Solo usa tablas de Django (auth_*, roles_sistema). No toca las 9 tablas del
simulador.
"""
import os

from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cuestionarios.cuentas_demo import CUENTAS_DEMO
from cuestionarios.funcionalidades import (
    ADMINISTRADOR, APP, FUNCIONALIDADES, PROTEGIDAS_ADMINISTRADOR, ROL_DEMO, ROLES_PREDETERMINADOS,
)
from seguridad.models import RolSistema
from cuestionarios.permisos import asignar_rol, rol_de

ROL_FIJO_ANTERIOR = 'Docente'


class Command(BaseCommand):
    help = 'Crea los permisos y roles predeterminados y, con --demo, el rol y las cuentas de demostración.'

    def add_arguments(self, parser):
        parser.add_argument('--demo', action='store_true',
                            help='Crea también el rol "Docente Evaluador" y las cuentas de demostración.')

    def handle(self, *args, **opciones):
        if opciones['demo']:
            faltan = [c['variable_clave'] for c in CUENTAS_DEMO if not os.getenv(c['variable_clave'])]
            if faltan:
                raise CommandError('Faltan en .env las contraseñas de demostración: ' + ', '.join(faltan)
                                   + '. Cópielas de .env.example y cámbielas.')
        with transaction.atomic():
            self.crear_permisos()
            for nombre, datos in ROLES_PREDETERMINADOS.items():
                self.crear_predeterminado(nombre, datos)
            self.reemplazar_rol_fijo()
            self.superusuarios_sin_rol()
            if opciones['demo']:
                self.crear_rol(ROL_DEMO['nombre'], ROL_DEMO['descripcion'], ROL_DEMO['funcionalidades'])
                filas = self.crear_cuentas_demo()
        if opciones['demo']:
            self.imprimir_credenciales(filas)

    # ----------------------------------------------------------- permisos

    def crear_permisos(self):
        tipo = ContentType.objects.get_for_model(RolSistema)
        creados = 0
        for codename, nombre, *_ in FUNCIONALIDADES:
            permiso, creado = Permission.objects.get_or_create(
                content_type=tipo, codename=codename, defaults={'name': nombre})
            if not creado and permiso.name != nombre:
                permiso.name = nombre
                permiso.save(update_fields=['name'])
            creados += creado
        self.stdout.write(f'Funcionalidades: {len(FUNCIONALIDADES)} ({creados} nuevas)')

    def permisos(self, codenames):
        return Permission.objects.filter(content_type__app_label=APP, codename__in=codenames)

    # -------------------------------------------------------------- roles

    def crear_predeterminado(self, nombre, datos):
        grupo, creado = Group.objects.get_or_create(name=nombre)
        rol, rol_creado = RolSistema.objects.get_or_create(group=grupo)
        if creado or rol_creado:
            rol.descripcion = datos['descripcion']
            grupo.permissions.add(*self.permisos(datos['funcionalidades']))
        rol.activo = True
        rol.es_predeterminado = True
        rol.save()
        if nombre == ADMINISTRADOR:
            grupo.permissions.add(*self.permisos(PROTEGIDAS_ADMINISTRADOR))
        estado = self.style.SUCCESS('creado') if (creado or rol_creado) else 'ya existía'
        self.stdout.write(f'Rol {nombre} (predeterminado): {estado}')

    def crear_rol(self, nombre, descripcion, funcionalidades):
        grupo, creado = Group.objects.get_or_create(name=nombre)
        rol, rol_creado = RolSistema.objects.get_or_create(group=grupo, defaults={'descripcion': descripcion})
        if creado or rol_creado:
            grupo.permissions.add(*self.permisos(funcionalidades))
        estado = self.style.SUCCESS('creado') if (creado or rol_creado) else 'ya existía'
        self.stdout.write(f'Rol {nombre} (personalizado): {estado}')
        return grupo

    def reemplazar_rol_fijo(self):
        """El grupo "Docente" del avance anterior no es un rol configurable:
        sus usuarios pasan a "Docente Evaluador" y el grupo se borra."""
        anterior = Group.objects.filter(name=ROL_FIJO_ANTERIOR, rol_sistema__isnull=True).first()
        if anterior is None:
            return
        nuevo = self.crear_rol(ROL_DEMO['nombre'], ROL_DEMO['descripcion'], ROL_DEMO['funcionalidades'])
        usuarios = list(anterior.user_set.all())
        for usuario in usuarios:
            asignar_rol(usuario, nuevo)
        anterior.delete()
        self.stdout.write(self.style.WARNING(
            f'Rol fijo "{ROL_FIJO_ANTERIOR}" reemplazado por "{nuevo.name}" ({len(usuarios)} usuario(s) movidos).'))

    def superusuarios_sin_rol(self):
        administrador = Group.objects.get(name=ADMINISTRADOR)
        for usuario in User.objects.filter(is_superuser=True):
            if rol_de(usuario) is None:
                asignar_rol(usuario, administrador)
                self.stdout.write(f'Superusuario {usuario.username}: rol Administrador asignado.')

    # -------------------------------------------------------------- demo

    def crear_cuentas_demo(self):
        filas = []
        for cuenta in CUENTAS_DEMO:
            usuario, creado = User.objects.get_or_create(username=cuenta['username'])
            usuario.first_name = cuenta['first_name']
            usuario.last_name = cuenta['last_name']
            usuario.email = cuenta['email']
            usuario.is_active = cuenta['activo']
            usuario.set_password(os.environ[cuenta['variable_clave']])
            usuario.save()
            asignar_rol(usuario, Group.objects.get(name=cuenta['rol']))
            filas.append((cuenta, creado))
        return filas

    def imprimir_credenciales(self, filas):
        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING('Cuentas de demostración (contraseñas tomadas de .env):'))
        self.stdout.write(f'  {"Rol":<19}{"Usuario":<11}{"Correo":<32}{"Contraseña":<24}Estado')
        for cuenta, creado in filas:
            estado = 'activa' if cuenta['activo'] else 'INACTIVA'
            accion = 'creada' if creado else 'actualizada'
            self.stdout.write(f'  {cuenta["rol"]:<19}{cuenta["username"]:<11}{cuenta["email"]:<32}'
                              f'{os.environ[cuenta["variable_clave"]]:<24}{estado} ({accion})')
        self.stdout.write(self.style.SUCCESS(
            '\nListo. Entre en http://127.0.0.1:8000/acceso/ o pida un token en POST /api/auth/login/.'))
