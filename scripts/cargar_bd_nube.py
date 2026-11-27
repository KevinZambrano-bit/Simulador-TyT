"""
Carga deploy/bd_nube.sql (de `manage.py exportar_bd_nube`) en MariaDB en la
nube con PyMySQL y TLS verificado. No necesita el cliente mysql/mariadb.

    python scripts/cargar_bd_nube.py [--env .env] [--sql deploy/bd_nube.sql]

- Lee DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME (y DB_SSL_CA opcional)
  del archivo indicado. Nunca imprime la contraseña.
- Crea la base si no existe (CREATE DATABASE IF NOT EXISTS) y se conecta a ella.
- Ejecuta cada sentencia; entiende los bloques DELIMITER $$ de los triggers.
- Si una sentencia falla, se detiene y muestra el error exacto y el inicio de
  la sentencia (sin datos sensibles).
"""
import argparse
import ssl
import sys
import time
from pathlib import Path

import certifi
import pymysql
from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent


def sentencias(script):
    """Separa el script en sentencias. Fuera de DELIMITER terminan en ';' al
    final de la línea (los textos nunca traen saltos de línea reales: el
    exportador los escribe como \\n); dentro de DELIMITER $$, en '$$'."""
    delimitador, actual = ';', []
    for linea in script.splitlines():
        limpia = linea.strip()
        if not actual and (not limpia or limpia.startswith('--')):
            continue
        if limpia.upper().startswith('DELIMITER '):
            delimitador = limpia.split(None, 1)[1]
            continue
        actual.append(linea)
        if limpia.endswith(delimitador):
            texto = '\n'.join(actual).rstrip()
            yield texto[: -len(delimitador)].rstrip()
            actual = []
    if actual:
        yield '\n'.join(actual)


def resumen(sentencia):
    primera = sentencia.strip().splitlines()[0]
    return primera[:120] + ('…' if len(primera) > 120 else '')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--env', default=str(RAIZ / '.env'))
    parser.add_argument('--sql', default=str(RAIZ / 'deploy' / 'bd_nube.sql'))
    opciones = parser.parse_args()

    variables = dotenv_values(opciones.env)
    faltan = [v for v in ('DB_HOST', 'DB_PORT', 'DB_USER', 'DB_PASSWORD', 'DB_NAME') if not variables.get(v)]
    if faltan:
        sys.exit(f'Faltan en {opciones.env}: {", ".join(faltan)}')
    base = variables['DB_NAME']
    # Verifica certificado y nombre del servidor. DB_SSL_CA puede ser relativo a la carpeta del proyecto.
    certificado = variables.get('DB_SSL_CA') or ''
    if certificado and not Path(certificado).is_absolute():
        certificado = str(RAIZ / certificado)
    if certificado and not Path(certificado).exists():
        sys.exit(f'DB_SSL_CA apunta a un archivo que no existe: {Path(certificado).name}')
    tls = {'ca': certificado or certifi.where()}
    print(f'Certificado CA: {Path(certificado).name if certificado else "certifi (sistema)"}')
    conexion_base = dict(host=variables['DB_HOST'], port=int(variables['DB_PORT']), user=variables['DB_USER'],
                         password=variables['DB_PASSWORD'], ssl=tls, charset='utf8mb4', connect_timeout=20,
                         autocommit=True)
    print(f'Servidor: {variables["DB_HOST"]}:{variables["DB_PORT"]}  usuario: {variables["DB_USER"]}  base: {base}')

    with pymysql.connect(**conexion_base) as conexion, conexion.cursor() as cursor:
        # El socket del cliente dice si va cifrado (detrás de un proxy, como SkySQL
        # serverless, el Ssl_cipher del servidor sale vacío aunque haya TLS).
        socket = conexion._sock
        if not isinstance(socket, ssl.SSLSocket):
            sys.exit('La conexión NO va cifrada: no se carga nada.')
        print(f'TLS: {socket.version()}, {socket.cipher()[0]} (certificado y host verificados)')
        try:
            cursor.execute(f'CREATE DATABASE IF NOT EXISTS `{base}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
            print(f'Base `{base}` lista (creada si no existía).')
        except pymysql.err.OperationalError as error:
            print(f'No se pudo crear la base (puede que ya exista o falte el permiso): {error.args}')

    script = Path(opciones.sql).read_text(encoding='utf-8')
    lista = list(sentencias(script))
    print(f'{len(lista)} sentencias en {opciones.sql}')
    inicio = time.time()
    with pymysql.connect(**conexion_base, database=base) as conexion, conexion.cursor() as cursor:
        for numero, sentencia in enumerate(lista, start=1):
            try:
                cursor.execute(sentencia)
            except pymysql.err.MySQLError as error:
                print(f'\nERROR en la sentencia {numero}: {resumen(sentencia)}')
                print(f'  {type(error).__name__}: {error.args}')
                sys.exit(1)
            if numero % 50 == 0:
                print(f'  {numero}/{len(lista)}…')
        cursor.execute("SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE()")
        triggers = sorted(fila[0] for fila in cursor.fetchall())
        cursor.execute("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
        tablas = cursor.fetchone()[0]
    print(f'Listo en {time.time() - inicio:.1f} s: {tablas} tablas, triggers: {", ".join(triggers) or "ninguno"}')


if __name__ == '__main__':
    main()
