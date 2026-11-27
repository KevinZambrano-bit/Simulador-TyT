"""
python manage.py verificar_bd

Evidencia de la conexión a la base (local o en la nube) por la MISMA conexión
de Django que usa el sitio:

- SELECT 1 y SELECT VERSION()
- servidor, puerto, base y usuario (nunca la contraseña)
- si la conexión va cifrada con TLS (SHOW SESSION STATUS LIKE 'Ssl_cipher')
- zona horaria de la sesión (init_command de settings.py)
- filas de las tablas principales

Sale con código 1 si la base no responde.
"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection

from academico.models import Curso, Matricula, PeriodoAcademico
from cuestionarios.models import (
    Categoria, Cuestionario, CuestionarioPregunta, Importacion, Intento, OpcionRespuesta, Pregunta, RespuestaIntento,
)
from evaluaciones.models import ConfiguracionCuestionario, DetallePregunta

TABLAS = [Categoria, Pregunta, OpcionRespuesta, Cuestionario, CuestionarioPregunta, Intento, RespuestaIntento,
          Importacion, User, PeriodoAcademico, Curso, Matricula, ConfiguracionCuestionario, DetallePregunta]


class Command(BaseCommand):
    help = 'Verifica la conexión con la base de datos (versión, TLS y filas de las tablas principales).'

    @staticmethod
    def tls_del_socket(conexion):
        """'TLSv1.3, TLS_AES_256_GCM_SHA384, certificado verificado (emisor)' o ''."""
        import ssl
        socket = getattr(conexion, '_sock', None)
        if not isinstance(socket, ssl.SSLSocket):
            return ''
        texto = f'{socket.version()}, {socket.cipher()[0]}'
        if socket.context.verify_mode == ssl.CERT_REQUIRED:
            emisor = dict(par[0] for par in (socket.getpeercert() or {}).get('issuer', ()))
            texto += f', certificado verificado ({emisor.get("organizationName", "CA")})'
            if socket.context.check_hostname:
                texto += ' y host verificado'
        return texto

    def handle(self, *args, **opciones):
        ajustes = connection.settings_dict
        escribir = self.stdout.write
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
                uno = cursor.fetchone()[0]
                es_mysql = connection.vendor == 'mysql'
                version = zona = cifrado = cliente_tls = None
                if es_mysql:
                    cursor.execute('SELECT VERSION()')
                    version = cursor.fetchone()[0]
                    cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                    fila = cursor.fetchone()
                    cifrado = fila[1] if fila else ''
                    cursor.execute('SELECT @@session.time_zone')
                    zona = cursor.fetchone()[0]
                    cliente_tls = self.tls_del_socket(connection.connection)
                else:
                    version = f'{connection.vendor} {connection.Database.sqlite_version}' \
                        if connection.vendor == 'sqlite' else connection.vendor
        except OperationalError as error:
            raise CommandError(f'No hay conexión con {ajustes.get("HOST") or "la base"}: {error}')

        escribir(self.style.MIGRATE_HEADING('Conexión con la base de datos'))
        escribir(f'  SELECT 1            {uno}')
        escribir(f'  Versión             {version}')
        escribir(f'  Servidor            {ajustes.get("HOST") or "(local)"}:{ajustes.get("PORT") or "-"}')
        escribir(f'  Base / usuario      {ajustes.get("NAME")} / {ajustes.get("USER") or "-"}')
        if es_mysql:
            # Dos miradas: el socket de Django (cliente) y lo que ve MariaDB. Detrás de un
            # proxy (SkySQL serverless) el TLS termina en el proxy y Ssl_cipher sale vacío.
            if cliente_tls:
                escribir(self.style.SUCCESS(f'  TLS (cliente)       sí: {cliente_tls}'))
            else:
                escribir(self.style.WARNING('  TLS (cliente)       no (la conexión no va cifrada; en la nube use DB_SSL=true)'))
            escribir(f'  Ssl_cipher (server) {cifrado or "vacío (TLS terminado en el proxy o sin TLS)"}')
            escribir(f'  Zona horaria        {zona}')
        else:
            escribir('  TLS                 no aplica (no es MySQL/MariaDB)')

        escribir(self.style.MIGRATE_HEADING('\nFilas por tabla'))
        for modelo in TABLAS:
            escribir(f'  {modelo._meta.db_table:<32}{modelo.objects.count():>8}')
        self.stdout.write(self.style.SUCCESS('\nLa base responde correctamente.'))
