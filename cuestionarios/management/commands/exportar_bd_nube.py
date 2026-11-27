"""
python manage.py exportar_bd_nube [--salida deploy/bd_nube.sql]

Genera, desde la base local y por la conexión de Django, un script para
cargar en MariaDB en la nube:

1. Tablas (SHOW CREATE TABLE) con sus CHECK, índices y llaves foráneas.
2. Datos (INSERT por lotes). Las columnas generadas no se insertan: la base
   las calcula. Sin datos: sesiones, lista negra de tokens y log del admin.
3. Vistas, rutinas y triggers DESPUÉS de los datos (así los triggers, como
   trg_intentos_bi, no se disparan al cargar los intentos históricos).

Quita DEFINER y todo lo que un servicio administrado rechaza (ver
cuestionarios/exportacion_sql.py). No incluye CREATE DATABASE, USE ni
DROP DATABASE: el script se ejecuta dentro de la base ya creada.

Solo debe usarse con la base de la demostración (datos ficticios). La
carpeta deploy/ está en .gitignore: el archivo no se sube al repositorio.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from cuestionarios.exportacion_sql import insert, limpiar_sql, nombre, problemas

SIN_DATOS = {'django_session', 'django_admin_log', 'token_blacklist_outstandingtoken',
             'token_blacklist_blacklistedtoken'}
LOTE = 200


class Command(BaseCommand):
    help = 'Exporta la base local (estructura, datos y triggers) a deploy/bd_nube.sql para la nube.'

    def add_arguments(self, parser):
        parser.add_argument('--salida', default=str(Path(settings.BASE_DIR) / 'deploy' / 'bd_nube.sql'))

    def handle(self, *args, **opciones):
        if connection.vendor != 'mysql':
            raise CommandError('Solo funciona con MySQL/MariaDB (la base actual es '
                               f'{connection.vendor}).')
        salida = Path(opciones['salida'])
        salida.parent.mkdir(parents=True, exist_ok=True)
        partes = ['-- Simulador Saber TyT: base para MariaDB en la nube (generado por exportar_bd_nube)',
                  '-- Ejecútelo DENTRO de la base ya creada por el proveedor.',
                  'SET NAMES utf8mb4;', "SET time_zone = '-05:00';", 'SET FOREIGN_KEY_CHECKS = 0;',
                  'SET UNIQUE_CHECKS = 0;', '']
        resumen = {'tablas': 0, 'filas': 0, 'vistas': 0, 'triggers': 0, 'rutinas': 0}
        with connection.cursor() as cursor:
            cursor.execute('SHOW FULL TABLES')
            objetos = cursor.fetchall()
            tablas = sorted(n for n, tipo in objetos if tipo == 'BASE TABLE')
            vistas = sorted(n for n, tipo in objetos if tipo == 'VIEW')

            for tabla in tablas:
                cursor.execute(f'SHOW CREATE TABLE {nombre(tabla)}')
                partes += [f'-- Tabla {tabla}', f'DROP TABLE IF EXISTS {nombre(tabla)};',
                           limpiar_sql(cursor.fetchone()[1]) + ';', '']
                resumen['tablas'] += 1

            for tabla in tablas:
                if tabla in SIN_DATOS:
                    continue
                cursor.execute(
                    'SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() '
                    "AND TABLE_NAME = %s AND EXTRA NOT LIKE %s AND EXTRA NOT LIKE %s AND EXTRA NOT LIKE %s "
                    'ORDER BY ORDINAL_POSITION', [tabla, '%GENERATED%', '%VIRTUAL%', '%PERSISTENT%'])
                columnas = [fila[0] for fila in cursor.fetchall()]
                cursor.execute(f'SELECT {", ".join(nombre(c) for c in columnas)} FROM {nombre(tabla)}')
                filas = cursor.fetchall()
                if not filas:
                    continue
                partes.append(f'-- Datos de {tabla} ({len(filas)} filas)')
                for inicio in range(0, len(filas), LOTE):
                    partes.append(insert(tabla, columnas, filas[inicio:inicio + LOTE]))
                partes.append('')
                resumen['filas'] += len(filas)

            for vista in vistas:
                cursor.execute(f'SHOW CREATE VIEW {nombre(vista)}')
                sentencia = limpiar_sql(cursor.fetchone()[1]).replace('CREATE ', 'CREATE OR REPLACE ', 1)
                partes += [f'-- Vista {vista}', sentencia + ';', '']
                resumen['vistas'] += 1

            partes.append('DELIMITER $$')
            cursor.execute('SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES '
                           'WHERE ROUTINE_SCHEMA = DATABASE() ORDER BY ROUTINE_NAME')
            for rutina, tipo in cursor.fetchall():
                cursor.execute(f'SHOW CREATE {tipo} {nombre(rutina)}')
                partes += [f'DROP {tipo} IF EXISTS {nombre(rutina)}$$', limpiar_sql(cursor.fetchone()[2]) + '$$', '']
                resumen['rutinas'] += 1
            cursor.execute('SHOW TRIGGERS')
            for trigger in sorted(fila[0] for fila in cursor.fetchall()):
                cursor.execute(f'SHOW CREATE TRIGGER {nombre(trigger)}')
                partes += [f'DROP TRIGGER IF EXISTS {nombre(trigger)}$$',
                           limpiar_sql(cursor.fetchone()[2]) + '$$', '']
                resumen['triggers'] += 1
            partes += ['DELIMITER ;', '', 'SET UNIQUE_CHECKS = 1;', 'SET FOREIGN_KEY_CHECKS = 1;', '']

        script = '\n'.join(partes)
        pendientes = problemas(script)
        if pendientes:
            raise CommandError('El script todavía tiene: ' + ', '.join(pendientes))
        salida.write_text(script, encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(f'Escrito {salida}'))
        self.stdout.write('  ' + ', '.join(f'{n} {k}' for k, n in resumen.items()))
        self.stdout.write('Cárguelo con: mysql --ssl -h <host> -P <puerto> -u <usuario> -p <base> < ' + str(salida))
