"""
Importación de preguntas desde Excel (Avance 5).

El trabajo se divide en tres pasos, cada uno en su función:

1. leer_excel()            lee el .xlsx con openpyxl y devuelve las filas.
2. clasificar_filas()      revisa cada fila y la marca VALIDA, DUPLICADA o
                           ERROR, sin guardar nada en el banco.
3. confirmar_importacion() guarda en el banco las filas válidas y las
                           relaciona con el cuestionario.

Las vistas (views.py) solo llaman a estas funciones, registran la
Importacion y muestran los resultados.
"""
import zipfile
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import Max
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException

from evaluaciones.models import DetallePregunta

from .models import Categoria, CuestionarioPregunta, ImportacionFila, OpcionRespuesta, Pregunta
from .utils import LETRAS, calcular_hash_pregunta
from .validaciones import MULTIPLE, VERDADERO_FALSO, validar_enunciado, validar_opciones, validar_puntaje

# Columnas de la plantilla, en orden
ENCABEZADOS = [
    'categoria', 'tipo', 'texto_base', 'pregunta', 'opcion_a', 'opcion_b', 'opcion_c',
    'opcion_d', 'respuesta_correcta', 'retroalimentacion', 'puntaje', 'dificultad',
]
DIFICULTADES = [valor for valor, _ in DetallePregunta.Dificultad.choices]  # BAJA, MEDIA, ALTA
# Las demás columnas pueden faltar en el archivo (se toman como vacías)
ENCABEZADOS_OBLIGATORIOS = [
    'categoria', 'tipo', 'pregunta', 'opcion_a', 'opcion_b', 'respuesta_correcta',
]
COLUMNA_OPCION = {letra: f'opcion_{letra.lower()}' for letra in LETRAS}

FILA_EJEMPLO = [
    'Razonamiento cuantitativo', 'MULTIPLE', '', '¿Cuánto es el 10 % de 250?',
    '2,5', '25', '250', '2.500', 'B', 'El 10 % de un número es ese número dividido entre 10.', 1, 'BAJA',
]

PUNTAJE_POR_DEFECTO = Decimal('1.00')
PUNTAJE_MAXIMO = Decimal('9999.99')  # la columna es DECIMAL(6,2)


class ErrorArchivo(Exception):
    """El archivo completo no se puede importar (formato o encabezados)."""


# ------------------------------------------------------- 1. Leer el Excel

def a_texto(valor):
    """Convierte el valor de una celda en texto sin espacios a los lados.

    openpyxl devuelve números como int o float: una opción escrita 7 en
    Excel llega como 7 (o 7.0) y debe quedar como '7', no '7.0'.
    """
    if valor is None:
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).strip()


def normalizar_encabezado(valor):
    """'  Opcion A ' -> 'opcion_a'"""
    return '_'.join(a_texto(valor).lower().split())


def leer_excel(archivo):
    """Lee la primera hoja del .xlsx.

    - La fila 1 tiene los encabezados; los datos empiezan en la fila 2.
    - Se ubica cada columna por el nombre del encabezado, no por su
      posición, así el archivo puede traer las columnas en otro orden.
    - Las filas totalmente vacías se ignoran.

    Devuelve una lista de (número de fila en Excel, {encabezado: texto}).
    Lanza ErrorArchivo si el archivo no se puede leer o faltan encabezados.
    """
    try:
        # read_only: lee fila por fila sin cargar todo el libro en memoria
        # data_only: si una celda tiene fórmula, trae el valor calculado
        libro = load_workbook(archivo, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError):
        raise ErrorArchivo('El archivo no es un Excel .xlsx válido.')

    try:
        filas_excel = libro.active.iter_rows(values_only=True)
        primera = next(filas_excel, None)
        if primera is None:
            raise ErrorArchivo('El archivo está vacío: la fila 1 debe tener los encabezados.')

        # Posición de cada encabezado conocido: {'categoria': 0, 'tipo': 1, ...}
        posiciones = {}
        for indice, valor in enumerate(primera):
            nombre = normalizar_encabezado(valor)
            if nombre in ENCABEZADOS and nombre not in posiciones:
                posiciones[nombre] = indice

        faltan = [nombre for nombre in ENCABEZADOS_OBLIGATORIOS if nombre not in posiciones]
        if faltan:
            raise ErrorArchivo(
                'Faltan encabezados obligatorios en la fila 1: ' + ', '.join(faltan)
                + '. Descargue la plantilla para ver el formato.'
            )

        filas = []
        for numero, valores in enumerate(filas_excel, start=2):
            fila = {
                nombre: a_texto(valores[indice]) if indice < len(valores) else ''
                for nombre, indice in posiciones.items()
            }
            for nombre in ENCABEZADOS:  # columnas opcionales que no vinieron
                fila.setdefault(nombre, '')
            if any(fila.values()):
                filas.append((numero, fila))
    finally:
        libro.close()

    if not filas:
        raise ErrorArchivo('El archivo no tiene preguntas: los datos deben empezar en la fila 2.')
    return filas


