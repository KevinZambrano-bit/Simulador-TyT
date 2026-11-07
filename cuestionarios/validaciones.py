"""
Reglas de una pregunta, compartidas por el formulario (Avance 4) y por la
importación desde Excel (Avance 5).

Las dos entradas de datos usan estas mismas funciones; así una pregunta que
el formulario rechaza también se rechaza en el Excel, con el mismo mensaje.

Cada función lanza django.core.exceptions.ValidationError cuando la regla no
se cumple:
- en forms.py, Django muestra ese error junto al campo o arriba del formset;
- en importador.py se captura y su texto queda como mensaje de la fila.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError

from .utils import LETRAS

MULTIPLE = 'MULTIPLE'
VERDADERO_FALSO = 'VERDADERO_FALSO'


def validar_enunciado(enunciado):
    """Enunciado obligatorio (igual que el CHECK ck_preguntas_enunciado:
    no basta con espacios). Devuelve el enunciado sin espacios a los lados."""
    enunciado = (enunciado or '').strip()
    if not enunciado:
        raise ValidationError('El enunciado es obligatorio.')
    return enunciado


def validar_puntaje(puntaje):
    """Puntaje mayor que cero (igual que el CHECK ck_preguntas_puntaje)."""
    if puntaje is None:
        raise ValidationError('El puntaje es obligatorio.')
    if Decimal(puntaje) <= 0:
        raise ValidationError('El puntaje debe ser mayor que cero.')
    return puntaje


def validar_opciones(tipo, opciones):
    """Reglas que miran todas las opciones juntas.

    tipo      'MULTIPLE', 'VERDADERO_FALSO' o None (tipo desconocido: solo
              se revisa R05).
    opciones  lista de (letra, texto, es_correcta) de las opciones que
              tienen texto.

    Devuelve (textos en orden de letra, letra correcta) para calcular el hash
    y guardar. Si algo falla, lanza ValidationError con todos los errores.
    """
    opciones = sorted(opciones, key=lambda opcion: opcion[0])
    letras = [letra for letra, _, _ in opciones]
    errores = []

    # 1. Reglas según el tipo de pregunta
    if tipo == VERDADERO_FALSO:
        # R06: solo A y B, y las dos son obligatorias
        if letras != ['A', 'B']:
            errores.append(
                'R06: una pregunta de verdadero o falso debe tener exactamente las '
                'opciones A y B (quite las opciones C y D).'
            )
    elif tipo == MULTIPLE:
        if not 2 <= len(letras) <= 4:
            errores.append('Una pregunta de selección múltiple debe tener entre 2 y 4 opciones.')
        # Letras consecutivas desde la A: A,B / A,B,C / A,B,C,D
        elif letras != LETRAS[:len(letras)]:
            errores.append(
                'Las opciones deben ir seguidas desde la A, sin saltar letras '
                f'(se recibieron: {", ".join(letras)}).'
            )

    # 2. R05: exactamente una opción correcta
    correctas = [letra for letra, _, es_correcta in opciones if es_correcta]
    if len(correctas) == 0:
        errores.append('R05: marque cuál es la opción correcta.')
    elif len(correctas) > 1:
        errores.append(f'R05: solo puede haber una opción correcta (marcó {", ".join(correctas)}).')

    if errores:
        raise ValidationError(errores)
    return [texto for _, texto, _ in opciones], correctas[0]
