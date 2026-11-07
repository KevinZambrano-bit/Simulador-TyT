"""
Funciones de apoyo que no dependen de formularios ni de vistas.

Están en un módulo aparte para reutilizarlas en el Avance 5 (importar
preguntas desde Excel): la pantalla de crear/editar y el importador deben
calcular el hash exactamente igual, o no detectarían los duplicados.
"""
import hashlib
import re

LETRAS = ['A', 'B', 'C', 'D']


# ---------------------------------------------------------- tildes dañadas
# Cuando un texto UTF-8 se lee como Windows-1252 (cp1252), cada letra con
# tilde se convierte en dos caracteres: 'í' (bytes C3 AD) -> 'Ã' + '\xad'.
# Si eso pasa dos veces queda 'ÃƒÂ\xad'. Para deshacerlo se vuelve a sacar
# el byte de cada carácter con cp1252 y se leen esos bytes como UTF-8.
#
# MariaDB (charset latin1) y HeidiSQL guardan los 5 bytes que cp1252 no
# define (81, 8D, 8F, 90, 9D) como el carácter U+0081, U+008D, etc.; por eso
# esos bytes se toman tal cual.

def _byte_cp1252(caracter):
    try:
        return caracter.encode('cp1252')
    except UnicodeEncodeError:
        return bytes([ord(caracter)])  # solo se llama con caracteres de la tabla


# Bytes 80..BF de UTF-8 vistos como cp1252 ('€', 'ƒ', '\xad'...) o como
# latin-1 (caracteres de control U+0080..U+009F)
_CONTINUACION = ''.join(re.escape(bytes([b]).decode('cp1252', errors='ignore') + chr(b))
                        for b in range(0x80, 0xC0))
# Una secuencia UTF-8 vista en cp1252: un carácter inicial (Â..ô) seguido de
# 1, 2 o 3 caracteres de continuación. Solo se reparan estas secuencias, así
# las letras con tilde que ya están bien ('ñ', 'é') nunca se tocan.
_SECUENCIA_DANADA = re.compile(
    f'[Â-ß][{_CONTINUACION}]'
    f'|[à-ï][{_CONTINUACION}]{{2}}'
    f'|[ð-ô][{_CONTINUACION}]{{3}}'
)


def _reparar_secuencia(coincidencia):
    trozo = coincidencia.group()
    try:
        return b''.join(_byte_cp1252(c) for c in trozo).decode('utf-8')
    except UnicodeDecodeError:
        return trozo  # no era un carácter UTF-8 válido: se deja igual


def reparar_texto(texto):
    """Deshace la doble (o simple) codificación de tildes y eñes.

    'Lectura crÃƒÂ\\xadtica' -> 'Lectura crÃ\\xadtica' -> 'Lectura crítica'

    Repite el paso hasta que el texto deja de cambiar. Un texto que ya está
    bien, o None, se devuelve igual.
    """
    if not texto:
        return texto
    actual = texto
    while True:
        siguiente = _SECUENCIA_DANADA.sub(_reparar_secuencia, actual)
        if siguiente == actual:
            break
        actual = siguiente
    # Solo se acepta si quedaron menos secuencias dañadas que al principio
    if len(_SECUENCIA_DANADA.findall(actual)) < len(_SECUENCIA_DANADA.findall(texto)):
        return actual
    return texto


def normalizar_texto(texto):
    """Deja el texto en una forma única para comparar:

    - None se trata como texto vacío (texto_base es opcional).
    - split() sin argumentos corta por cualquier espacio, tabulación o salto
      de línea y descarta los vacíos; al volver a unir con un solo espacio se
      eliminan los espacios repetidos y los del inicio y el final.
    - lower() pasa todo a minúsculas.

    Ejemplo: '  El   PROMEDIO\\n es: ' -> 'el promedio es:'
    """
    if texto is None:
        return ''
    return ' '.join(str(texto).split()).lower()


def calcular_hash_pregunta(tipo, texto_base, enunciado, opciones):
    """Calcula el hash_unico de una pregunta con SHA-256.

    tipo        'MULTIPLE' o 'VERDADERO_FALSO'
    texto_base  texto de lectura (puede ser None)
    enunciado   pregunta
    opciones    textos de las opciones EN ORDEN DE LETRA (A, B, C, D)

    Cada parte se normaliza y se unen con '|' como separador. El separador
    evita que dos preguntas distintas den la misma cadena (por ejemplo,
    enunciado 'ab' + opción 'c' frente a enunciado 'a' + opción 'bc').

    Cuál opción es la correcta NO entra en el hash: la misma pregunta con
    otra respuesta marcada se considera la misma pregunta (un error a
    corregir, no una pregunta nueva).
    """
    partes = [normalizar_texto(tipo), normalizar_texto(texto_base), normalizar_texto(enunciado)]
    partes += [normalizar_texto(texto) for texto in opciones]
    cadena = '|'.join(partes)
    return hashlib.sha256(cadena.encode('utf-8')).hexdigest()


def mensaje_error_bd(error):
    """Extrae el texto legible de un error de MariaDB.

    mysqlclient guarda (código, mensaje) en error.args; por ejemplo, el
    SIGNAL de un trigger llega como (1644, 'R06: una pregunta de ...').
    """
    if len(error.args) > 1:
        return str(error.args[1])
    return str(error)