# --------------------------------------------- 2. Clasificar cada fila

def _leer_puntaje(texto):
    """Puntaje de la celda: vacío = 1.00; acepta coma o punto decimal."""
    if texto == '':
        return PUNTAJE_POR_DEFECTO
    try:
        puntaje = Decimal(texto.replace(',', '.')).quantize(Decimal('0.01'))
    except InvalidOperation:
        raise ValidationError(f'"{texto}" no es un número.')
    if puntaje > PUNTAJE_MAXIMO:
        raise ValidationError(f'no puede ser mayor que {PUNTAJE_MAXIMO}.')
    validar_puntaje(puntaje)  # misma regla del formulario: mayor que cero
    return puntaje


def _revisar_fila(fila, categorias):
    """Aplica a una fila las mismas reglas del formulario de preguntas.

    Devuelve (datos limpios, lista de errores). Cada error empieza con el
    nombre de la columna que falló, para que el usuario sepa qué corregir.
    """
    errores = []
    datos = {}

    def error(columna, excepcion_o_texto):
        mensajes = getattr(excepcion_o_texto, 'messages', [excepcion_o_texto])
        for mensaje in mensajes:
            errores.append(f'{columna}: {mensaje}')

    # categoria: obligatoria. Si no existe se creará al confirmar.
    nombre_categoria = ' '.join(fila['categoria'].split())
    datos['categoria'] = nombre_categoria
    datos['categoria_nueva'] = False
    if not nombre_categoria:
        error('categoria', 'es obligatoria.')
    elif len(nombre_categoria) > 120:
        error('categoria', 'tiene más de 120 caracteres.')
    else:
        existente = categorias.get(nombre_categoria.lower())
        if existente is None:
            datos['categoria_nueva'] = True
        elif not existente.activa:
            error('categoria', f'"{existente.nombre}" está inactiva.')

    # tipo: acepta mayúsculas/minúsculas y espacios ('verdadero falso')
    tipo = '_'.join(fila['tipo'].upper().replace('-', ' ').split())
    datos['tipo'] = tipo
    if tipo not in (MULTIPLE, VERDADERO_FALSO):
        error('tipo', f'"{fila["tipo"]}" no es válido; use MULTIPLE o VERDADERO_FALSO.')
        tipo = None  # sin tipo conocido solo se revisa R05

    # pregunta (enunciado) y puntaje: mismas funciones del formulario
    datos['texto_base'] = fila['texto_base'] or None
    datos['retroalimentacion'] = fila['retroalimentacion'] or None
    try:
        datos['enunciado'] = validar_enunciado(fila['pregunta'])
    except ValidationError as excepcion:
        error('pregunta', excepcion)
    try:
        datos['puntaje'] = _leer_puntaje(fila['puntaje'])
    except ValidationError as excepcion:
        error('puntaje', excepcion)

    # dificultad: opcional; BAJA, MEDIA o ALTA (sin importar mayúsculas)
    dificultad = fila.get('dificultad', '').upper()
    datos['dificultad'] = dificultad
    if dificultad and dificultad not in DIFICULTADES:
        error('dificultad', f'"{fila["dificultad"]}" no es válida; use BAJA, MEDIA o ALTA, o déjela vacía.')

    # respuesta_correcta: una letra A-D cuya opción tenga texto
    respuesta = fila['respuesta_correcta'].upper()
    respuesta_valida = False
    if not respuesta:
        error('respuesta_correcta', 'está vacía; escriba la letra de la opción correcta (R05).')
    elif respuesta not in LETRAS:
        error('respuesta_correcta', f'"{fila["respuesta_correcta"]}" no es válida; use A, B, C o D.')
    elif not fila[COLUMNA_OPCION[respuesta]]:
        error('respuesta_correcta', f'indica la opción {respuesta}, pero esa opción está vacía.')
    else:
        respuesta_valida = True

    # Opciones: R05, R06, cantidad y letras seguidas. Es la misma función
    # que usa el formset del formulario (validaciones.validar_opciones).
    opciones = [
        (letra, fila[COLUMNA_OPCION[letra]], letra == respuesta)
        for letra in LETRAS if fila[COLUMNA_OPCION[letra]]
    ]
    try:
        datos['opciones'], datos['correcta'] = validar_opciones(tipo, opciones)
    except ValidationError as excepcion:
        for mensaje in excepcion.messages:
            if mensaje.startswith('R05') and not respuesta_valida:
                continue  # ya se informó en respuesta_correcta
            columna = 'respuesta_correcta' if mensaje.startswith('R05') else 'opciones'
            error(columna, mensaje)

    return datos, errores


