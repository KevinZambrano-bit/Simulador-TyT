"""
Datos de la prueba de extremo a extremo (docs/GUION_PRUEBA_E2E.md).

Un solo lugar para: las 10 preguntas de excel/plantilla_e2e_correcta.xlsx,
las filas con errores de excel/plantilla_e2e_con_errores.xlsx, cuántas
responde bien cada estudiante y los resultados que debe mostrar la pantalla
"Resultados de la evaluación". La prueba PreparacionDemoE2ETests recorre el
guion con estos datos y comprueba esos resultados.

Todas las preguntas valen 1 punto; respuesta correcta siempre en la opción
indicada en la columna respuesta_correcta.
"""
from decimal import Decimal

from openpyxl.styles import Font, PatternFill

from .importador import ENCABEZADOS, crear_plantilla

# (categoria, tipo, texto_base, pregunta, a, b, c, d, respuesta, justificación, puntaje, dificultad)
PREGUNTAS = [
    # Lectura crítica: preguntas 1 a 4
    ('Lectura crítica', 'MULTIPLE', 'El río Putumayo es una vía de transporte y de comercio para las comunidades '
     'que viven en sus orillas.', '¿Cuál es la idea principal del texto?',
     'El río sirve para transportarse y comerciar', 'El río es peligroso', 'El río está contaminado', '', 'A',
     'El texto dice que el río es una vía de transporte y de comercio.', 1, 'BAJA'),
    ('Lectura crítica', 'MULTIPLE', '', 'En la frase "La reunión se aplazó por la lluvia", ¿qué significa aplazó?',
     'Se adelantó', 'Se dejó para después', 'Se canceló para siempre', 'Se realizó', 'B',
     'Aplazar es dejar algo para un momento posterior.', 1, 'BAJA'),
    ('Lectura crítica', 'MULTIPLE', '', '¿Qué tipo de texto busca convencer al lector de una opinión?',
     'Narrativo', 'Descriptivo', 'Argumentativo', 'Instructivo', 'C',
     'El texto argumentativo defiende una tesis con razones para convencer.', 1, 'MEDIA'),
    ('Lectura crítica', 'VERDADERO_FALSO', '', 'Una conclusión es una idea que se deduce de lo dicho en el texto.',
     'Verdadero', 'Falso', '', '', 'A',
     'La conclusión se obtiene a partir de las ideas del texto.', 1, 'MEDIA'),
    # Razonamiento cuantitativo: preguntas 5 a 7
    ('Razonamiento cuantitativo', 'MULTIPLE', '', '¿Cuánto es el 20 % de 150?', '20', '30', '35', '15', 'B',
     '150 x 20 / 100 = 30.', 1, 'BAJA'),
    ('Razonamiento cuantitativo', 'MULTIPLE', '', 'Si 3 cuadernos cuestan 12.000 pesos, ¿cuánto cuestan 5?',
     '15.000', '18.000', '20.000', '24.000', 'C', 'Cada cuaderno cuesta 4.000; 5 x 4.000 = 20.000.', 1, 'MEDIA'),
    ('Razonamiento cuantitativo', 'MULTIPLE', '', 'El promedio de 4, 6, 8 y 10 es:', '6', '7', '8', '9', 'B',
     '(4 + 6 + 8 + 10) / 4 = 28 / 4 = 7.', 1, 'ALTA'),
    # Inglés: preguntas 8 a 10
    ('Inglés', 'MULTIPLE', '', 'Choose the correct option: "She ___ to school every day."',
     'go', 'goes', 'going', 'gone', 'B', 'Con she (tercera persona) el presente simple lleva -s: goes.', 1, 'MEDIA'),
    ('Inglés', 'MULTIPLE', '', 'What is the past tense of "buy"?', 'buyed', 'bought', 'buys', 'buying', 'B',
     'Buy es irregular: su pasado es bought.', 1, 'ALTA'),
    ('Inglés', 'VERDADERO_FALSO', '', '"I have lived here since five years" is grammatically correct.',
     'Verdadero', 'Falso', '', '', 'B', 'Con un período de tiempo se usa for: "for five years".', 1, 'ALTA'),
]

