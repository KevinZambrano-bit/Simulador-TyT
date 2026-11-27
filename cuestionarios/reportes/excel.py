"""
Exportación a Excel (.xlsx con openpyxl) de los reportes A, B y C.

Usa EXACTAMENTE los mismos filtros (filtros.leer_filtros) y las mismas
consultas (consultas.py) que la pantalla, y exporta TODOS los registros, no
solo la página visible.

Cada hoja lleva: nombre del reporte, fecha y hora de generación (hora de
Colombia), filtros aplicados, encabezados en negrita, números con dos
decimales y columnas de ancho legible. Sin registros: encabezados y una fila
"Sin resultados" (nunca un error).

    exportar('A', filtros) -> (bytes del .xlsx, nombre de archivo)
"""
import re
import unicodedata
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from cuestionarios.gestion_cuestionarios import ahora_colombia

from . import consultas

COLOR_ENCABEZADO = '1F4E6B'  # azul petróleo del diseño
FILA_ENCABEZADOS = 5
FORMATO_NOTA = '0.00'
FORMATO_PORCENTAJE = '0.0'
FORMATO_FECHA = 'dd/mm/yyyy hh:mm'
SIN_RESULTADOS = 'Sin resultados'

# columna: (título, formato o None)
NOTA, PORC, FECHA, TEXTO, ENTERO = FORMATO_NOTA, FORMATO_PORCENTAJE, FORMATO_FECHA, None, '0'


def _escribir_hoja(hoja, titulo, filtros, generado, columnas, filas):
    """Encabezado del reporte (filas 1-3), encabezados de columna (fila 5) y datos."""
    hoja['A1'] = titulo
    hoja['A1'].font = Font(bold=True, size=14, color=COLOR_ENCABEZADO)
    hoja['A2'] = f'Generado: {generado:%d/%m/%Y %H:%M} (hora de Colombia, America/Bogota)'
    hoja['A3'] = f'Filtros aplicados: {filtros.descripcion()}'
    for celda in ('A2', 'A3'):
        hoja[celda].font = Font(italic=True, color='475569')

    for numero, (nombre, _) in enumerate(columnas, start=1):
        celda = hoja.cell(row=FILA_ENCABEZADOS, column=numero, value=nombre)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor=COLOR_ENCABEZADO)
        celda.alignment = Alignment(vertical='center', wrap_text=True)

    fila_excel = FILA_ENCABEZADOS
    for fila in filas:
        fila_excel += 1
        for numero, ((_, formato), valor) in enumerate(zip(columnas, fila), start=1):
            celda = hoja.cell(row=fila_excel, column=numero, value=valor)
            if formato and valor is not None:
                celda.number_format = formato
    if fila_excel == FILA_ENCABEZADOS:
        hoja.cell(row=FILA_ENCABEZADOS + 1, column=1, value=SIN_RESULTADOS).font = Font(italic=True)

    # Ancho legible: según el texto más largo de cada columna (entre 10 y 60)
    for numero, (nombre, formato) in enumerate(columnas, start=1):
        largos = [len(nombre)]
        for (valor,) in hoja.iter_rows(min_row=FILA_ENCABEZADOS + 1, min_col=numero, max_col=numero, values_only=True):
            if valor is not None:
                largos.append(16 if formato == FORMATO_FECHA else len(str(valor)))
        hoja.column_dimensions[get_column_letter(numero)].width = min(max(max(largos) + 2, 10), 60)
    hoja.freeze_panes = hoja.cell(row=FILA_ENCABEZADOS + 1, column=1)


def _texto(valor, vacio='—'):
    return valor if valor not in (None, '') else vacio


# ------------------------------------------------------------- Reporte A

COLUMNAS_A = [('Año', ENTERO), ('Período', TEXTO), ('Curso', TEXTO), ('Estudiante', TEXTO), ('Código', TEXTO),
              ('Simulacro', TEXTO), ('Fecha', FECHA), ('Calificación (0 a 5)', NOTA), ('Estado', TEXTO)]
COLUMNAS_A2 = [('Código', TEXTO), ('Estudiante', TEXTO), ('Intentos terminados', ENTERO),
               ('Promedio (0 a 5)', NOTA), ('Nota mínima', NOTA), ('Nota máxima', NOTA), ('Aprobados', ENTERO),
               ('% de aprobación', PORC)]


def filas_consolidado(filtros):
    """Las filas del Reporte A: las mismas de la consulta 1 de la pantalla, todas."""
    for intento in consultas.consolidado(filtros.intentos(), filtros.orden):
        yield [intento.anio, _texto(intento.periodo_nombre), _texto(intento.curso_nombre),
               intento.nombre_participante, intento.codigo_participante, intento.cuestionario.nombre,
               intento.fecha_inicio, intento.nota_5, intento.get_estado_display()]