def clasificar_filas(filas):
    """Clasifica cada fila leída del Excel. No guarda nada.

    - ERROR:     falla alguna regla; el mensaje dice qué columna falló.
    - DUPLICADA: su hash se repite con una fila anterior del archivo
                 ("Repetida de la fila N") o ya existe en el banco.
    - VALIDA:    pasa todo; se creará al confirmar.

    Devuelve una lista de diccionarios (uno por fila) que se pueden guardar
    en la sesión porque solo tienen textos y números.
    """
    # Las categorías se leen una vez; la clave en minúsculas permite
    # encontrar 'INGLÉS' aunque en la base esté 'Inglés'.
    categorias = {categoria.nombre.lower(): categoria for categoria in Categoria.objects.all()}
    primera_fila_por_hash = {}
    resultados = []

    for numero, fila in filas:
        datos, errores = _revisar_fila(fila, categorias)
        resultado = {
            'fila': numero,
            'resumen': {
                'categoria': datos['categoria'] or fila['categoria'],
                'categoria_nueva': datos['categoria_nueva'],
                'tipo': fila['tipo'],
                'enunciado': fila['pregunta'],
                'respuesta': fila['respuesta_correcta'],
                'dificultad': fila.get('dificultad', '').upper(),
            },
            'pregunta_id': None,
            'repetida_de': None,
        }

        if errores:
            resultado['resultado'] = ImportacionFila.Resultado.ERROR
            resultado['mensaje'] = ' | '.join(errores)
            resultados.append(resultado)
            continue

        # Mismo hash que el formulario (utils.calcular_hash_pregunta)
        hash_unico = calcular_hash_pregunta(
            datos['tipo'], datos['texto_base'], datos['enunciado'], datos['opciones'])

        if hash_unico in primera_fila_por_hash:
            # Repetida dentro del mismo archivo
            original = primera_fila_por_hash[hash_unico]
            resultado['resultado'] = ImportacionFila.Resultado.DUPLICADA
            resultado['mensaje'] = f'Repetida de la fila {original}.'
            resultado['repetida_de'] = original
        else:
            primera_fila_por_hash[hash_unico] = numero
            existente = Pregunta.objects.filter(hash_unico=hash_unico).only('pk').first()
            if existente:
                # Ya está en el banco: no se crea, pero se puede relacionar
                resultado['resultado'] = ImportacionFila.Resultado.DUPLICADA
                resultado['mensaje'] = f'Ya existe en el banco como pregunta #{existente.pk}.'
                resultado['pregunta_id'] = existente.pk
            else:
                resultado['resultado'] = ImportacionFila.Resultado.VALIDA
                resultado['mensaje'] = (f'Categoría nueva: "{datos["categoria"]}".'
                                        if datos['categoria_nueva'] else None)
                # Contenido que se guardará al confirmar (Decimal -> texto para JSON)
                resultado['datos'] = {
                    'categoria': datos['categoria'],
                    'tipo': datos['tipo'],
                    'texto_base': datos['texto_base'],
                    'enunciado': datos['enunciado'],
                    'retroalimentacion': datos['retroalimentacion'],
                    'puntaje': str(datos['puntaje']),
                    'opciones': datos['opciones'],
                    'correcta': datos['correcta'],
                    'hash_unico': hash_unico,
                    'dificultad': datos['dificultad'],
                }
        resultados.append(resultado)
    return resultados


def contar(resultados):
    """Totales por resultado, para Importacion y la vista previa."""
    totales = {'total': len(resultados), 'VALIDA': 0, 'DUPLICADA': 0, 'ERROR': 0}
    for resultado in resultados:
        totales[resultado['resultado']] += 1
    return totales


# ------------------------------------------------------- 3. Confirmar

def _obtener_categoria(nombre, cache):
    """Busca la categoría sin distinguir mayúsculas; si no existe, la crea."""
    clave = nombre.lower()
    if clave not in cache:
        categoria = Categoria.objects.filter(nombre__iexact=nombre).first()
        cache[clave] = categoria or Categoria.objects.create(nombre=nombre)
    return cache[clave]