# Filas que se agregan en el archivo con errores (después de las 10 válidas)
FILAS_CON_ERRORES = [
    ('Lectura crítica', 'MULTIPLE', '', '', 'Opción 1', 'Opción 2', '', '', 'A', '', 1, 'BAJA'),        # enunciado vacío
    ('Inglés', 'MULTIPLE', '', 'Choose the synonym of "big".', 'small', 'large', 'thin', 'short', 'E',
     '', 1, 'BAJA'),                                                                                     # respuesta E
    ('Inglés', 'VERDADERO_FALSO', '', '"Dog" means perro.', 'Verdadero', 'Falso', 'Tal vez', '', 'C',
     '', 1, 'BAJA'),                                                                                     # V/F con C
    ('Razonamiento cuantitativo', 'MULTIPLE', '', '¿Cuánto es 9 x 9?', '18', '81', '99', '', 'B', '', 0,
     'BAJA'),                                                                                            # puntaje 0
    PREGUNTAS[1],                                                                                        # duplicada
]
ESPERADO_CON_ERRORES = {'total': 15, 'validas': 10, 'duplicadas': 1, 'errores': 4}

# Cuántas preguntas (las primeras N, en orden) responde bien cada estudiante;
# las demás las responde mal. Nota = N / 10 x 5.
ESTUDIANTES = [
    ('EST-E2E-1', 'Valeria', 'Muñoz Jojoa', 9),     # 4,50 aprueba
    ('EST-E2E-2', 'Andrés', 'Chindoy Pai', 7),      # 3,50 aprueba
    ('EST-E2E-3', 'Camila', 'Rosero Erazo', 5),     # 2,50 reprueba
    ('EST-E2E-4', 'Julián', 'Benavides Ortiz', 3),  # 1,50 reprueba
]
DOCENTE = ('DOC-DEMO', 'Patricia', 'Quinchoa Mutumbajoy')

ESPERADO = {
    'participantes': 4, 'aprobados': 2, 'reprobados': 2, 'promedio': Decimal('3.00'),
    'minima': Decimal('1.50'), 'maxima': Decimal('4.50'),
    'notas': {'EST-E2E-1': Decimal('4.50'), 'EST-E2E-2': Decimal('3.50'),
              'EST-E2E-3': Decimal('2.50'), 'EST-E2E-4': Decimal('1.50')},
    'distribucion': [0, 1, 1, 1, 1],                    # 0–1, 1–2, 2–3, 3–4, 4–5
    # (aciertos, registradas) por eje: 15/16 = 93,8 %, 7/12 = 58,3 %, 2/12 = 16,7 %
    'ejes': {'Lectura crítica': (15, 16), 'Razonamiento cuantitativo': (7, 12), 'Inglés': (2, 12)},
    'mejor_eje': 'Lectura crítica', 'eje_dificil': 'Inglés',
    'mas_fallada': 10,                                  # número de la pregunta (nadie la acierta)
}


def letra_correcta(numero):
    """Letra correcta de la pregunta `numero` (1 a 10)."""
    return PREGUNTAS[numero - 1][8]


def letra_incorrecta(numero):
    """Una opción incorrecta con texto (para responder mal)."""
    fila = PREGUNTAS[numero - 1]
    opciones = [letra for letra, texto in zip('ABCD', fila[4:8]) if texto]
    return next(letra for letra in opciones if letra != fila[8])


def crear_libro(filas):
    """Libro con la hoja Preguntas (estas filas) y la hoja Instrucciones de
    la plantilla oficial (importador.crear_plantilla)."""
    libro = crear_plantilla()
    hoja = libro['Preguntas']
    hoja.delete_rows(2, hoja.max_row)  # quita la fila de ejemplo
    for fila in filas:
        hoja.append(list(fila))
    for celda in hoja[1]:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='0D6EFD')
    assert [c.value for c in hoja[1]] == ENCABEZADOS
    return libro


def guardar_excel(carpeta):
    """Escribe los dos archivos de la demostración en `carpeta`."""
    rutas = {
        'correcta': carpeta / 'plantilla_e2e_correcta.xlsx',
        'con_errores': carpeta / 'plantilla_e2e_con_errores.xlsx',
    }
    crear_libro(PREGUNTAS).save(rutas['correcta'])
    crear_libro(PREGUNTAS + FILAS_CON_ERRORES).save(rutas['con_errores'])
    return rutas