def filas_promedio_estudiante(filtros):
    for fila in consultas.por_estudiante(filtros.intentos(), filtros.orden):
        yield [fila['codigo_participante'], fila['nombre'], fila['intentos'], consultas.redondear(fila['promedio']),
               fila['minimo'],
               fila['maximo'], fila['aprobados'], consultas.porcentaje(fila['aprobados'], fila['intentos'])]


def libro_consolidado(filtros, generado):
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Consolidado'
    _escribir_hoja(hoja, 'Reporte A · Consolidado general', filtros, generado, COLUMNAS_A,
                   filas_consolidado(filtros))
    hoja = libro.create_sheet('Promedio por estudiante')
    _escribir_hoja(hoja, 'Reporte A · Promedio por estudiante (intentos terminados)', filtros, generado,
                   COLUMNAS_A2, filas_promedio_estudiante(filtros))
    return libro


# ------------------------------------------------------------- Reporte B

COLUMNAS_B = [('Año', ENTERO), ('Período', TEXTO), ('Curso', TEXTO), ('Eje temático', TEXTO),
              ('Respuestas registradas', ENTERO), ('Aciertos', ENTERO), ('Errores', ENTERO),
              ('Sin responder', ENTERO), ('% de aciertos', PORC)]


def filas_ejes(filtros):
    for fila in consultas.aciertos_por_eje_detalle(filtros.respuestas()):
        yield [fila['anio'], _texto(fila['periodo_nombre']), _texto(fila['curso_nombre']), fila['eje_nombre'],
               fila['registradas'], fila['aciertos'], fila['errores'], fila['sin_responder'], fila['porcentaje']]


def libro_ejes(filtros, generado):
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Desempeño por eje'
    _escribir_hoja(hoja, 'Reporte B · Desempeño por eje temático (intentos terminados)', filtros, generado,
                   COLUMNAS_B, filas_ejes(filtros))
    return libro


# ------------------------------------------------------------- Reporte C

COLUMNAS_C = [('Estudiante', TEXTO), ('Código', TEXTO), ('Curso', TEXTO), ('Período', TEXTO),
              ('Simulacro', TEXTO), ('Fecha', FECHA), ('Preguntas respondidas', ENTERO), ('Aciertos', ENTERO),
              ('Errores', ENTERO), ('Nota final (0 a 5)', NOTA), ('Estado', TEXTO)]


def filas_historial(filtros):
    """Un intento por fila, en orden cronológico (por estudiante si no se eligió uno)."""
    for intento in consultas.historial(filtros.intentos()):
        yield [intento.nombre_participante, intento.codigo_participante, _texto(intento.curso_nombre),
               _texto(intento.periodo_nombre), intento.cuestionario.nombre, intento.fecha_inicio,
               intento.respondidas, intento.aciertos, intento.errores, intento.nota_5, intento.get_estado_display()]


def libro_historial(filtros, generado):
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Historial'
    titulo = 'Reporte C · Historial individual' + ('' if filtros.estudiante else ' (todos los estudiantes del filtro)')
    _escribir_hoja(hoja, titulo, filtros, generado, COLUMNAS_C, filas_historial(filtros))
    return libro


# -------------------------------------------------------------- entrada

REPORTES = {
    'A': ('Consolidado', libro_consolidado),
    'B': ('DesempenoEje', libro_ejes),
    'C': ('Historial', libro_historial),
}


def _parte(texto):
    """'Sexto A' -> 'SextoA'; 'Inglés' -> 'Ingles' (seguro para un nombre de archivo)."""
    sin_tildes = unicodedata.normalize('NFKD', str(texto)).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Za-z0-9-]', '', sin_tildes)


def nombre_archivo(tipo, filtros, generado):
    """Reporte_Consolidado_2026-2_SextoA_20261106.xlsx"""
    partes = [f'Reporte_{REPORTES[tipo][0]}']
    if filtros.periodo:
        partes.append(_parte(filtros.periodo.nombre))
    elif filtros.anio:
        partes.append(str(filtros.anio))
    for valor in (filtros.curso and filtros.curso.nombre, filtros.eje and filtros.eje.nombre, filtros.estudiante):
        if valor:
            partes.append(_parte(valor))
    partes.append(f'{generado:%Y%m%d}')
    return '_'.join(p for p in partes if p) + '.xlsx'


# ------------------------------------------------------------- Reporte D

class _SoloCuestionario:
    """Lo que _escribir_hoja necesita de los filtros: la descripción."""
    def __init__(self, cuestionario):
        self.cuestionario = cuestionario

    def descripcion(self):
        return f'Cuestionario: {self.cuestionario.nombre}'


COLUMNAS_D_ESTUDIANTES = [('Estudiante', TEXTO), ('Código', TEXTO), ('Estado', TEXTO), ('Intentos', ENTERO),
                          ('Fecha (mejor intento)', FECHA), ('Nota 0 a 5 (mejor intento)', NOTA),
                          ('Resultado', TEXTO)]