def confirmar_importacion(importacion, resultados):
    """Guarda la importación. La vista la llama dentro de transaction.atomic():
    si MariaDB rechaza cualquier INSERT, se deshace todo.

    a) Crea en el banco las preguntas VALIDAS con sus opciones.
    b) Las relaciona con el cuestionario, con orden después del último.
    c) Las DUPLICADAS del banco se relacionan si todavía no están en el
       cuestionario (R07: una pregunta no se repite en un cuestionario).
    d) Pone pregunta_id en cada ImportacionFila y deja la Importacion en
       CONFIRMADA con sus totales.

    Devuelve un resumen con lo que se hizo.
    """
    filas = {fila.fila_excel: fila for fila in importacion.filas.all()}
    pregunta_de_fila = {}  # número de fila -> Pregunta
    categorias = {}
    creadas = 0

    # a) Primero el banco: crear las preguntas válidas
    for resultado in resultados:
        if resultado['resultado'] != ImportacionFila.Resultado.VALIDA:
            continue
        datos = resultado['datos']
        fila = filas[resultado['fila']]

        # Otra persona pudo crear la misma pregunta después de la vista
        # previa: en ese caso se trata como duplicada y no se crea otra vez.
        existente = Pregunta.objects.filter(hash_unico=datos['hash_unico']).first()
        if existente:
            fila.resultado = ImportacionFila.Resultado.DUPLICADA
            fila.mensaje = f'Ya existe en el banco como pregunta #{existente.pk} (creada después de la vista previa).'
            pregunta_de_fila[fila.fila_excel] = existente
            continue

        pregunta = Pregunta.objects.create(
            categoria=_obtener_categoria(datos['categoria'], categorias),
            tipo=datos['tipo'],
            texto_base=datos['texto_base'],
            enunciado=datos['enunciado'],
            retroalimentacion=datos['retroalimentacion'],
            puntaje=Decimal(datos['puntaje']),
            hash_unico=datos['hash_unico'],
        )
        # Pregunta nueva: se puede insertar cada opción ya con su marca,
        # porque solo una es correcta (validar_opciones lo garantizó).
        for letra, texto in zip(LETRAS, datos['opciones']):
            OpcionRespuesta.objects.create(
                pregunta=pregunta, letra=letra, texto=texto, es_correcta=(letra == datos['correcta']))
        if datos.get('dificultad'):
            DetallePregunta.guardar(pregunta, datos['dificultad'])  # tabla propia (detalles_pregunta)
        pregunta_de_fila[fila.fila_excel] = pregunta
        creadas += 1

    # Duplicadas del banco (detectadas en la vista previa)
    for resultado in resultados:
        if resultado['pregunta_id']:
            pregunta_de_fila[resultado['fila']] = Pregunta.objects.get(pk=resultado['pregunta_id'])

    # b) y c) Después la relación con el cuestionario, en el orden del Excel
    cuestionario = importacion.cuestionario
    ultimo_orden = CuestionarioPregunta.objects.filter(
        cuestionario=cuestionario).aggregate(Max('orden'))['orden__max'] or 0
    ya_estan = set(CuestionarioPregunta.objects.filter(
        cuestionario=cuestionario).values_list('pregunta_id', flat=True))
    relacionadas = 0
    for numero in sorted(pregunta_de_fila):
        pregunta = pregunta_de_fila[numero]
        if pregunta.pk in ya_estan:
            continue  # R07: no se repite en el mismo cuestionario
        ultimo_orden += 1
        CuestionarioPregunta.objects.create(cuestionario=cuestionario, pregunta=pregunta, orden=ultimo_orden)
        ya_estan.add(pregunta.pk)
        relacionadas += 1

    # d) Cada fila queda apuntando a su pregunta (las repetidas dentro del
    #    archivo apuntan a la pregunta de la fila original).
    for resultado in resultados:
        fila = filas[resultado['fila']]
        numero = resultado['repetida_de'] or resultado['fila']
        if numero in pregunta_de_fila:
            fila.pregunta = pregunta_de_fila[numero]
        fila.save()

    importacion.filas_validas = sum(1 for f in filas.values() if f.resultado == ImportacionFila.Resultado.VALIDA)
    importacion.filas_duplicadas = sum(1 for f in filas.values() if f.resultado == ImportacionFila.Resultado.DUPLICADA)
    importacion.filas_con_error = sum(1 for f in filas.values() if f.resultado == ImportacionFila.Resultado.ERROR)
    importacion.estado = importacion.Estado.CONFIRMADA
    importacion.save()
    # Verificación: cuántas tiene ahora el cuestionario (leído de la base)
    total = CuestionarioPregunta.objects.filter(cuestionario=cuestionario).count()
    return {'creadas': creadas, 'relacionadas': relacionadas, 'total_cuestionario': total}


