"""
Piezas puras (sin base de datos) de `python manage.py exportar_bd_nube`.

Un servicio administrado (MariaDB Cloud y similares) rechaza:
- DEFINER=`usuario`@`host` en triggers, vistas y rutinas (exige SUPER);
- SQL SECURITY DEFINER en vistas;
- colaciones nuevas de MariaDB 11+ (utf8mb4_uca1400_*) si el servidor es anterior;
- CREATE DATABASE / USE / DROP DATABASE (la base ya la crea el proveedor).
"""
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal

_DEFINER = re.compile(r"\s*DEFINER\s*=\s*(`[^`]*`|'[^']*'|[^\s@]+)@(`[^`]*`|'[^']*'|[^\s*]+)", re.IGNORECASE)
_SEGURIDAD = re.compile(r'SQL\s+SECURITY\s+DEFINER', re.IGNORECASE)
_COLACION = re.compile(r'utf8mb4_uca1400_[a-z_]+', re.IGNORECASE)
_PROHIBIDAS = re.compile(r'^\s*(CREATE\s+DATABASE|DROP\s+DATABASE|USE\s+)', re.IGNORECASE | re.MULTILINE)
COLACION_COMPATIBLE = 'utf8mb4_unicode_ci'


def limpiar_sql(sentencia):
    """Quita DEFINER, cambia SQL SECURITY DEFINER por INVOKER y usa una
    colación que aceptan MariaDB 10.x y MySQL 8."""
    sentencia = _DEFINER.sub('', sentencia)
    sentencia = _SEGURIDAD.sub('SQL SECURITY INVOKER', sentencia)
    return _COLACION.sub(COLACION_COMPATIBLE, sentencia)


def problemas(script):
    """Lo que un servicio administrado rechazaría (vacío = listo)."""
    encontrados = []
    if re.search(r'\bDEFINER\s*=', script, re.IGNORECASE):
        encontrados.append('DEFINER')
    if _PROHIBIDAS.search(script):
        encontrados.append('CREATE/DROP DATABASE o USE')
    return encontrados


def literal(valor):
    """Valor de Python como literal SQL de MySQL/MariaDB."""
    if valor is None:
        return 'NULL'
    if isinstance(valor, bool):
        return '1' if valor else '0'
    if isinstance(valor, (int, float, Decimal)):
        return str(valor)
    if isinstance(valor, (bytes, bytearray, memoryview)):
        datos = bytes(valor)
        return '0x' + datos.hex() if datos else "''"
    if isinstance(valor, datetime):
        texto = valor.isoformat(sep=' ')
    elif isinstance(valor, (date, time)):
        texto = valor.isoformat()
    elif isinstance(valor, timedelta):
        segundos = int(valor.total_seconds())
        texto = f'{segundos // 3600:02d}:{segundos % 3600 // 60:02d}:{segundos % 60:02d}'
    else:
        texto = str(valor)
    reemplazos = {'\\': '\\\\', "'": "\\'", '\n': '\\n', '\r': '\\r', '\x00': '\\0', '\x1a': '\\Z'}
    return "'" + ''.join(reemplazos.get(c, c) for c in texto) + "'"


def nombre(identificador):
    return '`' + identificador.replace('`', '``') + '`'


def insert(tabla, columnas, filas):
    """INSERT con varias filas."""
    lista = ', '.join(nombre(c) for c in columnas)
    valores = ',\n'.join('(' + ', '.join(literal(v) for v in fila) + ')' for fila in filas)
    return f'INSERT INTO {nombre(tabla)} ({lista}) VALUES\n{valores};'