COLUMNAS_D_RESUMEN = [('Indicador', TEXTO), ('Por estudiante: mejor intento', TEXTO), ('Por intento', TEXTO)]
COLUMNAS_D_DISTRIBUCION = [('Rango de nota', TEXTO), ('Estudiantes', ENTERO)]
COLUMNAS_D_PREGUNTAS = [('Pregunta', TEXTO), ('Eje temático', TEXTO), ('Registradas', ENTERO), ('Aciertos', ENTERO),
                        ('Errores', ENTERO), ('Sin responder', ENTERO), ('% aciertos', PORC),
                        ('% incorrectas', PORC)]
COLUMNAS_D_EJES = [('Eje temático', TEXTO), ('Registradas', ENTERO), ('Aciertos', ENTERO), ('Errores', ENTERO),
                   ('Sin responder', ENTERO), ('% aciertos', PORC), ('Marca', TEXTO)]


def _resultado(fila):
    if fila['aprobado'] is None:
        return '—'
    return 'Aprobado' if fila['aprobado'] else 'Reprobado'


def libro_resultados(cuestionario, datos, generado):
    alcance = _SoloCuestionario(cuestionario)
    titulo = f'Reporte D · Resultados de la evaluación · {cuestionario.nombre}'
    libro = Workbook()

    hoja = libro.active
    hoja.title = 'Estudiantes'
    _escribir_hoja(hoja, titulo, alcance, generado, COLUMNAS_D_ESTUDIANTES, [
        (f['nombre'], f['codigo'], f['estado'], f['intentos'], f['fecha'], f['nota_5'], _resultado(f))
        for f in datos['estudiantes']])

    e, i = datos['por_estudiante'], datos['por_intento']
    hoja = libro.create_sheet('Resumen')
    _escribir_hoja(hoja, titulo + ' · Resumen', alcance, generado, COLUMNAS_D_RESUMEN, [
        ('Participantes / intentos terminados', e['participantes'], i['terminados']),
        ('Aprobados', e['aprobados'], i['aprobados']),
        ('Reprobados', e['reprobados'], i['terminados'] - i['aprobados']),
        ('% de aprobación', _texto(e['porcentaje_aprobados']), _texto(i['porcentaje_aprobados'])),
        ('Promedio (0 a 5)', _texto(e['promedio']), _texto(i['promedio_nota_5'])),
        ('Nota mínima', _texto(e['minima']), _texto(i['minimo_nota_5'])),
        ('Nota máxima', _texto(e['maxima']), _texto(i['maximo_nota_5'])),
        ('Intentos en curso', '—', i['en_curso']),
    ])

    hoja = libro.create_sheet('Distribución')
    _escribir_hoja(hoja, titulo + ' · Distribución de notas (mejor intento)', alcance, generado,
                   COLUMNAS_D_DISTRIBUCION, [(b['etiqueta'], b['cantidad']) for b in datos['distribucion']['barras']])

    hoja = libro.create_sheet('Preguntas')
    _escribir_hoja(hoja, titulo + ' · Aciertos por pregunta', alcance, generado, COLUMNAS_D_PREGUNTAS, [
        (f['pregunta__enunciado'], f['eje_nombre'], f['registradas'], f['aciertos'], f['errores'],
         f['sin_responder'], f['porcentaje'], f['porcentaje_incorrectas']) for f in datos['preguntas']])

    hoja = libro.create_sheet('Ejes')
    _escribir_hoja(hoja, titulo + ' · Desempeño por eje', alcance, generado, COLUMNAS_D_EJES, [
        (f['eje_nombre'], f['registradas'], f['aciertos'], f['errores'], f['sin_responder'], f['porcentaje'],
         'Mejor desempeño' if f.get('es_mejor') else 'Más difícil' if f.get('es_dificil') else '')
        for f in datos['ejes']])
    return libro


def exportar_resultados(cuestionario, datos, generado=None):
    """(contenido .xlsx, nombre) de la pantalla Resultados de la evaluación."""
    generado = generado or ahora_colombia()
    contenido = BytesIO()
    libro_resultados(cuestionario, datos, generado).save(contenido)
    return contenido.getvalue(), f'Reporte_Resultados_{_parte(cuestionario.nombre)}_{generado:%Y%m%d}.xlsx'


def exportar(tipo, filtros, generado=None):
    """(contenido .xlsx, nombre de archivo). tipo: 'A', 'B' o 'C'."""
    generado = generado or ahora_colombia()
    libro = REPORTES[tipo][1](filtros, generado)
    contenido = BytesIO()
    libro.save(contenido)
    return contenido.getvalue(), nombre_archivo(tipo, filtros, generado)