# ---------------------------------------------------------- Plantilla

# Hoja "Instrucciones": cada columna, si es obligatoria y sus valores
COLUMNAS_INSTRUCCIONES = [
    ['categoria', 'Eje temático (categoría) de la pregunta. Si no existe, se crea al confirmar; si está '
                  'inactiva, la fila se rechaza.', 'Obligatoria. Texto (máx. 120).'],
    ['tipo', 'Tipo de pregunta.', 'Obligatoria. MULTIPLE o VERDADERO_FALSO.'],
    ['texto_base', 'Texto de lectura o contexto que se muestra antes del enunciado.', 'Opcional.'],
    ['pregunta', 'Enunciado de la pregunta.', 'Obligatoria. No puede quedar vacía.'],
    ['opcion_a ... opcion_d', 'Texto de cada opción. MULTIPLE: de 2 a 4 opciones seguidas desde la A '
                              '(no deje huecos). VERDADERO_FALSO: SOLO A y B; C y D deben quedar vacías.',
     'A y B obligatorias; C y D opcionales.'],
    ['respuesta_correcta', 'Letra de la ÚNICA opción correcta; esa opción debe tener texto. '
                           'En VERDADERO_FALSO solo A o B.', 'Obligatoria. A, B, C o D.'],
    ['retroalimentacion', 'JUSTIFICACIÓN de la respuesta correcta: el estudiante la ve al revisar su intento.',
     'Opcional (recomendada).'],
    ['puntaje', 'Puntos de la pregunta. Acepta coma o punto decimal.', 'Número mayor que 0. Vacío = 1.00.'],
    ['dificultad', 'Nivel de dificultad de la pregunta.', 'Opcional. BAJA, MEDIA o ALTA.'],
]
REGLAS_INSTRUCCIONES = [
    ['Duplicados', 'Una fila igual a otra del mismo archivo (mismo tipo, texto base, enunciado y opciones) se '
                   'marca DUPLICADA ("Repetida de la fila N"). Si ya existe en el banco, no se crea otra vez: '
                   'se vincula la existente al cuestionario, salvo que ya esté en él.'],
    ['Rechazadas', 'Una fila con un dato inválido queda con ERROR y el motivo indica la columna. No se guarda '
                   'nada hasta que usted confirme la vista previa.'],
    ['Confirmar', 'Solo las filas VÁLIDAS (y las duplicadas del banco) se vinculan al cuestionario elegido; '
                  'el mensaje final dice cuántas se vincularon y cuántas tiene ahora.'],
    ['Formato', 'Fila 1 = encabezados (como en la hoja Preguntas); los datos desde la fila 2. Archivo .xlsx '
                'de máximo 2 MB. Las columnas pueden ir en otro orden.'],
]
INSTRUCCIONES = ([['Columna', 'Qué escribir', 'Obligatoria / valores permitidos']] + COLUMNAS_INSTRUCCIONES
                 + [[]] + [['Regla', 'Cómo funciona']] + REGLAS_INSTRUCCIONES)


def crear_plantilla():
    """Libro de Excel con los encabezados y una fila de ejemplo. Lo usan el
    botón "Descargar plantilla" y excel/plantilla_preguntas.xlsx."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Preguntas'
    hoja.append(ENCABEZADOS)
    hoja.append(FILA_EJEMPLO)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='0D6EFD')
    anchos = [26, 18, 30, 45, 20, 20, 20, 20, 20, 40, 10, 12]
    for columna, ancho in zip('ABCDEFGHIJKL', anchos):
        hoja.column_dimensions[columna].width = ancho
    hoja.freeze_panes = 'A2'

    ayuda = libro.create_sheet('Instrucciones')
    for linea in INSTRUCCIONES:
        ayuda.append(linea)
    ayuda['A1'].font = ayuda['B1'].font = ayuda['C1'].font = Font(bold=True)
    for fila in ayuda.iter_rows(min_row=len(COLUMNAS_INSTRUCCIONES) + 3, max_col=1):
        fila[0].font = Font(bold=True)
    ayuda.column_dimensions['A'].width = 24
    ayuda.column_dimensions['B'].width = 70
    ayuda.column_dimensions['C'].width = 34
    return libro
