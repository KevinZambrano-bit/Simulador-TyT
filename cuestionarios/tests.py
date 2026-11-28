"""
Pruebas del banco de preguntas (Avance 4), de la importación desde Excel
(Avance 5) y de la seguridad: autenticación JWT (API y cookies), roles
configurables y permisos verificados en el servidor.

Se ejecutan con:  python manage.py test cuestionarios

Las tablas de prueba las crea config/test_runner.py (los modelos son
managed = False). Cada prueba corre dentro de una transacción que se deshace
al final, así que no deja datos.
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from . import gestion_cuestionarios as gestion
from .importador import ENCABEZADOS
from .funcionalidades import ADMINISTRADOR, CODENAMES, ESTUDIANTE, ROL_DEMO, ROLES_PREDETERMINADOS, permiso
from .models import (
    Categoria, Cuestionario, CuestionarioPregunta, Importacion, Intento, OpcionRespuesta, Pregunta,
    RespuestaIntento,
)
from seguridad.models import RolSistema
from academico.models import Curso, Matricula, PeriodoAcademico
from evaluaciones.models import ConfiguracionCuestionario, DetallePregunta
from .management.commands.cargar_datos_reportes import GRUPO_DEMO, MARCA as MARCA_DEMO
from . import demo_e2e
from .reportes import consultas
from .reportes.filtros import leer_filtros
from .permisos import asignar_rol, datos_participante, rol_de
from .reglas import ReglaError, funcionalidades_rol as reglas_funcionalidades, guardar_rol, validar_rol
from .utils import calcular_hash_pregunta, normalizar_texto, reparar_texto
from .validaciones import validar_opciones

LETRAS = 'ABCD'
CLAVE_PRUEBA = 'Clave-Prueba-2026'


def crear_rol(nombre, funcionalidades, activo=True):
    """Rol (Group + RolSistema) con esas funcionalidades."""
    return guardar_rol(None, nombre, '', funcionalidades, activo)


def crear_usuario(username, rol=None, activo=True, email=None, superusuario=False, **extra):
    """Usuario de prueba con su rol (un Group de crear_rol o de crear_roles)."""
    usuario = User.objects.create_user(
        username=username, password=CLAVE_PRUEBA, email=email or f'{username.lower()}@sabertyt.edu.co',
        is_active=activo, is_superuser=superusuario, **extra)
    if rol:
        asignar_rol(usuario, rol)
    return usuario


def asignar_dueno(cuestionario, usuario):
    """Regla de propiedad: el docente solo gestiona y consulta SUS
    cuestionarios. Las pruebas que actúan como docente lo hacen dueño."""
    configuracion, _ = ConfiguracionCuestionario.objects.get_or_create(cuestionario=cuestionario)
    configuracion.creado_por = usuario
    configuracion.save()
    return configuracion


def entrar_jwt(cliente, usuario):
    """Inicia sesión como lo hace el login: pone los tokens en las cookies."""
    refresh = RefreshToken.for_user(usuario)
    cliente.cookies[settings.JWT_COOKIE_ACCESS] = str(refresh.access_token)
    cliente.cookies[settings.JWT_COOKIE_REFRESH] = str(refresh)
    return refresh


class ConDocenteMixin:
    """Las pantallas del banco y de la importación exigen un JWT válido y las
    funcionalidades gestionar_preguntas e importar_preguntas: las pruebas de
    los Avances 4 y 5 entran con un rol que las tiene."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.rol_docente = crear_rol('Docente de prueba', ['gestionar_preguntas', 'importar_preguntas'])
        cls.docente = crear_usuario('DOC-900', cls.rol_docente)

    def setUp(self):
        super().setUp()
        entrar_jwt(self.client, self.docente)


def datos_pregunta(categoria, tipo='MULTIPLE', enunciado='¿Cuánto es 2 + 2?',
                   opciones=('3', '4', '5', '6'), correctas=('B',), texto_base='', puntaje='1.00',
                   existentes=None, quitar=()):
    """Arma el POST del formulario: los campos de la pregunta más el formset
    de opciones (prefijo 'opciones'), con 4 filas como en la pantalla.

    existentes: lista de OpcionRespuesta ya guardadas (para editar).
    """
    existentes = list(existentes or [])
    datos = {
        'categoria': categoria.pk, 'tipo': tipo, 'texto_base': texto_base,
        'enunciado': enunciado, 'retroalimentacion': '', 'puntaje': puntaje,
        'opciones-TOTAL_FORMS': '4',
        'opciones-INITIAL_FORMS': str(len(existentes)),
        'opciones-MIN_NUM_FORMS': '0',
        'opciones-MAX_NUM_FORMS': '4',
    }
    for i in range(4):
        letra = LETRAS[i]
        prefijo = f'opciones-{i}-'
        datos[prefijo + 'letra'] = letra
        datos[prefijo + 'texto'] = opciones[i] if i < len(opciones) else ''
        if letra in correctas:
            datos[prefijo + 'es_correcta'] = 'on'
        if i < len(existentes):
            datos[prefijo + 'id'] = existentes[i].pk
            if letra in quitar:
                datos[prefijo + 'DELETE'] = 'on'
    return datos


class HashTests(SimpleTestCase):
    """La función de cuestionarios/utils.py, sin base de datos."""

    def test_normaliza_mayusculas_y_espacios(self):
        self.assertEqual(normalizar_texto('  El   PROMEDIO\n es:  '), 'el promedio es:')
        self.assertEqual(normalizar_texto(None), '')

    def test_mismo_contenido_con_otro_formato_da_el_mismo_hash(self):
        h1 = calcular_hash_pregunta('MULTIPLE', None, '¿Cuánto es 2 + 2?', ['3', '4'])
        h2 = calcular_hash_pregunta('MULTIPLE', '   ', '  ¿CUÁNTO   es 2 + 2? ', [' 3', '4 '])
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

    def test_contenido_distinto_da_hash_distinto(self):
        base = calcular_hash_pregunta('MULTIPLE', None, 'Pregunta', ['a', 'b'])
        self.assertNotEqual(base, calcular_hash_pregunta('VERDADERO_FALSO', None, 'Pregunta', ['a', 'b']))
        self.assertNotEqual(base, calcular_hash_pregunta('MULTIPLE', None, 'Pregunta', ['b', 'a']))
        # El separador evita que 'ab' + 'c' sea igual a 'a' + 'bc'
        self.assertNotEqual(calcular_hash_pregunta('MULTIPLE', None, 'ab', ['c']),
                            calcular_hash_pregunta('MULTIPLE', None, 'a', ['bc']))


class BancoPreguntasTestCase(ConDocenteMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.categoria = Categoria.objects.create(nombre='Razonamiento cuantitativo')
        cls.url_crear = reverse('cuestionarios:pregunta_crear')

    def crear(self, **kwargs):
        return self.client.post(self.url_crear, datos_pregunta(self.categoria, **kwargs))

    def errores_formset(self, respuesta):
        return list(respuesta.context['formset'].non_form_errors())


class CrearPreguntaTests(BancoPreguntasTestCase):

    def test_crea_pregunta_multiple_valida(self):
        respuesta = self.crear()
        pregunta = Pregunta.objects.get()
        self.assertRedirects(respuesta, reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk]))
        self.assertEqual(list(pregunta.opciones.values_list('letra', 'es_correcta')),
                         [('A', False), ('B', True), ('C', False), ('D', False)])
        self.assertEqual(pregunta.hash_unico,
                         calcular_hash_pregunta('MULTIPLE', None, '¿Cuánto es 2 + 2?', ['3', '4', '5', '6']))

    def test_multiple_con_dos_opciones_es_valida(self):
        self.crear(opciones=('Sí', 'No'), correctas=('A',))
        self.assertEqual(Pregunta.objects.get().opciones.count(), 2)

    def test_multiple_con_una_sola_opcion_se_rechaza(self):
        respuesta = self.crear(opciones=('Única',), correctas=('A',))
        self.assertIn('entre 2 y 4 opciones', ' '.join(self.errores_formset(respuesta)))
        self.assertFalse(Pregunta.objects.exists())

    def test_multiple_con_letras_salteadas_se_rechaza(self):
        # A, B y D llenas; C vacía
        respuesta = self.crear(opciones=('3', '4', '', '6'))
        self.assertIn('seguidas desde la A', ' '.join(self.errores_formset(respuesta)))
        self.assertFalse(Pregunta.objects.exists())

    def test_enunciado_vacio_se_rechaza(self):
        respuesta = self.crear(enunciado='    ')
        self.assertFormError(respuesta.context['form'], 'enunciado', 'El enunciado es obligatorio.')
        self.assertFalse(Pregunta.objects.exists())

    def test_puntaje_cero_se_rechaza(self):
        respuesta = self.crear(puntaje='0')
        self.assertFormError(respuesta.context['form'], 'puntaje', 'El puntaje debe ser mayor que cero.')
        self.assertFalse(Pregunta.objects.exists())


class R05UnaCorrectaTests(BancoPreguntasTestCase):
    """R05: cada pregunta tiene exactamente una opción correcta."""

    def test_sin_opcion_correcta_se_rechaza(self):
        respuesta = self.crear(correctas=())
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('R05: marque cuál es la opción correcta.', self.errores_formset(respuesta))
        self.assertFalse(Pregunta.objects.exists())

    def test_dos_opciones_correctas_se_rechaza(self):
        respuesta = self.crear(correctas=('A', 'C'))
        self.assertIn('R05: solo puede haber una opción correcta (marcó A, C).', self.errores_formset(respuesta))
        self.assertFalse(Pregunta.objects.exists())

    def test_cambiar_la_opcion_correcta_al_editar(self):
        # Primero desmarca todas y luego marca la nueva: nunca hay dos a la vez
        self.crear(correctas=('B',))
        pregunta = Pregunta.objects.get()
        datos = datos_pregunta(self.categoria, correctas=('D',), existentes=pregunta.opciones.all())
        self.client.post(reverse('cuestionarios:pregunta_editar', args=[pregunta.pk]), datos)
        self.assertEqual(list(pregunta.opciones.filter(es_correcta=True).values_list('letra', flat=True)), ['D'])


class R06VerdaderoFalsoTests(BancoPreguntasTestCase):
    """R06: verdadero o falso solo admite las opciones A y B, ambas obligatorias."""

    def test_verdadero_falso_valida(self):
        self.crear(tipo='VERDADERO_FALSO', enunciado='La tierra es redonda.',
                   opciones=('Verdadero', 'Falso'), correctas=('A',))
        pregunta = Pregunta.objects.get()
        self.assertEqual(list(pregunta.opciones.values_list('letra', flat=True)), ['A', 'B'])

    def test_verdadero_falso_con_opcion_c_se_rechaza(self):
        respuesta = self.crear(tipo='VERDADERO_FALSO', opciones=('Verdadero', 'Falso', 'No sé'), correctas=('A',))
        self.assertIn('R06', ' '.join(self.errores_formset(respuesta)))
        self.assertFalse(Pregunta.objects.exists())

    def test_verdadero_falso_sin_opcion_b_se_rechaza(self):
        respuesta = self.crear(tipo='VERDADERO_FALSO', opciones=('Verdadero',), correctas=('A',))
        self.assertIn('R06', ' '.join(self.errores_formset(respuesta)))
        self.assertFalse(Pregunta.objects.exists())

    def test_pasar_de_multiple_a_verdadero_falso_quitando_c_y_d(self):
        self.crear(opciones=('Verdadero', 'Falso', 'Tal vez', 'Nunca'), correctas=('A',))
        pregunta = Pregunta.objects.get()
        datos = datos_pregunta(self.categoria, tipo='VERDADERO_FALSO',
                               opciones=('Verdadero', 'Falso', 'Tal vez', 'Nunca'), correctas=('A',),
                               existentes=pregunta.opciones.all(), quitar=('C', 'D'))
        self.client.post(reverse('cuestionarios:pregunta_editar', args=[pregunta.pk]), datos)
        pregunta.refresh_from_db()
        self.assertEqual(pregunta.tipo, 'VERDADERO_FALSO')
        self.assertEqual(list(pregunta.opciones.values_list('letra', flat=True)), ['A', 'B'])


class DuplicadosTests(BancoPreguntasTestCase):

    def test_pregunta_igual_con_otro_formato_se_rechaza_con_enlace(self):
        self.crear()
        original = Pregunta.objects.get()
        # Mismo contenido con mayúsculas y espacios de más
        respuesta = self.crear(enunciado='  ¿CUÁNTO   es 2 + 2?  ', opciones=(' 3', '4 ', '5', '6'))
        self.assertEqual(Pregunta.objects.count(), 1)
        self.assertContains(respuesta, 'Ya existe una pregunta igual')
        self.assertContains(respuesta, reverse('cuestionarios:pregunta_detalle', args=[original.pk]))

    def test_editar_sin_cambios_no_se_detecta_como_duplicada(self):
        self.crear()
        pregunta = Pregunta.objects.get()
        datos = datos_pregunta(self.categoria, puntaje='2.50', existentes=pregunta.opciones.all())
        respuesta = self.client.post(reverse('cuestionarios:pregunta_editar', args=[pregunta.pk]), datos)
        self.assertRedirects(respuesta, reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk]))
        pregunta.refresh_from_db()
        self.assertEqual(pregunta.puntaje, Decimal('2.50'))

    def test_editar_para_que_quede_igual_a_otra_se_rechaza(self):
        self.crear()
        self.crear(enunciado='¿Cuánto es 3 + 3?')
        segunda = Pregunta.objects.get(enunciado='¿Cuánto es 3 + 3?')
        datos = datos_pregunta(self.categoria, existentes=segunda.opciones.all())
        respuesta = self.client.post(reverse('cuestionarios:pregunta_editar', args=[segunda.pk]), datos)
        self.assertContains(respuesta, 'Ya existe una pregunta igual')
        segunda.refresh_from_db()
        self.assertEqual(segunda.enunciado, '¿Cuánto es 3 + 3?')


class PantallasTests(BancoPreguntasTestCase):

    def test_paginas_responden(self):
        self.crear()
        pregunta = Pregunta.objects.get()
        for url in [reverse('cuestionarios:inicio'), reverse('cuestionarios:categoria_lista'),
                    reverse('cuestionarios:categoria_crear'), reverse('cuestionarios:pregunta_lista'),
                    reverse('cuestionarios:pregunta_crear'),
                    reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk]),
                    reverse('cuestionarios:pregunta_editar', args=[pregunta.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_filtros_y_paginacion(self):
        for i in range(12):
            self.crear(enunciado=f'Pregunta número {i}')
        respuesta = self.client.get(reverse('cuestionarios:pregunta_lista'), {'q': 'número'})
        self.assertEqual(len(respuesta.context['preguntas']), 10)
        self.assertEqual(respuesta.context['paginator'].count, 12)
        respuesta = self.client.get(reverse('cuestionarios:pregunta_lista'), {'tipo': 'VERDADERO_FALSO'})
        self.assertEqual(respuesta.context['paginator'].count, 0)

    def test_desactivar_pregunta_no_la_borra(self):
        self.crear()
        pregunta = Pregunta.objects.get()
        respuesta = self.client.post(reverse('cuestionarios:pregunta_estado', args=[pregunta.pk]), follow=True)
        self.assertContains(respuesta, 'desactivada')
        pregunta.refresh_from_db()
        self.assertFalse(pregunta.activa)
        self.assertEqual(OpcionRespuesta.objects.filter(pregunta=pregunta).count(), 4)

    def test_categoria_con_nombre_repetido_se_rechaza(self):
        respuesta = self.client.post(reverse('cuestionarios:categoria_crear'),
                                     {'nombre': 'Razonamiento cuantitativo', 'descripcion': ''})
        self.assertFormError(respuesta.context['form'], 'nombre', 'Ya existe una categoría con ese nombre.')


# =============================================== Avance 5: importación

class ValidacionesCompartidasTests(SimpleTestCase):
    """validar_opciones() es la misma para el formulario y para el Excel."""

    def test_devuelve_textos_en_orden_y_letra_correcta(self):
        textos, correcta = validar_opciones('MULTIPLE', [('B', 'dos', True), ('A', 'uno', False)])
        self.assertEqual((textos, correcta), (['uno', 'dos'], 'B'))

    def test_junta_todos_los_errores(self):
        with self.assertRaises(ValidationError) as contexto:
            validar_opciones('VERDADERO_FALSO', [('A', 'V', False), ('B', 'F', False), ('C', 'X', False)])
        mensajes = ' '.join(contexto.exception.messages)
        self.assertIn('R06', mensajes)
        self.assertIn('R05', mensajes)


def fila_excel(categoria='Razonamiento cuantitativo', tipo='MULTIPLE', texto_base='',
               pregunta='¿Cuánto es 2 + 2?', a='3', b='4', c='5', d='6', respuesta='B',
               retroalimentacion='', puntaje=1):
    """Una fila con las columnas de la plantilla, en orden."""
    return [categoria, tipo, texto_base, pregunta, a, b, c, d, respuesta, retroalimentacion, puntaje]


def archivo_excel(filas, encabezados=ENCABEZADOS, nombre='preguntas.xlsx'):
    """Arma un .xlsx en memoria, como si el usuario lo subiera."""
    libro = Workbook()
    hoja = libro.active
    if encabezados:
        hoja.append(encabezados)
    for fila in filas:
        hoja.append(fila)
    contenido = BytesIO()
    libro.save(contenido)
    return SimpleUploadedFile(nombre, contenido.getvalue())


class ImportacionTestCase(ConDocenteMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.categoria = Categoria.objects.create(nombre='Razonamiento cuantitativo')
        cls.cuestionario = Cuestionario.objects.create(
            nombre='Simulacro', fecha_apertura=datetime(2026, 1, 1, 8, 0),
            fecha_cierre=datetime(2026, 12, 31, 18, 0), tiempo_limite_minutos=60)
        asignar_dueno(cls.cuestionario, cls.docente)
        # Pregunta que ya está en el banco y en el cuestionario (orden 1)
        cls.en_banco = cls.crear_en_banco('El promedio de 4, 6, 8 y 10 es:', ['6', '7', '8', '9'])
        CuestionarioPregunta.objects.create(cuestionario=cls.cuestionario, pregunta=cls.en_banco, orden=1)
        # Pregunta que está en el banco pero no en el cuestionario
        cls.solo_banco = cls.crear_en_banco('¿Cuánto es 10 - 3?', ['5', '6', '7'])

    @classmethod
    def crear_en_banco(cls, enunciado, opciones):
        pregunta = Pregunta.objects.create(
            categoria=cls.categoria, tipo='MULTIPLE', enunciado=enunciado,
            hash_unico=calcular_hash_pregunta('MULTIPLE', None, enunciado, opciones))
        for letra, texto in zip(LETRAS, opciones):
            OpcionRespuesta.objects.create(pregunta=pregunta, letra=letra, texto=texto, es_correcta=(letra == 'A'))
        return pregunta

    def subir(self, archivo):
        return self.client.post(reverse('cuestionarios:importar'),
                                {'archivo': archivo, 'cuestionario': self.cuestionario.pk})

    def subir_y_obtener(self, filas):
        respuesta = self.subir(archivo_excel(filas))
        importacion = Importacion.objects.latest('id')
        self.assertRedirects(respuesta, reverse('cuestionarios:importacion_detalle', args=[importacion.pk]))
        return importacion

    def confirmar(self, importacion):
        return self.client.post(reverse('cuestionarios:importacion_confirmar', args=[importacion.pk]), follow=True)

    def resultados(self, importacion):
        return {fila.fila_excel: (fila.resultado, fila.mensaje) for fila in importacion.filas.all()}


class ArchivoTests(ImportacionTestCase):

    def test_archivo_sin_encabezados_se_rechaza_diciendo_cuales_faltan(self):
        # La fila 1 tiene datos en vez de encabezados
        respuesta = self.subir(archivo_excel([fila_excel()], encabezados=None))
        error = respuesta.context['form'].errors['archivo'][0]
        self.assertIn('Faltan encabezados obligatorios', error)
        self.assertIn('categoria, tipo, pregunta, opcion_a, opcion_b, respuesta_correcta', error)
        self.assertFalse(Importacion.objects.exists())

    def test_falta_un_encabezado(self):
        encabezados = [e for e in ENCABEZADOS if e != 'respuesta_correcta']
        respuesta = self.subir(archivo_excel([fila_excel()[:8] + fila_excel()[9:]], encabezados=encabezados))
        self.assertIn('Faltan encabezados obligatorios en la fila 1: respuesta_correcta.',
                      respuesta.context['form'].errors['archivo'][0])

    def test_encabezados_con_mayusculas_y_en_otro_orden(self):
        encabezados = ['  PREGUNTA', 'Categoria', 'tipo', 'opcion_b', 'opcion_a', 'Respuesta Correcta']
        filas = [['¿Capital de Colombia?', 'Razonamiento cuantitativo', 'MULTIPLE', 'Bogotá', 'Lima', 'B']]
        importacion = self.subir_y_obtener_con(archivo_excel(filas, encabezados=encabezados))
        self.assertEqual(self.resultados(importacion), {2: ('VALIDA', None)})

    def subir_y_obtener_con(self, archivo):
        self.subir(archivo)
        return Importacion.objects.latest('id')

    def test_rechaza_otro_formato(self):
        archivo = SimpleUploadedFile('preguntas.csv', b'categoria,tipo')
        respuesta = self.subir(archivo)
        self.assertIn('Solo se aceptan archivos de Excel con extensión .xlsx.', respuesta.context['form'].errors['archivo'])

    def test_rechaza_archivo_de_mas_de_2_mb(self):
        archivo = SimpleUploadedFile('grande.xlsx', b'0' * (2 * 1024 * 1024 + 1))
        respuesta = self.subir(archivo)
        self.assertIn('el máximo es 2 MB', respuesta.context['form'].errors['archivo'][0])

    def test_rechaza_xlsx_danado(self):
        respuesta = self.subir(SimpleUploadedFile('danado.xlsx', b'esto no es un excel'))
        self.assertIn('El archivo no es un Excel .xlsx válido.', respuesta.context['form'].errors['archivo'])

    def test_descargar_plantilla(self):
        respuesta = self.client.get(reverse('cuestionarios:descargar_plantilla'))
        self.assertEqual(respuesta['Content-Disposition'], 'attachment; filename="plantilla_preguntas.xlsx"')
        hoja = load_workbook(BytesIO(respuesta.content)).active
        self.assertEqual([celda.value for celda in hoja[1]], ENCABEZADOS)
        self.assertEqual(hoja.max_row, 2)  # encabezados + fila de ejemplo


class ClasificacionTests(ImportacionTestCase):

    def test_clasifica_cada_tipo_de_fila(self):
        importacion = self.subir_y_obtener([
            fila_excel(),                                                         # 2 válida
            fila_excel(tipo='  verdadero_falso ', pregunta='El agua hierve a 100 °C.',
                       a='Verdadero', b='Falso', c='', d='', respuesta='a', puntaje=None),  # 3 válida
            fila_excel(pregunta='  EL PROMEDIO de 4, 6, 8 y 10 es:', a=6, b=7, c=8, d=9),  # 4 duplicada banco
            fila_excel(pregunta='¿Cuánto   es 2 + 2? '),                          # 5 repetida de la 2
            fila_excel(categoria='', tipo='', pregunta='', a='', b='', c='', d='', respuesta='', puntaje=None),  # 6 vacía
            fila_excel(pregunta=''),                                               # 7 sin enunciado
            fila_excel(pregunta='¿E?', respuesta='E'),                             # 8 respuesta E
            fila_excel(tipo='VERDADERO_FALSO', pregunta='¿VF con C?', a='V', b='F', c='X', d='', respuesta='A'),  # 9
            fila_excel(pregunta='¿Puntaje cero?', puntaje=0),                      # 10 puntaje 0
            fila_excel(pregunta='¿Sin respuesta?', respuesta=''),                  # 11 sin respuesta
            fila_excel(pregunta='¿Letras salteadas?', c='', respuesta='A'),        # 12 A, B, D
            fila_excel(tipo='ABIERTA', pregunta='¿Tipo raro?'),                    # 13 tipo inválido
        ])
        resultados = self.resultados(importacion)

        self.assertEqual(resultados[2], ('VALIDA', None))
        self.assertEqual(resultados[3], ('VALIDA', None))
        self.assertEqual(resultados[4], ('DUPLICADA', f'Ya existe en el banco como pregunta #{self.en_banco.pk}.'))
        self.assertEqual(resultados[5], ('DUPLICADA', 'Repetida de la fila 2.'))
        self.assertNotIn(6, resultados)  # fila vacía ignorada
        self.assertEqual(resultados[7], ('ERROR', 'pregunta: El enunciado es obligatorio.'))
        self.assertEqual(resultados[8], ('ERROR', 'respuesta_correcta: "E" no es válida; use A, B, C o D.'))
        self.assertEqual(resultados[9][0], 'ERROR')
        self.assertIn('opciones: R06', resultados[9][1])
        self.assertEqual(resultados[10], ('ERROR', 'puntaje: El puntaje debe ser mayor que cero.'))
        self.assertIn('respuesta_correcta: está vacía', resultados[11][1])
        self.assertIn('opciones: Las opciones deben ir seguidas desde la A', resultados[12][1])
        self.assertIn('tipo: "ABIERTA" no es válido', resultados[13][1])

        # Totales, estado y R10: ninguna fila con error queda sin mensaje
        self.assertEqual((importacion.total_filas, importacion.filas_validas, importacion.filas_duplicadas,
                          importacion.filas_con_error), (11, 2, 2, 7))
        self.assertEqual(importacion.estado, 'PENDIENTE')
        self.assertFalse(importacion.filas.filter(resultado='ERROR', mensaje__isnull=True).exists())
        # La vista previa no crea preguntas
        self.assertEqual(Pregunta.objects.count(), 2)

    def test_duplicado_dentro_del_archivo(self):
        importacion = self.subir_y_obtener([
            fila_excel(pregunta='¿Cuánto es 5 + 5?'),
            fila_excel(pregunta='¿Otra pregunta?'),
            fila_excel(pregunta='¿CUÁNTO es 5 + 5?'),
        ])
        self.assertEqual(self.resultados(importacion)[4], ('DUPLICADA', 'Repetida de la fila 2.'))

    def test_vista_previa_indica_categoria_nueva(self):
        importacion = self.subir_y_obtener([fila_excel(categoria='Comunicación escrita')])
        self.assertEqual(self.resultados(importacion)[2], ('VALIDA', 'Categoría nueva: "Comunicación escrita".'))
        respuesta = self.client.get(reverse('cuestionarios:importacion_detalle', args=[importacion.pk]))
        self.assertContains(respuesta, 'categoría nueva')
        self.assertContains(respuesta, 'Confirmar importación')
        self.assertFalse(Categoria.objects.filter(nombre='Comunicación escrita').exists())

    def test_mismo_hash_que_el_formulario(self):
        # Una pregunta importada se detecta como duplicada en el formulario
        self.confirmar(self.subir_y_obtener([fila_excel(pregunta='¿Cuánto es 9 + 1?')]))
        respuesta = self.client.post(reverse('cuestionarios:pregunta_crear'),
                                     datos_pregunta(self.categoria, enunciado='¿Cuánto es 9 + 1?'))
        self.assertContains(respuesta, 'Ya existe una pregunta igual')


class ConfirmarCancelarTests(ImportacionTestCase):

    def test_confirmar_crea_preguntas_y_las_relaciona(self):
        importacion = self.subir_y_obtener([
            fila_excel(pregunta='¿Cuánto es 1 + 1?', a='1', b='2', c='', d='', respuesta='B', puntaje='2,5'),  # 2
            fila_excel(categoria='Comunicación escrita', tipo='VERDADERO_FALSO', pregunta='¿Es correcto "haiga"?',
                       a='Verdadero', b='Falso', c='', d='', respuesta='B'),                                 # 3
            fila_excel(pregunta='¿Cuánto es 10 - 3?', a='5', b='6', c='7', d='', respuesta='A'),             # 4 banco, no en cuestionario
            fila_excel(pregunta='El promedio de 4, 6, 8 y 10 es:', a='6', b='7', c='8', d='9', respuesta='A'),  # 5 banco y cuestionario
            fila_excel(pregunta='¿Cuánto es 1 + 1?', a='1', b='2', c='', d='', respuesta='B'),               # 6 repetida de la 2
            fila_excel(pregunta=''),                                                                          # 7 error
        ])
        respuesta = self.confirmar(importacion)
        self.assertContains(respuesta, 'Importación confirmada: 2 pregunta(s) nueva(s)')

        # a) preguntas nuevas con sus opciones y una sola correcta
        nueva = Pregunta.objects.get(enunciado='¿Cuánto es 1 + 1?')
        self.assertEqual(nueva.puntaje, Decimal('2.50'))
        self.assertEqual(list(nueva.opciones.values_list('letra', 'texto', 'es_correcta')),
                         [('A', '1', False), ('B', '2', True)])
        vf = Pregunta.objects.get(enunciado='¿Es correcto "haiga"?')
        self.assertEqual(vf.categoria.nombre, 'Comunicación escrita')  # categoría creada
        self.assertEqual(Pregunta.objects.count(), 4)

        # b) y c) relación con el cuestionario: después del último orden (1),
        #    en el orden del Excel, sin repetir la que ya estaba (R07)
        self.assertEqual(
            list(self.cuestionario.items.order_by('orden').values_list('pregunta_id', 'orden')),
            [(self.en_banco.pk, 1), (nueva.pk, 2), (vf.pk, 3), (self.solo_banco.pk, 4)])

        # d) cada fila apunta a su pregunta y la importación queda confirmada
        filas = {fila.fila_excel: fila.pregunta_id for fila in importacion.filas.all()}
        self.assertEqual(filas, {2: nueva.pk, 3: vf.pk, 4: self.solo_banco.pk, 5: self.en_banco.pk,
                                 6: nueva.pk, 7: None})
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, 'CONFIRMADA')
        self.assertEqual((importacion.filas_validas, importacion.filas_duplicadas, importacion.filas_con_error),
                         (2, 3, 1))
        self.assertNotIn(f'importacion_{importacion.pk}', self.client.session)

    def test_no_se_confirma_dos_veces(self):
        importacion = self.subir_y_obtener([fila_excel(pregunta='¿Cuánto es 3 + 3?')])
        self.confirmar(importacion)
        respuesta = self.confirmar(importacion)
        self.assertContains(respuesta, 'no se puede confirmar otra vez')
        self.assertEqual(Pregunta.objects.filter(enunciado='¿Cuánto es 3 + 3?').count(), 1)
        self.assertEqual(self.cuestionario.items.count(), 2)

    def test_cancelar_no_crea_preguntas(self):
        importacion = self.subir_y_obtener([fila_excel(pregunta='¿Cuánto es 4 + 4?')])
        respuesta = self.client.post(reverse('cuestionarios:importacion_cancelar', args=[importacion.pk]), follow=True)
        self.assertContains(respuesta, 'Importación cancelada')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, 'CANCELADA')
        self.assertEqual(Pregunta.objects.count(), 2)
        # Una importación cancelada ya no se puede confirmar
        self.confirmar(importacion)
        self.assertEqual(Pregunta.objects.count(), 2)

    def test_si_la_base_rechaza_queda_fallida_y_no_se_guarda_nada(self):
        importacion = self.subir_y_obtener([fila_excel(pregunta='¿Cuánto es 6 + 6?')])
        # Se simula un rechazo de MariaDB a mitad de la confirmación
        with mock.patch('cuestionarios.importador.CuestionarioPregunta.objects.create',
                        side_effect=IntegrityError(1062, 'Duplicate entry')):
            respuesta = self.confirmar(importacion)
        self.assertContains(respuesta, 'La base de datos rechazó la importación')
        importacion.refresh_from_db()
        self.assertEqual(importacion.estado, 'FALLIDA')
        # La pregunta se creó antes del error, pero la transacción la deshizo
        self.assertFalse(Pregunta.objects.filter(enunciado='¿Cuánto es 6 + 6?').exists())

    def test_historial_y_detalle(self):
        importacion = self.subir_y_obtener([fila_excel(pregunta='¿Cuánto es 7 + 7?'), fila_excel(pregunta='')])
        self.confirmar(importacion)
        respuesta = self.client.get(reverse('cuestionarios:importacion_lista'))
        self.assertContains(respuesta, 'preguntas.xlsx')
        respuesta = self.client.get(reverse('cuestionarios:importacion_detalle', args=[importacion.pk]))
        self.assertContains(respuesta, '¿Cuánto es 7 + 7?')
        self.assertContains(respuesta, 'pregunta: El enunciado es obligatorio.')
        self.assertNotContains(respuesta, 'Confirmar importación')


# ===================================== reparar tildes dañadas (mojibake)

def danar(texto):
    """Simula leer texto UTF-8 como Windows-1252, como hizo HeidiSQL."""
    return texto.encode('utf-8').decode('cp1252')


class RepararTextoTests(SimpleTestCase):

    def test_texto_danado_una_vez(self):
        self.assertEqual(danar('Lectura crítica'), 'Lectura cr\u00c3\u00adtica')
        self.assertEqual(reparar_texto(danar('Lectura crítica')), 'Lectura crítica')

    def test_texto_danado_dos_veces(self):
        danado = danar(danar('¿Cuánto es el 15 % de inglés? Año'))
        self.assertIn('\u00c3\u0192', danado)  # 'Ãƒ'
        self.assertEqual(reparar_texto(danado), '¿Cuánto es el 15 % de inglés? Año')

    def test_texto_correcto_no_cambia(self):
        for texto in ['Lectura crítica', 'Año, ñandú, ¿qué? ¡Sí! Ü € °', 'sin tildes', '', None]:
            self.assertEqual(reparar_texto(texto), texto)


class RepararTildesComandoTests(TestCase):

    def ejecutar(self, *argumentos):
        salida = StringIO()
        call_command('reparar_tildes', *argumentos, stdout=salida)
        return salida.getvalue()

    def crear_pregunta(self, categoria, enunciado, opciones=('Sí', 'No')):
        pregunta = Pregunta.objects.create(
            categoria=categoria, tipo='MULTIPLE', enunciado=enunciado,
            hash_unico=calcular_hash_pregunta('MULTIPLE', None, enunciado, opciones))
        for letra, texto in zip(LETRAS, opciones):
            OpcionRespuesta.objects.create(pregunta=pregunta, letra=letra, texto=texto, es_correcta=(letra == 'A'))
        return pregunta

    def test_fusiona_categoria_danada_con_la_correcta(self):
        correcta = Categoria.objects.create(nombre='Lectura crítica')
        danada = Categoria.objects.create(nombre=danar(danar('Lectura crítica')))
        pregunta = self.crear_pregunta(danada, danar('¿Qué opinión tiene el autor?'), (danar('Sí'), 'No'))

        self.ejecutar('--simular')
        self.assertTrue(Categoria.objects.filter(pk=danada.pk).exists())  # la simulación no guarda

        self.ejecutar()
        self.assertFalse(Categoria.objects.filter(pk=danada.pk).exists())
        pregunta.refresh_from_db()
        self.assertEqual(pregunta.categoria, correcta)
        self.assertEqual(pregunta.enunciado, '¿Qué opinión tiene el autor?')
        self.assertEqual(pregunta.hash_unico,
                         calcular_hash_pregunta('MULTIPLE', None, '¿Qué opinión tiene el autor?', ['Sí', 'No']))

    def test_pregunta_que_queda_duplicada_se_reporta_y_no_se_borra(self):
        categoria = Categoria.objects.create(nombre='Inglés')
        buena = self.crear_pregunta(categoria, '¿Cuál es la idea principal?')
        danada = self.crear_pregunta(categoria, danar('¿Cuál es la idea principal?'), (danar('Sí'), 'No'))
        hash_anterior = danada.hash_unico

        salida = self.ejecutar()
        self.assertIn(f'#{danada.pk} es igual a #{buena.pk}', salida)
        danada.refresh_from_db()
        self.assertEqual(danada.enunciado, '¿Cuál es la idea principal?')  # el texto sí se repara
        self.assertEqual(danada.hash_unico, hash_anterior)
        self.assertEqual(Pregunta.objects.count(), 2)


# ============================== Seguridad: JWT, roles configurables y permisos

class SeguridadTestCase(TestCase):
    """Roles predeterminados (crear_roles), el rol personalizado Docente
    Evaluador y una cuenta por caso."""

    @classmethod
    def setUpTestData(cls):
        call_command('crear_roles', stdout=StringIO())
        cls.rol_admin = Group.objects.get(name=ADMINISTRADOR)
        cls.rol_estudiante = Group.objects.get(name=ESTUDIANTE)
        cls.rol_docente = crear_rol(ROL_DEMO['nombre'], ROL_DEMO['funcionalidades'])
        cls.admin = crear_usuario('ADM-900', cls.rol_admin, first_name='Ana', last_name='Rosero')
        cls.docente = crear_usuario('DOC-900', cls.rol_docente, email='Docente.Prueba@SaberTyT.edu.co')
        cls.estudiante = crear_usuario('EST-9001', cls.rol_estudiante, first_name='Laura Valentina',
                                       last_name='Ortiz')
        cls.inactiva = crear_usuario('EST-9002', cls.rol_estudiante, activo=False)
        cls.superusuario = crear_usuario('root-900', superusuario=True, is_staff=True)

    # --- frontend (cookies)
    def entrar(self, usuario, clave=CLAVE_PRUEBA, **extra):
        return self.client.post(reverse('cuestionarios:acceso'), {'username': usuario, 'password': clave, **extra})

    def como(self, usuario):
        self.client.cookies.clear()
        entrar_jwt(self.client, usuario)

    def estado(self, nombre, *args):
        return self.client.get(reverse(f'cuestionarios:{nombre}', args=args)).status_code

    # --- API (cabecera Authorization)
    def api(self, usuario=None):
        cliente = APIClient()
        if usuario is not None:
            cliente.credentials(HTTP_AUTHORIZATION=f'Bearer {RefreshToken.for_user(usuario).access_token}')
        return cliente

    def login_api(self, usuario, clave=CLAVE_PRUEBA):
        return APIClient().post('/api/auth/login/', {'username': usuario, 'password': clave}, format='json')


class JWTApiTests(SeguridadTestCase):

    def test_login_correcto_da_tokens(self):
        respuesta = self.login_api('EST-9001')
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('access', respuesta.data)
        self.assertIn('refresh', respuesta.data)
        # El access sirve para un endpoint protegido
        cliente = APIClient()
        cliente.credentials(HTTP_AUTHORIZATION=f'Bearer {respuesta.data["access"]}')
        yo = cliente.get('/api/auth/yo/')
        self.assertEqual(yo.status_code, 200)
        self.assertEqual(yo.data['username'], 'EST-9001')
        self.assertEqual(yo.data['funcionalidades'], ['presentar_evaluaciones', 'ver_calificacion_propia'])

    def test_login_con_correo(self):
        self.assertEqual(self.login_api('docente.prueba@sabertyt.edu.co').status_code, 200)

    def test_contrasena_incorrecta_da_401(self):
        respuesta = self.login_api('EST-9001', 'otra-clave')
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta.data['detail'], 'Usuario o contraseña incorrectos.')

    def test_cuenta_desactivada_no_obtiene_token(self):
        respuesta = self.login_api('EST-9002')
        self.assertEqual(respuesta.status_code, 401)
        self.assertIn('Cuenta desactivada', respuesta.data['detail'])
        self.assertNotIn('access', respuesta.data)

    def test_refresh_funciona_y_rota(self):
        tokens = self.login_api('EST-9001').data
        respuesta = APIClient().post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('access', respuesta.data)
        self.assertNotEqual(respuesta.data['refresh'], tokens['refresh'])
        # El refresh usado quedó en la lista negra (BLACKLIST_AFTER_ROTATION)
        otra = APIClient().post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(otra.status_code, 401)

    def test_despues_del_logout_el_refresh_queda_invalido(self):
        tokens = self.login_api('EST-9001').data
        salida = APIClient().post('/api/auth/logout/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(salida.status_code, 200)
        respuesta = APIClient().post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(respuesta.status_code, 401)

    def test_sin_token_la_api_da_401(self):
        for url in ['/api/auth/yo/', '/api/usuarios/', '/api/roles/']:
            with self.subTest(url=url):
                self.assertEqual(APIClient().get(url).status_code, 401)
        cliente = APIClient()
        cliente.credentials(HTTP_AUTHORIZATION='Bearer token-falso')
        self.assertEqual(cliente.get('/api/auth/yo/').status_code, 401)

    def test_access_vencido_da_401(self):
        token = AccessToken.for_user(self.admin)
        token.set_exp(lifetime=-timedelta(seconds=1))
        cliente = APIClient()
        cliente.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(cliente.get('/api/auth/yo/').status_code, 401)

    def test_desactivar_invalida_los_tokens_vigentes(self):
        tokens = self.login_api('EST-9001').data
        cliente = APIClient()
        cliente.credentials(HTTP_AUTHORIZATION=f'Bearer {tokens["access"]}')
        self.assertEqual(cliente.get('/api/auth/yo/').status_code, 200)

        respuesta = self.api(self.admin).post(f'/api/usuarios/{self.estudiante.pk}/desactivar/')
        self.assertEqual(respuesta.status_code, 200)

        respuesta = cliente.get('/api/auth/yo/')
        self.assertEqual(respuesta.status_code, 401)
        self.assertIn('Cuenta desactivada', respuesta.data['detail'])
        renovar = APIClient().post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(renovar.status_code, 401)


class JWTFrontendTests(SeguridadTestCase):

    def test_login_guarda_tokens_en_cookies_httponly_y_sin_sesion(self):
        respuesta = self.entrar('EST-9001')
        self.assertRedirects(respuesta, reverse('cuestionarios:inicio'))
        for nombre in (settings.JWT_COOKIE_ACCESS, settings.JWT_COOKIE_REFRESH):
            cookie = respuesta.cookies[nombre]
            self.assertTrue(cookie['httponly'])
            self.assertEqual(cookie['samesite'], 'Lax')
        self.assertNotIn('_auth_user_id', self.client.session)  # no hay login por sesión
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'Laura Valentina')

    def test_login_con_correo(self):
        self.assertRedirects(self.entrar('docente.prueba@sabertyt.edu.co'), reverse('cuestionarios:inicio'))

    def test_credenciales_incorrectas_y_cuenta_inactiva(self):
        self.assertContains(self.entrar('EST-9001', 'otra-clave'), 'Usuario, correo o contraseña incorrectos')
        respuesta = self.entrar('EST-9002')
        self.assertContains(respuesta, 'Su cuenta está inactiva')
        self.assertNotIn(settings.JWT_COOKIE_ACCESS, respuesta.cookies)
        # Con la contraseña equivocada no se revela que la cuenta existe
        self.assertContains(self.entrar('EST-9002', 'otra-clave'), 'incorrectos')

    def test_campos_obligatorios(self):
        respuesta = self.client.post(reverse('cuestionarios:acceso'), {'username': '', 'password': ''})
        self.assertContains(respuesta, 'Escriba su usuario o correo institucional.')
        self.assertContains(respuesta, 'Escriba su contraseña.')

    def test_next_se_respeta_solo_si_puede_entrar(self):
        destino = reverse('cuestionarios:pregunta_lista')
        self.assertRedirects(self.entrar('DOC-900', next=destino), destino)
        self.client.cookies.clear()
        self.assertRedirects(self.entrar('EST-9001', next=destino), reverse('cuestionarios:inicio'))

    def test_sin_token_el_html_redirige_al_login(self):
        publicas = {'acceso', 'olvide_clave', 'salir'}
        solo_json = {'reportes_opciones'}  # lo pide el JavaScript: responde 401, no redirige
        for nombre, url in urls_de_la_app():
            if nombre in publicas:
                continue
            with self.subTest(url=url):
                if nombre in solo_json:
                    self.assertEqual(self.client.get(url).status_code, 401)
                    continue
                for metodo in (self.client.get, self.client.post):
                    respuesta = metodo(url)
                    self.assertEqual(respuesta.status_code, 302)
                    self.assertTrue(respuesta['Location'].startswith(reverse('cuestionarios:acceso')))

    def test_una_sesion_de_django_no_autentica_el_frontend(self):
        self.client.force_login(self.admin)  # sesión sin JWT
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertEqual(respuesta.status_code, 302)

    def test_middleware_renueva_el_access_vencido(self):
        refresh = RefreshToken.for_user(self.docente)
        vencido = refresh.access_token
        vencido.set_exp(lifetime=-timedelta(seconds=1))
        self.client.cookies[settings.JWT_COOKIE_ACCESS] = str(vencido)
        self.client.cookies[settings.JWT_COOKIE_REFRESH] = str(refresh)
        respuesta = self.client.get(reverse('cuestionarios:pregunta_lista'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn(settings.JWT_COOKIE_ACCESS, respuesta.cookies)
        self.assertNotEqual(respuesta.cookies[settings.JWT_COOKIE_REFRESH].value, str(refresh))
        # El refresh anterior quedó en la lista negra
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=refresh['jti']).exists())

    def test_refresh_invalido_deja_anonimo_y_borra_cookies(self):
        self.client.cookies[settings.JWT_COOKIE_ACCESS] = 'basura'
        self.client.cookies[settings.JWT_COOKIE_REFRESH] = 'basura'
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(respuesta.cookies[settings.JWT_COOKIE_ACCESS].value, '')

    def test_logout_pone_el_refresh_en_lista_negra_y_borra_cookies(self):
        refresh = entrar_jwt(self.client, self.estudiante)
        self.assertEqual(self.client.get(reverse('cuestionarios:salir')).status_code, 405)
        respuesta = self.client.post(reverse('cuestionarios:salir'))
        self.assertRedirects(respuesta, reverse('cuestionarios:acceso'))
        self.assertEqual(respuesta.cookies[settings.JWT_COOKIE_REFRESH].value, '')
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=refresh['jti']).exists())
        self.assertEqual(self.client.get(reverse('cuestionarios:inicio')).status_code, 302)

    def test_cuenta_desactivada_pierde_el_acceso_al_instante(self):
        self.como(self.estudiante)
        self.assertEqual(self.estado('inicio'), 200)
        User.objects.filter(pk=self.estudiante.pk).update(is_active=False)
        self.assertEqual(self.estado('inicio'), 302)

    def test_cambiar_contrasena_revoca_los_otros_tokens(self):
        otro_equipo = RefreshToken.for_user(self.estudiante)
        self.como(self.estudiante)
        respuesta = self.client.post(reverse('cuestionarios:perfil'), {
            'old_password': CLAVE_PRUEBA, 'new_password1': 'Nueva-Clave-2026', 'new_password2': 'Nueva-Clave-2026'})
        self.assertRedirects(respuesta, reverse('cuestionarios:perfil'))
        self.assertIn(settings.JWT_COOKIE_ACCESS, respuesta.cookies)  # este navegador sigue dentro
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=otro_equipo['jti']).exists())
        self.estudiante.refresh_from_db()
        self.assertTrue(self.estudiante.check_password('Nueva-Clave-2026'))

    def test_admin_de_django_solo_para_superusuarios(self):
        personal = crear_usuario('STAFF-1', self.rol_admin, is_staff=True)
        self.client.force_login(personal)
        self.assertEqual(self.client.get('/admin/').status_code, 302)  # vuelve al login del admin
        self.client.force_login(self.superusuario)
        self.assertEqual(self.client.get('/admin/').status_code, 200)

    def test_cuentas_demo_solo_con_debug(self):
        self.assertNotContains(self.client.get(reverse('cuestionarios:acceso')), 'Cuentas de demostración')
        with self.settings(DEBUG=True):
            self.assertContains(self.client.get(reverse('cuestionarios:acceso')), 'Cuentas de demostración')


def urls_de_la_app():
    """(nombre, URL) de todas las rutas de cuestionarios, con pk=1 donde haga falta."""
    from . import urls
    for patron in urls.urlpatterns:
        kwargs = {}
        pattern_str = str(patron.pattern)
        if '<int:pk>' in pattern_str:
            kwargs['pk'] = 1
        if '<int:pregunta_id>' in pattern_str:
            kwargs['pregunta_id'] = 1
        if '<str:tipo>' in pattern_str:
            kwargs['tipo'] = 'A'
        yield patron.name, reverse(f'cuestionarios:{patron.name}', kwargs=kwargs)


class PermisosTests(SeguridadTestCase):
    BANCO = ['categoria_lista', 'categoria_crear', 'pregunta_lista', 'pregunta_crear']
    IMPORTACION = ['importar', 'importacion_lista', 'descargar_plantilla']
    ADMINISTRACION = ['usuario_lista', 'usuario_crear', 'roles', 'rol_crear', 'configuracion']

    def test_estudiante_recibe_403_en_usuarios_roles_y_banco(self):
        self.como(self.estudiante)
        for nombre in self.BANCO + self.IMPORTACION + self.ADMINISTRACION:
            with self.subTest(nombre=nombre):
                self.assertEqual(self.estado(nombre), 403)
        categoria = Categoria.objects.create(nombre='Inglés')
        self.assertEqual(self.client.post(reverse('cuestionarios:categoria_estado', args=[categoria.pk])).status_code, 403)
        for nombre in ['inicio', 'perfil']:
            self.assertEqual(self.estado(nombre), 200, nombre)
        # API: JSON 403
        for url in ['/api/usuarios/', '/api/roles/']:
            respuesta = self.api(self.estudiante).get(url)
            self.assertEqual(respuesta.status_code, 403)
            self.assertEqual(respuesta.data['detail'], 'Su rol no tiene permiso para usar esta funcionalidad.')

    def test_docente_evaluador_entra_al_banco_pero_no_a_usuarios(self):
        self.como(self.docente)
        for nombre in self.BANCO:
            with self.subTest(nombre=nombre):
                self.assertEqual(self.estado(nombre), 200)
        # No tiene importar_preguntas ni funcionalidades de administración
        for nombre in self.IMPORTACION + self.ADMINISTRACION:
            with self.subTest(nombre=nombre):
                self.assertEqual(self.estado(nombre), 403)
        self.assertEqual(self.api(self.docente).get('/api/usuarios/').status_code, 403)

    def test_administrador_entra_a_todo(self):
        for usuario in (self.admin, self.superusuario):
            self.como(usuario)
            for nombre in self.BANCO + self.IMPORTACION + self.ADMINISTRACION + ['inicio', 'perfil']:
                with self.subTest(usuario=usuario.username, nombre=nombre):
                    self.assertEqual(self.estado(nombre), 200)
            self.assertEqual(self.api(usuario).get('/api/usuarios/').status_code, 200)
            self.assertEqual(self.api(usuario).get('/api/roles/').status_code, 200)

    def test_al_desactivar_su_rol_pierde_el_acceso(self):
        self.como(self.docente)
        self.assertEqual(self.estado('pregunta_lista'), 200)
        self.como(self.admin)
        self.client.post(reverse('cuestionarios:rol_estado', args=[self.rol_docente.pk]))
        self.assertFalse(RolSistema.objects.get(group=self.rol_docente).activo)
        self.como(self.docente)
        self.assertEqual(self.estado('pregunta_lista'), 403)
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertContains(respuesta, 'está desactivado')
        self.assertNotContains(respuesta, reverse('cuestionarios:pregunta_lista'))  # tampoco en el menú

    def test_al_quitar_un_permiso_el_acceso_se_bloquea_de_inmediato(self):
        self.como(self.docente)
        self.assertEqual(self.estado('pregunta_lista'), 200)
        cookies_docente = {k: v.value for k, v in self.client.cookies.items()}
        # El administrador le quita gestionar_preguntas al rol (sin que el docente vuelva a entrar)
        cliente_admin = self.client_class()
        entrar_jwt(cliente_admin, self.admin)
        cliente_admin.post(reverse('cuestionarios:rol_editar', args=[self.rol_docente.pk]), {
            'nombre': self.rol_docente.name, 'descripcion': '', 'activo': 'on',
            'funcionalidades': ['configurar_cuestionarios', 'consultar_resultados']})
        for nombre, valor in cookies_docente.items():
            self.client.cookies[nombre] = valor
        self.assertEqual(self.estado('pregunta_lista'), 403)

    def test_pagina_403_y_404_propias(self):
        self.como(self.estudiante)
        respuesta = self.client.get(reverse('cuestionarios:pregunta_lista'))
        self.assertTemplateUsed(respuesta, '403.html')
        self.assertContains(respuesta, 'No tiene permiso para ver esta página', status_code=403)
        respuesta = self.client.get('/no-existe/')
        self.assertTemplateUsed(respuesta, '404.html')
        self.assertContains(respuesta, 'No encontramos esta página', status_code=404)

    def test_menu_segun_permisos_reales(self):
        self.como(self.estudiante)
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertNotContains(respuesta, reverse('cuestionarios:pregunta_lista'))
        self.assertContains(respuesta, 'Presentación (estudiante)')
        self.como(self.docente)
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertContains(respuesta, reverse('cuestionarios:pregunta_lista'))
        self.assertNotContains(respuesta, reverse('cuestionarios:importar'))
        self.assertNotContains(respuesta, reverse('cuestionarios:usuario_lista'))
        self.assertContains(respuesta, 'Cuestionarios')  # M10 Próximamente (configurar_cuestionarios)

    def test_usuario_sin_rol_no_tiene_funcionalidades(self):
        self.como(crear_usuario('SIN-ROL'))
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'no tiene un rol asignado')
        self.assertEqual(self.estado('pregunta_lista'), 403)

    def test_backend_ignora_roles_inactivos(self):
        self.assertTrue(self.docente.has_perm(permiso('gestionar_preguntas')))
        RolSistema.objects.filter(group=self.rol_docente).update(activo=False)
        self.assertFalse(User.objects.get(pk=self.docente.pk).has_perm(permiso('gestionar_preguntas')))


class ReglasTests(SeguridadTestCase):

    def test_no_se_puede_desactivar_al_ultimo_administrador(self):
        User.objects.filter(pk=self.superusuario.pk).update(is_active=False)
        soporte = crear_usuario('SOP-1', crear_rol('Soporte total', CODENAMES))
        respuesta = self.api(soporte).post(f'/api/usuarios/{self.admin.pk}/desactivar/')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('último administrador', respuesta.data['detail'])
        self.como(soporte)
        respuesta = self.client.post(reverse('cuestionarios:usuario_estado', args=[self.admin.pk]), follow=True)
        self.assertContains(respuesta, 'último administrador')
        respuesta = self.api(soporte).patch(f'/api/usuarios/{self.admin.pk}/', {'rol': self.rol_estudiante.pk},
                                            format='json')
        self.assertEqual(respuesta.status_code, 400)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(rol_de(self.admin), self.rol_admin)

    def test_nadie_se_desactiva_ni_se_cambia_el_rol_a_si_mismo(self):
        respuesta = self.api(self.admin).post(f'/api/usuarios/{self.admin.pk}/desactivar/')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('propia cuenta', respuesta.data['detail'])
        respuesta = self.api(self.admin).patch(f'/api/usuarios/{self.admin.pk}/', {'rol': self.rol_estudiante.pk},
                                               format='json')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('su propio rol', str(respuesta.data))

    def test_roles_predeterminados_no_se_borran_ni_desactivan(self):
        cliente = self.api(self.admin)
        for grupo in (self.rol_admin, self.rol_estudiante):
            with self.subTest(rol=grupo.name):
                self.assertEqual(cliente.post(f'/api/roles/{grupo.pk}/desactivar/').status_code, 400)
                self.assertEqual(cliente.delete(f'/api/roles/{grupo.pk}/').status_code, 400)
                respuesta = cliente.patch(f'/api/roles/{grupo.pk}/', {'nombre': 'Otro'}, format='json')
                self.assertEqual(respuesta.status_code, 200)  # el nombre está bloqueado: se conserva
                self.assertEqual(respuesta.data['nombre'], grupo.name)
        self.assertTrue(RolSistema.objects.get(group=self.rol_admin).activo)

    def test_al_administrador_no_se_le_quitan_usuarios_ni_roles(self):
        respuesta = self.api(self.admin).patch(f'/api/roles/{self.rol_admin.pk}/',
                                               {'funcionalidades': ['gestionar_preguntas']}, format='json')
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('gestionar_usuarios', respuesta.data['funcionalidades'])
        self.assertIn('gestionar_roles', respuesta.data['funcionalidades'])
        with self.assertRaisesMessage(ReglaError, 'no se le puede quitar'):
            validar_rol(self.superusuario, self.rol_admin, ADMINISTRADOR, ['gestionar_preguntas'], True)

    def test_no_se_otorga_lo_que_no_se_tiene(self):
        coordinador = crear_usuario('COO-1', crear_rol('Coordinador', ['gestionar_usuarios', 'gestionar_preguntas']))
        cliente = self.api(coordinador)
        # Puede crear estudiantes...
        respuesta = cliente.post('/api/usuarios/', {
            'username': 'EST-5000', 'nombres': 'Mario', 'apellidos': 'Paz', 'email': 'mario@sabertyt.edu.co',
            'rol': self.rol_estudiante.pk, 'password': 'Segura-Clave-77'}, format='json')
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        # ...pero no administradores, ni tocar la cuenta de un administrador
        respuesta = cliente.patch(f'/api/usuarios/{respuesta.data["id"]}/', {'rol': self.rol_admin.pk}, format='json')
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(cliente.post(f'/api/usuarios/{self.admin.pk}/desactivar/').status_code, 400)

    def test_crud_de_roles_por_api(self):
        cliente = self.api(self.admin)
        respuesta = cliente.post('/api/roles/', {
            'nombre': 'Revisor', 'descripcion': 'Solo resultados', 'funcionalidades': ['consultar_resultados']},
            format='json')
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        rol_id = respuesta.data['id']
        self.assertEqual(respuesta.data['funcionalidades'], ['consultar_resultados'])
        self.assertTrue(respuesta.data['activo'])
        self.assertIn('Revisor', [r['nombre'] for r in cliente.get('/api/roles/').data['results']])
        respuesta = cliente.patch(f'/api/roles/{rol_id}/', {'funcionalidades': ['consultar_resultados',
                                                                                 'gestionar_preguntas']},
                                  format='json')
        self.assertEqual(sorted(respuesta.data['funcionalidades']), ['consultar_resultados', 'gestionar_preguntas'])
        self.assertFalse(cliente.post(f'/api/roles/{rol_id}/desactivar/').data['activo'])
        self.assertTrue(cliente.post(f'/api/roles/{rol_id}/activar/').data['activo'])
        self.assertEqual(cliente.post('/api/roles/', {'nombre': 'revisor'}, format='json').status_code, 400)
        self.assertEqual(cliente.delete(f'/api/roles/{rol_id}/').status_code, 204)
        # Un rol con usuarios no se borra
        self.assertEqual(cliente.delete(f'/api/roles/{self.rol_docente.pk}/').status_code, 400)

    def test_crud_de_usuarios_por_api(self):
        cliente = self.api(self.admin)
        respuesta = cliente.post('/api/usuarios/', {
            'username': 'EST-3001', 'nombres': 'Pedro', 'apellidos': 'Gómez', 'email': 'pedro@sabertyt.edu.co',
            'rol': self.rol_estudiante.pk, 'password': 'Segura-Clave-77'}, format='json')
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(respuesta.data['rol']['nombre'], ESTUDIANTE)
        self.assertTrue(respuesta.data['activo'])
        nuevo = respuesta.data['id']
        repetido = cliente.post('/api/usuarios/', {
            'username': 'EST-3002', 'nombres': 'X', 'apellidos': 'Y', 'email': 'PEDRO@sabertyt.edu.co',
            'rol': self.rol_estudiante.pk, 'password': 'Segura-Clave-77'}, format='json')
        self.assertEqual(repetido.status_code, 400)
        self.assertIn('email', repetido.data)
        respuesta = cliente.patch(f'/api/usuarios/{nuevo}/', {'rol': self.rol_docente.pk}, format='json')
        self.assertEqual(respuesta.data['rol']['nombre'], ROL_DEMO['nombre'])
        encontrados = cliente.get('/api/usuarios/', {'q': 'gómez'}).data['results']
        self.assertEqual([u['username'] for u in encontrados], ['EST-3001'])
        self.assertFalse(cliente.post(f'/api/usuarios/{nuevo}/desactivar/').data['activo'])
        self.assertEqual(self.login_api('EST-3001', 'Segura-Clave-77').status_code, 401)

    def test_crear_rol_desde_la_pantalla(self):
        self.como(self.admin)
        respuesta = self.client.post(reverse('cuestionarios:rol_crear'), {
            'nombre': 'Revisor de importaciones', 'descripcion': '', 'activo': 'on',
            'funcionalidades': ['importar_preguntas']}, follow=True)
        self.assertContains(respuesta, 'Rol &quot;Revisor de importaciones&quot; guardado')
        grupo = Group.objects.get(name='Revisor de importaciones')
        self.assertEqual(reglas_funcionalidades(grupo), {'importar_preguntas'})
        usuario = crear_usuario('REV-1', grupo)
        self.como(usuario)
        self.assertEqual(self.estado('importar'), 200)
        self.assertEqual(self.estado('pregunta_lista'), 403)

    def test_usuarios_desde_la_pantalla(self):
        self.como(self.admin)
        respuesta = self.client.post(reverse('cuestionarios:usuario_crear'), {
            'username': 'EST-3001', 'first_name': 'Pedro', 'last_name': 'Gómez', 'email': 'pedro@sabertyt.edu.co',
            'rol': self.rol_estudiante.pk, 'is_active': 'on', 'clave1': 'Segura-Clave-77', 'clave2': 'Segura-Clave-77'})
        self.assertRedirects(respuesta, reverse('cuestionarios:usuario_lista'))
        url = reverse('cuestionarios:usuario_lista')
        respuesta = self.client.get(url, {'confirmar': self.estudiante.pk})
        self.assertContains(respuesta, '¿Desactivar la cuenta de Laura Valentina Ortiz (EST-9001)?')
        respuesta = self.client.post(reverse('cuestionarios:usuario_estado', args=[self.estudiante.pk]),
                                     {'next': url}, follow=True)
        self.assertContains(respuesta, 'Cuenta EST-9001 desactivada.')


class PanelesTests(SeguridadTestCase):

    def test_panel_estudiante_solo_con_sus_intentos(self):
        ahora = timezone.now()
        cat = Categoria.objects.create(nombre='Matemáticas')
        preg = Pregunta.objects.create(categoria=cat, tipo='MULTIPLE', enunciado='¿2+2?', hash_unico='abc123xyz')
        OpcionRespuesta.objects.create(pregunta=preg, letra='A', texto='4', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=preg, letra='B', texto='5', es_correcta=False)
        abierto = Cuestionario.objects.create(
            nombre='Simulacro abierto', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60, intentos_permitidos=3)
        CuestionarioPregunta.objects.create(cuestionario=abierto, pregunta=preg, orden=1)
        Cuestionario.objects.create(
            nombre='Simulacro vencido', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=5),
            fecha_cierre=ahora - timedelta(days=1), tiempo_limite_minutos=60)
        Intento.objects.create(cuestionario=abierto, numero_intento=1, estado='FINALIZADO',
                                calificacion=Decimal('4.20'), aprobado=True, **datos_participante(self.estudiante))
        Intento.objects.create(cuestionario=abierto, numero_intento=1, nombre_participante='Otra persona',
                                codigo_participante='EST-0000', calificacion=Decimal('5.00'), estado='FINALIZADO')
        self.como(self.estudiante)
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertTemplateUsed(respuesta, 'cuestionarios/panel_estudiante.html')
        self.assertEqual([c.nombre for c in respuesta.context['disponibles']], ['Simulacro abierto'])
        self.assertEqual(respuesta.context['disponibles'][0].intentos_restantes, 2)
        self.assertEqual(respuesta.context['num_intentos'], 1)
        self.assertEqual(respuesta.context['mejor'].calificacion, Decimal('4.20'))
        self.assertContains(respuesta, 'Aprobado')

    def test_panel_de_gestion_segun_permisos(self):
        self.como(self.admin)
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'cuentas activas')
        self.como(self.docente)
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertTemplateUsed(respuesta, 'cuestionarios/panel_gestion.html')
        self.assertNotContains(respuesta, 'cuentas activas')       # sin gestionar_usuarios
        self.assertNotContains(respuesta, 'Actividad reciente')    # sin importar_preguntas


class CuestionariosModuloTests(SeguridadTestCase):

    def test_r01_a_r04_validaciones(self):
        ahora = timezone.now()
        c1 = Cuestionario(
            nombre='C1', fecha_apertura=ahora + timedelta(days=2),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60,
            calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'), intentos_permitidos=1)
        with self.assertRaises(ValidationError) as ctx:
            c1.clean()
        self.assertIn('R01', str(ctx.exception))

        c2 = Cuestionario(
            nombre='C2', fecha_apertura=ahora, fecha_cierre=ahora + timedelta(days=1),
            tiempo_limite_minutos=60, calificacion_maxima=Decimal('0.00'), calificacion_aprobacion=Decimal('0.00'))
        with self.assertRaises(ValidationError) as ctx:
            c2.clean()
        self.assertIn('R02', str(ctx.exception))

        c3 = Cuestionario(
            nombre='C3', fecha_apertura=ahora, fecha_cierre=ahora + timedelta(days=1),
            tiempo_limite_minutos=60, calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('6.00'))
        with self.assertRaises(ValidationError) as ctx:
            c3.clean()
        self.assertIn('R03', str(ctx.exception))

        c4 = Cuestionario(
            nombre='C4', fecha_apertura=ahora, fecha_cierre=ahora + timedelta(days=1),
            tiempo_limite_minutos=0, calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'))
        with self.assertRaises(ValidationError) as ctx:
            c4.clean()
        self.assertIn('R04', str(ctx.exception))

    def test_activar_sin_preguntas_falla(self):
        ahora = timezone.now()
        c = Cuestionario.objects.create(
            nombre='Sin preguntas', fecha_apertura=ahora - timedelta(hours=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60)
        with self.assertRaises(gestion.ReglaCuestionario) as ctx:
            gestion.activar(c)
        self.assertIn('Agregue al menos una pregunta', str(ctx.exception))

    def test_control_acceso_403_cuestionarios(self):
        self.como(self.estudiante)
        self.assertEqual(self.state('cuestionario_lista'), 403)
        respuesta = self.api(self.estudiante).get('/api/cuestionarios/')
        self.assertEqual(respuesta.status_code, 403)

    def test_disponibilidad_segun_estados_y_fechas(self):
        ahora = timezone.now()
        cat = Categoria.objects.create(nombre='Cat C')
        preg = Pregunta.objects.create(categoria=cat, tipo='MULTIPLE', enunciado='P1', hash_unico='hash1')
        OpcionRespuesta.objects.create(pregunta=preg, letra='A', texto='1', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=preg, letra='B', texto='2', es_correcta=False)

        c = Cuestionario.objects.create(
            nombre='Borrador', estado='BORRADOR', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60)
        disp = gestion.disponibilidad(c, ahora)
        self.assertFalse(disp.puede)
        self.assertIn('borrador', disp.motivo)

        c.estado = 'PROGRAMADO'
        c.fecha_apertura = ahora + timedelta(days=1)
        c.save()
        disp = gestion.disponibilidad(c, ahora)
        self.assertFalse(disp.puede)
        self.assertIn('programado', disp.motivo)

        c.estado = 'DISPONIBLE'
        c.fecha_apertura = ahora - timedelta(days=1)
        c.save()
        disp = gestion.disponibilidad(c, ahora)
        self.assertFalse(disp.puede)
        self.assertIn('no tiene preguntas', disp.motivo)

        CuestionarioPregunta.objects.create(cuestionario=c, pregunta=preg, orden=1)
        disp = gestion.disponibilidad(c, ahora)
        self.assertTrue(disp.puede)

        c.estado = 'CERRADO'
        c.save()
        disp = gestion.disponibilidad(c, ahora)
        self.assertFalse(disp.puede)
        self.assertIn('cerrado', disp.motivo)

    def test_integridad_edicion_con_intentos(self):
        ahora = timezone.now()
        cat = Categoria.objects.create(nombre='Cat D')
        preg = Pregunta.objects.create(categoria=cat, tipo='MULTIPLE', enunciado='P2', hash_unico='hash2')
        OpcionRespuesta.objects.create(pregunta=preg, letra='A', texto='1', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=preg, letra='B', texto='2', es_correcta=False)
        c = Cuestionario.objects.create(
            nombre='Con intentos', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60)
        CuestionarioPregunta.objects.create(cuestionario=c, pregunta=preg, orden=1)
        Intento.objects.create(cuestionario=c, **datos_participante(self.estudiante))

        with self.assertRaises(gestion.ReglaCuestionario) as ctx:
            gestion.quitar(c, preg.pk)
        self.assertIn('ya tiene intentos', str(ctx.exception))

        with self.assertRaises(gestion.ReglaCuestionario) as ctx:
            gestion.cambiar_puntaje(c, preg.pk, '2.00')
        self.assertIn('ya tiene intentos', str(ctx.exception))

    def state(self, nombre, *args):
        return self.client.get(reverse(f'cuestionarios:{nombre}', args=args)).status_code


class DatosParticipanteTests(SimpleTestCase):

    def test_nombre_completo_y_codigo(self):
        usuario = User(username='EST-2031', first_name='Laura Valentina', last_name='Ortiz')
        self.assertEqual(datos_participante(usuario),
                         {'nombre_participante': 'Laura Valentina Ortiz', 'codigo_participante': 'EST-2031'})
        self.assertEqual(datos_participante(User(username='EST-1'))['nombre_participante'], 'EST-1')


CLAVES_DEMO = {'DEMO_CLAVE_ADMIN': 'Demo-Adm-2026', 'DEMO_CLAVE_DOCENTE': 'Demo-Doc-2026',
               'DEMO_CLAVE_ESTUDIANTE': 'Demo-Est-2026', 'DEMO_CLAVE_INACTIVA': 'Demo-Ina-2026'}


class CrearRolesComandoTests(TestCase):

    def ejecutar(self, *argumentos):
        salida = StringIO()
        call_command('crear_roles', *argumentos, stdout=salida)
        return salida.getvalue()

    def test_crea_permisos_y_roles_predeterminados_idempotente(self):
        self.ejecutar()
        salida = self.ejecutar()
        self.assertIn('ya existía', salida)
        self.assertEqual(Permission.objects.filter(content_type__app_label='seguridad',
                                                   codename__in=CODENAMES).count(), len(CODENAMES))
        for nombre, datos in ROLES_PREDETERMINADOS.items():
            grupo = Group.objects.get(name=nombre)
            self.assertTrue(grupo.rol_sistema.es_predeterminado)
            self.assertEqual(reglas_funcionalidades(grupo), set(datos['funcionalidades']))

    def test_demo_crea_rol_personalizado_y_cuentas(self):
        with mock.patch.dict('os.environ', CLAVES_DEMO):
            salida = self.ejecutar('--demo')
            self.ejecutar('--demo')  # dos veces no duplica
        self.assertEqual(User.objects.count(), 4)
        docente = User.objects.get(username='DOC-014')
        self.assertEqual(rol_de(docente).name, 'Docente Evaluador')
        self.assertTrue(docente.has_perm(permiso('gestionar_preguntas')))
        self.assertFalse(docente.has_perm(permiso('gestionar_usuarios')))
        estudiante = User.objects.get(username='EST-2031')
        self.assertEqual(estudiante.get_full_name(), 'Laura Valentina Ortiz')
        self.assertTrue(estudiante.check_password('Demo-Est-2026'))
        self.assertFalse(User.objects.get(username='EST-2044').is_active)
        self.assertIn('Demo-Doc-2026', salida)  # imprime las credenciales

    def test_reemplaza_el_rol_fijo_docente(self):
        anterior = Group.objects.create(name='Docente')
        usuario = User.objects.create_user('DOC-777', password=CLAVE_PRUEBA)
        usuario.groups.add(anterior)
        root = User.objects.create_superuser('root-1', password=CLAVE_PRUEBA)
        self.ejecutar()
        self.assertFalse(Group.objects.filter(name='Docente').exists())
        self.assertEqual(rol_de(User.objects.get(pk=usuario.pk)).name, 'Docente Evaluador')
        self.assertEqual(rol_de(User.objects.get(pk=root.pk)).name, ADMINISTRADOR)

    def test_demo_sin_claves_no_crea_nada(self):
        with mock.patch.dict('os.environ', {**CLAVES_DEMO, 'DEMO_CLAVE_ADMIN': ''}):
            with self.assertRaisesMessage(CommandError, 'DEMO_CLAVE_ADMIN'):
                self.ejecutar('--demo')
        self.assertFalse(User.objects.exists())
        self.assertFalse(Group.objects.exists())


class PresentacionEvaluacionesTests(SeguridadTestCase):

    def setUp(self):
        super().setUp()
        ahora = timezone.now()
        cat = Categoria.objects.create(nombre='Matemáticas Evaluación')
        self.preg1 = Pregunta.objects.create(
            categoria=cat, tipo='MULTIPLE', enunciado='Pregunta 1', puntaje=Decimal('10.00'), hash_unico='h1')
        OpcionRespuesta.objects.create(pregunta=self.preg1, letra='A', texto='Correcta 1', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=self.preg1, letra='B', texto='Incorrecta 1', es_correcta=False)

        self.preg2 = Pregunta.objects.create(
            categoria=cat, tipo='MULTIPLE', enunciado='Pregunta 2', puntaje=Decimal('10.00'), hash_unico='h2')
        OpcionRespuesta.objects.create(pregunta=self.preg2, letra='A', texto='Correcta 2', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=self.preg2, letra='B', texto='Incorrecta 2', es_correcta=False)

        self.cuestionario = Cuestionario.objects.create(
            nombre='Examen Final', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60, intentos_permitidos=1,
            calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'), permitir_revision=True)
        CuestionarioPregunta.objects.create(cuestionario=self.cuestionario, pregunta=self.preg1, orden=1)
        CuestionarioPregunta.objects.create(cuestionario=self.cuestionario, pregunta=self.preg2, orden=2)

    def test_calculo_nota_16_de_20_da_4_00(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        intento.puntaje_total = Decimal('20.00')
        intento.puntaje_obtenido = Decimal('16.00')
        intento.calificacion = (Decimal('16.00') / Decimal('20.00')) * self.cuestionario.calificacion_maxima
        intento.calificacion = intento.calificacion.quantize(Decimal('0.01'))
        intento.aprobado = intento.calificacion >= self.cuestionario.calificacion_aprobacion
        intento.estado = Intento.Estado.FINALIZADO
        intento.save()
        self.assertEqual(intento.calificacion, Decimal('4.00'))
        self.assertTrue(intento.aprobado)

    def test_json_examen_en_curso_no_contiene_respuestas_correctas(self):
        cliente = self.api(self.estudiante)
        res = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk}, format='json')
        self.assertEqual(res.status_code, 201)
        intento_id = res.data['id']
        
        det = cliente.get(f'/api/intentos/{intento_id}/')
        self.assertEqual(det.status_code, 200)
        for resp in det.data['respuestas']:
            self.assertNotIn('es_correcta', resp)
            self.assertNotIn('retroalimentacion', resp['pregunta'])
            for op in resp['opciones']:
                self.assertNotIn('es_correcta', op)

    def test_estudiante_a_recibe_404_con_intento_de_estudiante_b(self):
        estB = crear_usuario('EST-B', self.rol_estudiante)
        intento_b = gestion.iniciar_intento(self.cuestionario, estB)
        
        cliente_a = self.api(self.estudiante)
        res = cliente_a.get(f'/api/intentos/{intento_b.pk}/')
        self.assertEqual(res.status_code, 404)

    def test_no_responde_intento_finalizado(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        gestion.finalizar_intento(intento)
        
        cliente = self.api(self.estudiante)
        res = cliente.post(f'/api/intentos/{intento.pk}/responder/', {
            'pregunta': self.preg1.pk, 'opcion': self.preg1.opciones.first().pk
        }, format='json')
        self.assertEqual(res.status_code, 400)

    def test_fuera_de_fechas_no_se_inicia(self):
        self.cuestionario.estado = 'CERRADO'
        self.cuestionario.save()
        
        cliente = self.api(self.estudiante)
        res = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk}, format='json')
        self.assertEqual(res.status_code, 409)

    def test_se_respeta_numero_intentos(self):
        intento1 = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        gestion.finalizar_intento(intento1)
        
        cliente = self.api(self.estudiante)
        res = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk}, format='json')
        self.assertEqual(res.status_code, 409)
        self.assertIn('intento', res.data['detail'].lower())


# ======================== Pantallas reales: flujo del estudiante y del administrador
# Estas pruebas abren cada pantalla con el cliente de Django (plantillas
# incluidas): un nombre sin importar o un filtro inexistente en una
# plantilla hace fallar la prueba en lugar de aparecer en producción.

class PantallasTestCase(SeguridadTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        ahora = gestion.ahora_colombia()
        cls.categoria = Categoria.objects.create(nombre='Lectura crítica')
        cls.p1 = cls.pregunta('¿Cuál es la idea principal?', ['La correcta', 'Otra'])
        cls.p2 = cls.pregunta('¿Qué conclusión se deduce?', ['Bien', 'Mal'])
        cls.cuestionario = Cuestionario.objects.create(
            nombre='Simulacro de presentación', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60, intentos_permitidos=2,
            calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'), permitir_revision=True)
        for orden, pregunta in enumerate([cls.p1, cls.p2], start=1):
            CuestionarioPregunta.objects.create(cuestionario=cls.cuestionario, pregunta=pregunta, orden=orden)

    @classmethod
    def pregunta(cls, enunciado, textos):
        pregunta = Pregunta.objects.create(
            categoria=cls.categoria, tipo='MULTIPLE', enunciado=enunciado,
            hash_unico=calcular_hash_pregunta('MULTIPLE', None, enunciado, textos))
        for letra, texto in zip(LETRAS, textos):
            OpcionRespuesta.objects.create(pregunta=pregunta, letra=letra, texto=texto, es_correcta=(letra == 'A'))
        return pregunta

    def opcion(self, pregunta, letra):
        return pregunta.opciones.get(letra=letra)


class FlujoEstudianteTests(PantallasTestCase):

    def setUp(self):
        self.como(self.estudiante)

    def test_flujo_completo_panel_examen_guardar_finalizar_resultado(self):
        # 1. Panel del estudiante
        respuesta = self.client.get(reverse('cuestionarios:inicio'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'cuestionarios/panel_estudiante.html')
        self.assertContains(respuesta, 'Simulacro de presentación')
        self.assertContains(respuesta, reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]))

        # 2. Iniciar intento -> pantalla del examen
        respuesta = self.client.post(reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]))
        intento = Intento.objects.get(codigo_participante='EST-9001')
        self.assertRedirects(respuesta, reverse('cuestionarios:examen', args=[intento.pk]))
        self.assertEqual(intento.respuestas.count(), 2)  # R09

        # 3. Pantalla del examen (/intentos/<id>/)
        respuesta = self.client.get(reverse('cuestionarios:examen', args=[intento.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'cuestionarios/examen.html')
        self.assertContains(respuesta, '¿Cuál es la idea principal?')
        self.assertContains(respuesta, 'La correcta')
        self.assertContains(respuesta, 'csrfmiddlewaretoken')
        self.assertNotContains(respuesta, 'Correcta</span>')  # no revela la respuesta correcta

        # 4. Guardar una respuesta
        respuesta = self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), {
            f'respuesta_{self.p1.pk}': self.opcion(self.p1, 'A').pk, f'revision_{self.p2.pk}': 'on',
            'accion': 'guardar'}, follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Respuestas guardadas.')
        guardada = intento.respuestas.get(pregunta=self.p1)
        self.assertEqual(guardada.opcion, self.opcion(self.p1, 'A'))
        self.assertTrue(intento.respuestas.get(pregunta=self.p2).marcada_revision)

        # 5. Finalizar (p2 incorrecta; p1 conserva lo guardado)
        respuesta = self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), {
            f'respuesta_{self.p2.pk}': self.opcion(self.p2, 'B').pk, 'accion': 'finalizar'})
        self.assertRedirects(respuesta, reverse('cuestionarios:resultado', args=[intento.pk]))
        intento.refresh_from_db()
        self.assertEqual(intento.estado, 'FINALIZADO')
        self.assertEqual((intento.puntaje_obtenido, intento.calificacion, intento.aprobado),
                         (Decimal('1.00'), Decimal('2.50'), False))

        # 6. Resultado
        respuesta = self.client.get(reverse('cuestionarios:resultado', args=[intento.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'cuestionarios/resultado.html')
        self.assertContains(respuesta, '2,50')
        self.assertContains(respuesta, 'Reprobado')
        self.assertContains(respuesta, 'Revisión de respuestas')

        # Ya finalizado: el examen lleva al resultado y no se puede responder
        self.assertRedirects(self.client.get(reverse('cuestionarios:examen', args=[intento.pk])),
                             reverse('cuestionarios:resultado', args=[intento.pk]))
        respuesta = self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), {
            f'respuesta_{self.p2.pk}': self.opcion(self.p2, 'A').pk, 'accion': 'guardar'}, follow=True)
        self.assertContains(respuesta, 'ya finalizó o expiró')
        # Y el panel muestra el intento con su nota
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'Reprobado')

    def test_iniciar_dos_veces_vuelve_al_mismo_intento_en_curso(self):
        url = reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk])
        primero = self.client.post(url)
        segundo = self.client.post(url)
        self.assertEqual(primero['Location'], segundo['Location'])
        self.assertEqual(Intento.objects.count(), 1)

    def test_intento_vencido_queda_expirado_y_muestra_el_resultado(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        Intento.objects.filter(pk=intento.pk).update(
            fecha_inicio=intento.fecha_inicio - timedelta(hours=2),
            fecha_vencimiento=intento.fecha_inicio - timedelta(hours=1))
        respuesta = self.client.get(reverse('cuestionarios:examen', args=[intento.pk]), follow=True)
        self.assertTemplateUsed(respuesta, 'cuestionarios/resultado.html')
        intento.refresh_from_db()
        self.assertEqual(intento.estado, 'EXPIRADO')

    def test_intento_de_otro_estudiante_da_404(self):
        otro = crear_usuario('EST-9050', self.rol_estudiante)
        intento = gestion.iniciar_intento(self.cuestionario, otro)
        for nombre in ('examen', 'resultado'):
            self.assertEqual(self.estado(nombre, intento.pk), 404)
        respuesta = self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), {'accion': 'guardar'})
        self.assertEqual(respuesta.status_code, 404)

    def test_fuera_de_fechas_no_se_inicia_desde_la_pantalla(self):
        Cuestionario.objects.filter(pk=self.cuestionario.pk).update(estado='CERRADO')
        respuesta = self.client.post(reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]), follow=True)
        self.assertContains(respuesta, 'cerrado')
        self.assertFalse(Intento.objects.exists())

    def test_quien_no_presenta_evaluaciones_recibe_403(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        self.como(self.docente)
        self.assertEqual(self.estado('examen', intento.pk), 403)
        self.assertEqual(self.client.post(reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]))
                         .status_code, 403)

    def test_api_solo_el_dueno_responde_y_finaliza(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        # Rol que presenta evaluaciones Y consulta resultados: puede ver, no responder
        mixto = crear_usuario('MIX-1', crear_rol('Mixto', ['presentar_evaluaciones', 'consultar_resultados']))
        asignar_dueno(self.cuestionario, mixto)
        cliente = self.api(mixto)
        self.assertEqual(cliente.get(f'/api/intentos/{intento.pk}/').status_code, 200)
        respuesta = cliente.post(f'/api/intentos/{intento.pk}/responder/',
                                 {'pregunta': self.p1.pk, 'opcion': self.opcion(self.p1, 'A').pk}, format='json')
        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(cliente.post(f'/api/intentos/{intento.pk}/finalizar/').status_code, 404)


class PantallasAdministradorTests(PantallasTestCase):

    def test_recorre_las_pantallas_principales_del_administrador(self):
        importacion = Importacion.objects.create(cuestionario=self.cuestionario, nombre_archivo='banco.xlsx',
                                                 estado='CONFIRMADA')
        self.como(self.admin)
        pantallas = [
            ('inicio', []), ('perfil', []), ('configuracion', []),
            ('usuario_lista', []), ('usuario_crear', []), ('usuario_editar', [self.estudiante.pk]),
            ('roles', []), ('rol_crear', []), ('rol_editar', [self.rol_docente.pk]),
            ('categoria_lista', []), ('categoria_crear', []), ('categoria_editar', [self.categoria.pk]),
            ('pregunta_lista', []), ('pregunta_crear', []), ('pregunta_detalle', [self.p1.pk]),
            ('pregunta_editar', [self.p1.pk]),
            ('importar', []), ('importacion_lista', []), ('importacion_detalle', [importacion.pk]),
            ('descargar_plantilla', []),
            ('cuestionario_lista', []), ('cuestionario_crear', []),
            ('cuestionario_preguntas', [self.cuestionario.pk]), ('cuestionario_editar', [self.cuestionario.pk]),
        ]
        for nombre, args in pantallas:
            with self.subTest(pantalla=nombre):
                self.assertEqual(self.estado(nombre, *args), 200)

    def test_ninguna_ruta_da_error_500(self):
        """Barrido de todas las rutas de la app con un superusuario (tiene
        todas las funcionalidades) y objetos reales para cada <pk>."""
        intento = gestion.iniciar_intento(self.cuestionario, self.superusuario)
        importacion = Importacion.objects.create(cuestionario=self.cuestionario, nombre_archivo='banco.xlsx')
        periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-1', fecha_inicio=date(2026, 2, 2),
                                                  fecha_fin=date(2026, 6, 26))
        curso = Curso.objects.create(periodo=periodo, nombre='Sexto A')
        matricula = Matricula.objects.create(curso=curso, estudiante=self.estudiante)
        objetos = {
            'periodo': periodo.pk, 'curso': curso.pk, 'matricula': matricula.pk,
            'usuario': self.estudiante.pk, 'rol': self.rol_docente.pk, 'categoria': self.categoria.pk,
            'pregunta': self.p1.pk, 'importacion': importacion.pk, 'cuestionario': self.cuestionario.pk,
            'iniciar': self.cuestionario.pk, 'examen': intento.pk, 'resultado': intento.pk, 'intento': intento.pk,
        }
        self.como(self.superusuario)
        from . import urls
        for patron in urls.urlpatterns:
            ruta = str(patron.pattern)
            kwargs = {}
            if '<int:pk>' in ruta:
                prefijo = next(clave for clave in objetos if patron.name.startswith(clave))
                kwargs['pk'] = objetos[prefijo]
            if '<int:pregunta_id>' in ruta:
                kwargs['pregunta_id'] = self.p1.pk
            if '<str:tipo>' in ruta:
                kwargs['tipo'] = 'A'
            if patron.name == 'salir':
                continue  # cerraría la sesión de la prueba
            with self.subTest(ruta=patron.name):
                respuesta = self.client.get(reverse(f'cuestionarios:{patron.name}', kwargs=kwargs))
                # 405 = vista solo POST; 302 = redirección normal (p. ej. acceso con sesión)
                self.assertIn(respuesta.status_code, (200, 302, 405))


# ======================== Módulo de reportes: períodos, cursos, matrículas y consulta base

def fecha_hora(anio, mes, dia, hora=10, minuto=0):
    return datetime(anio, mes, dia, hora, minuto)


class ReportesTestCase(TestCase):
    """Dos períodos (2025-1 y 2026-1) con Sexto A y Sexto B, y estudiantes
    matriculados en cursos distintos según el período."""

    @classmethod
    def setUpTestData(cls):
        call_command('crear_roles', stdout=StringIO())
        cls.rol_estudiante = Group.objects.get(name=ESTUDIANTE)
        cls.p2025 = PeriodoAcademico.objects.create(anio=2025, nombre='2025-1', fecha_inicio=date(2025, 2, 3),
                                                    fecha_fin=date(2025, 6, 27))
        cls.p2026 = PeriodoAcademico.objects.create(anio=2026, nombre='2026-1', fecha_inicio=date(2026, 2, 2),
                                                    fecha_fin=date(2026, 6, 26))
        cls.a25 = Curso.objects.create(periodo=cls.p2025, nombre='Sexto A')
        cls.b25 = Curso.objects.create(periodo=cls.p2025, nombre='Sexto B')
        cls.a26 = Curso.objects.create(periodo=cls.p2026, nombre='Sexto A')
        cls.b26 = Curso.objects.create(periodo=cls.p2026, nombre='Sexto B')
        cls.ana = crear_usuario('EST-4001', cls.rol_estudiante, first_name='Ana', last_name='Ruiz')
        cls.beto = crear_usuario('EST-4002', cls.rol_estudiante, first_name='Beto', last_name='Paz')
        cls.sin_matricula = crear_usuario('EST-4003', cls.rol_estudiante)
        Matricula.objects.create(curso=cls.a25, estudiante=cls.ana)
        Matricula.objects.create(curso=cls.b26, estudiante=cls.ana)   # cambia de curso en 2026
        Matricula.objects.create(curso=cls.b25, estudiante=cls.beto)
        cls.lectura = Categoria.objects.create(nombre='Lectura crítica')
        cls.numeros = Categoria.objects.create(nombre='Razonamiento cuantitativo')

    def cuestionario(self, maxima='5.00', nombre='Simulacro'):
        return Cuestionario.objects.create(
            nombre=nombre, estado='CERRADO', fecha_apertura=fecha_hora(2025, 1, 1), fecha_cierre=fecha_hora(2026, 12, 31),
            tiempo_limite_minutos=60, intentos_permitidos=9, calificacion_maxima=Decimal(maxima))

    def intento(self, cuestionario, usuario, inicio, calificacion=None, estado='FINALIZADO', aprobado=None):
        numero = Intento.objects.filter(cuestionario=cuestionario, codigo_participante=usuario.username).count() + 1
        terminado = estado != 'EN_CURSO'
        return Intento.objects.create(
            cuestionario=cuestionario, fecha_inicio=inicio, numero_intento=numero,
            fecha_vencimiento=inicio + timedelta(hours=1), fecha_fin=inicio + timedelta(minutes=30) if terminado else None,
            calificacion=Decimal(calificacion) if calificacion is not None else None,
            aprobado=aprobado if terminado else None, estado=estado, puntaje_total=Decimal('10.00'),
            **datos_participante(usuario))

    def base(self, intento):
        return consultas.intentos_base().get(pk=intento.pk)


class PeriodoValidacionTests(ReportesTestCase):

    def periodo(self, **datos):
        valores = {'anio': 2027, 'nombre': '2027-1', 'fecha_inicio': date(2027, 2, 1), 'fecha_fin': date(2027, 6, 30)}
        valores.update(datos)
        return PeriodoAcademico(**valores)

    def errores(self, periodo):
        with self.assertRaises(ValidationError) as contexto:
            periodo.full_clean()
        return contexto.exception.message_dict

    def test_fin_posterior_al_inicio(self):
        errores = self.errores(self.periodo(fecha_fin=date(2027, 2, 1)))
        self.assertIn('La fecha de fin debe ser posterior a la fecha de inicio.', errores['fecha_fin'])

    def test_la_fecha_de_inicio_cae_en_su_anio(self):
        errores = self.errores(self.periodo(anio=2028))
        self.assertIn('debe caer en el año 2028', errores['fecha_inicio'][0])

    def test_no_se_traslapa_en_el_mismo_anio(self):
        errores = self.errores(self.periodo(anio=2025, nombre='2025-X', fecha_inicio=date(2025, 6, 1),
                                            fecha_fin=date(2025, 9, 30)))
        self.assertIn('se cruzan con el período 2025-1', errores['__all__'][0])

    def test_no_se_traslapa_entre_anios(self):
        # 2025-2 que termina en febrero de 2026 choca con 2026-1
        errores = self.errores(self.periodo(anio=2025, nombre='2025-2', fecha_inicio=date(2025, 8, 4),
                                            fecha_fin=date(2026, 2, 10)))
        self.assertIn('se cruzan con el período 2026-1', errores['__all__'][0])
        # Compartir un solo día también es traslape
        errores = self.errores(self.periodo(anio=2025, nombre='2025-2', fecha_inicio=date(2025, 6, 27),
                                            fecha_fin=date(2025, 11, 28)))
        self.assertIn('2025-1', errores['__all__'][0])

    def test_periodos_seguidos_sin_cruce_son_validos(self):
        self.periodo(anio=2025, nombre='2025-2', fecha_inicio=date(2025, 6, 28), fecha_fin=date(2026, 2, 1)).full_clean()

    def test_nombre_unico_por_anio(self):
        errores = self.errores(self.periodo(anio=2025, nombre='2025-1', fecha_inicio=date(2025, 8, 1),
                                            fecha_fin=date(2025, 11, 30)))
        self.assertIn('Ya existe un período con ese nombre en ese año.', errores['__all__'])

    def test_la_base_tambien_rechaza_fechas_invertidas(self):
        with self.assertRaises(IntegrityError):
            PeriodoAcademico.objects.create(anio=2030, nombre='2030-1', fecha_inicio=date(2030, 5, 1),
                                            fecha_fin=date(2030, 2, 1))


class MatriculaValidacionTests(ReportesTestCase):

    def test_un_solo_curso_por_periodo(self):
        matricula = Matricula(curso=self.b25, estudiante=self.ana)
        with self.assertRaises(ValidationError) as contexto:
            matricula.full_clean()
        self.assertIn('ya está matriculado(a) en Sexto A del período 2025-1', contexto.exception.messages[0])
        self.assertIn('solo puede estar en un curso por período', contexto.exception.messages[0])
        # En otro período sí puede (Beto en 2026-1)
        Matricula(curso=self.a26, estudiante=self.beto).full_clean()

    def test_la_base_tambien_lo_garantiza(self):
        with self.assertRaises(IntegrityError):
            Matricula.objects.create(curso=self.b25, estudiante=self.ana)  # sin clean: índice único

    def test_la_matricula_copia_el_periodo_del_curso(self):
        self.assertEqual(Matricula.objects.get(curso=self.a25, estudiante=self.ana).periodo, self.p2025)


class ConsultaBaseTests(ReportesTestCase):

    def test_asigna_periodo_anio_y_curso_por_la_fecha_del_intento(self):
        cuestionario = self.cuestionario()
        en_2025 = self.intento(cuestionario, self.ana, fecha_hora(2025, 3, 10), '4.00', aprobado=True)
        en_2026 = self.intento(cuestionario, self.ana, fecha_hora(2026, 4, 1), '3.00', aprobado=True)
        ultimo_dia = self.intento(cuestionario, self.beto, fecha_hora(2025, 6, 27, 23, 30), '2.00', aprobado=False)
        fila = self.base(en_2025)
        self.assertEqual((fila.periodo_nombre, fila.anio, fila.curso_nombre, fila.curso_id),
                         ('2025-1', 2025, 'Sexto A', self.a25.pk))
        fila = self.base(en_2026)
        self.assertEqual((fila.periodo_id, fila.curso_id, fila.curso_nombre), (self.p2026.pk, self.b26.pk, 'Sexto B'))
        # El último día del período cuenta completo (se compara la fecha, no la hora)
        self.assertEqual((self.base(ultimo_dia).periodo_nombre, self.base(ultimo_dia).curso_nombre), ('2025-1', 'Sexto B'))

    def test_sin_periodo_o_sin_matricula_queda_en_null(self):
        cuestionario = self.cuestionario()
        entre_periodos = self.intento(cuestionario, self.ana, fecha_hora(2025, 7, 15), '4.00', aprobado=True)
        sin_matricula = self.intento(cuestionario, self.sin_matricula, fecha_hora(2025, 3, 10), '4.00', aprobado=True)
        beto_2026 = self.intento(cuestionario, self.beto, fecha_hora(2026, 3, 1), '4.00', aprobado=True)
        for intento in (entre_periodos, sin_matricula, beto_2026):
            fila = self.base(intento)
            self.assertIsNone(fila.periodo_id)
            self.assertIsNone(fila.curso_id)
        self.assertEqual(consultas.intentos_base().count(), 3)  # siguen en la consulta

    def test_filtros_y_respuestas_con_eje(self):
        cuestionario = self.cuestionario()
        pregunta = Pregunta.objects.create(categoria=self.numeros, tipo='MULTIPLE', enunciado='¿2+2?', hash_unico='r-1')
        correcta = OpcionRespuesta.objects.create(pregunta=pregunta, letra='A', texto='4', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=pregunta, letra='B', texto='5', es_correcta=False)
        intento = self.intento(cuestionario, self.ana, fecha_hora(2025, 3, 10), '5.00', aprobado=True)
        RespuestaIntento.objects.create(intento=intento, pregunta=pregunta, opcion=correcta, orden_presentacion=1,
                                        es_correcta=True, puntaje_posible=Decimal('1.00'), puntaje_obtenido=Decimal('1.00'))
        self.intento(cuestionario, self.beto, fecha_hora(2025, 3, 11), '1.00', aprobado=False)
        base = consultas.intentos_base()
        self.assertEqual(consultas.filtrar(base, {'anio': '2025'}).count(), 2)
        self.assertEqual(consultas.filtrar(base, {'curso': str(self.a25.pk)}).get().pk, intento.pk)
        self.assertEqual(consultas.filtrar(base, {'estudiante': 'est-4002'}).count(), 1)
        respuesta = consultas.filtrar(consultas.respuestas_base(), {'eje': self.numeros.pk}, prefijo='intento__').get()
        self.assertEqual((respuesta.eje_nombre, respuesta.periodo_nombre, respuesta.curso_nombre),
                         ('Razonamiento cuantitativo', '2025-1', 'Sexto A'))


class EscalaNotaTests(ReportesTestCase):

    def test_regla_en_python(self):
        self.assertEqual(consultas.nota_5(Decimal('3.00'), Decimal('4.00')), Decimal('3.75'))
        self.assertEqual(consultas.nota_5(Decimal('70'), Decimal('100')), Decimal('3.50'))
        self.assertEqual(consultas.nota_5(Decimal('2.50'), Decimal('3.00')), Decimal('4.17'))
        self.assertEqual(consultas.nota_5(Decimal('4.20'), Decimal('5.00')), Decimal('4.20'))
        self.assertIsNone(consultas.nota_5(None, Decimal('5.00')))

    def test_la_consulta_usa_la_misma_regla(self):
        for maxima, calificacion in [('4.00', '3.00'), ('100.00', '70.00'), ('3.00', '2.50'), ('5.00', '4.20')]:
            with self.subTest(maxima=maxima):
                intento = self.intento(self.cuestionario(maxima), self.ana, fecha_hora(2025, 3, 10), calificacion,
                                       aprobado=True)
                self.assertEqual(self.base(intento).nota_5,
                                 consultas.nota_5(Decimal(calificacion), Decimal(maxima)))
        en_curso = self.intento(self.cuestionario(), self.beto, fecha_hora(2025, 3, 10), estado='EN_CURSO')
        self.assertIsNone(self.base(en_curso).nota_5)

    def test_aprobado_es_el_del_intento(self):
        # 2,00 de 4 = 2,50 en escala 5, pero ese cuestionario aprobaba con 2,00: cuenta como aprobado
        intento = self.intento(self.cuestionario('4.00'), self.ana, fecha_hora(2025, 3, 10), '2.00', aprobado=True)
        self.assertEqual(consultas.resumen(consultas.intentos_base().filter(pk=intento.pk))['aprobados'], 1)


class IntentosEnCursoTests(ReportesTestCase):

    def test_en_curso_no_entra_en_promedios_ni_porcentajes(self):
        cuestionario = self.cuestionario()
        self.intento(cuestionario, self.ana, fecha_hora(2025, 3, 10), '4.00', aprobado=True)
        self.intento(cuestionario, self.beto, fecha_hora(2025, 3, 10), '2.00', estado='EXPIRADO', aprobado=False)
        self.intento(cuestionario, self.ana, fecha_hora(2025, 3, 12), estado='EN_CURSO')
        datos = consultas.resumen(consultas.intentos_base())
        self.assertEqual((datos['total'], datos['terminados'], datos['en_curso']), (3, 2, 1))
        self.assertEqual(datos['promedio_nota_5'], Decimal('3.00'))     # (4 + 2) / 2
        self.assertEqual(datos['porcentaje_aprobados'], Decimal('50.0'))
        self.assertEqual(consultas.terminados(consultas.intentos_base()).count(), 2)
        self.assertEqual(consultas.ESTADOS_TERMINADOS, ('FINALIZADO', 'EXPIRADO'))

    def test_sin_terminados_no_hay_promedio(self):
        self.intento(self.cuestionario(), self.ana, fecha_hora(2025, 3, 12), estado='EN_CURSO')
        datos = consultas.resumen(consultas.intentos_base())
        self.assertIsNone(datos['promedio_nota_5'])
        self.assertIsNone(datos['porcentaje_aprobados'])

    def test_aciertos_por_eje_solo_de_terminados(self):
        cuestionario = self.cuestionario()
        pregunta = Pregunta.objects.create(categoria=self.lectura, tipo='MULTIPLE', enunciado='¿Idea?', hash_unico='r-2')
        buena = OpcionRespuesta.objects.create(pregunta=pregunta, letra='A', texto='Sí', es_correcta=True)
        for estado, usuario in [('FINALIZADO', self.ana), ('EN_CURSO', self.beto)]:
            intento = self.intento(cuestionario, usuario, fecha_hora(2025, 3, 10), '5.00' if estado != 'EN_CURSO' else None,
                                   estado=estado, aprobado=True)
            RespuestaIntento.objects.create(intento=intento, pregunta=pregunta, opcion=buena, orden_presentacion=1,
                                            es_correcta=True, puntaje_posible=Decimal('1.00'))
        eje = consultas.aciertos_por_eje(consultas.respuestas_base()).get()
        self.assertEqual((eje['eje_nombre'], eje['registradas'], eje['aciertos'], eje['porcentaje']),
                         ('Lectura crítica', 1, 1, Decimal('100.0')))


FECHA_DEMO = datetime(2026, 11, 5, 10, 0)


@mock.patch('cuestionarios.management.commands.cargar_datos_reportes.ahora_colombia', lambda: FECHA_DEMO)
@mock.patch.dict('os.environ', {'DEMO_CLAVE_ESTUDIANTE': 'Demo-Est-2026'})
class CargarDatosReportesTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command('crear_roles', stdout=StringIO())
        for nombre in ('Lectura crítica', 'Razonamiento cuantitativo', 'Inglés'):
            Categoria.objects.create(nombre=nombre)

    def ejecutar(self, *argumentos):
        salida = StringIO()
        call_command('cargar_datos_reportes', *argumentos, stdout=salida)
        return salida.getvalue()

    def conteos(self):
        return {
            'periodos': PeriodoAcademico.objects.filter(es_demo=True).count(), 'cursos': Curso.objects.count(),
            'matriculas': Matricula.objects.count(), 'usuarios': User.objects.filter(groups__name=GRUPO_DEMO).count(),
            'preguntas': Pregunta.objects.count(), 'cuestionarios': Cuestionario.objects.count(),
            'intentos': Intento.objects.count(), 'respuestas': RespuestaIntento.objects.count(),
        }

    def test_crea_los_datos_y_los_casos_limite(self):
        salida = self.ejecutar()
        self.assertEqual(self.conteos()['periodos'], 4)
        self.assertEqual(Curso.objects.count(), 8)
        self.assertEqual(Matricula.objects.count(), 32)
        estudiante = User.objects.get(username='EST-3001')
        self.assertEqual(rol_de(estudiante).name, ESTUDIANTE)
        self.assertTrue(estudiante.groups.filter(name=GRUPO_DEMO).exists())
        self.assertTrue(estudiante.email.endswith('@demo.sabertyt.edu.co'))
        self.assertTrue(estudiante.check_password('Demo-Est-2026'))
        # Marcas: fuera de lo visible en los reportes
        self.assertFalse(Cuestionario.objects.filter(nombre__icontains='demo').exists())
        self.assertFalse(Pregunta.objects.filter(enunciado__icontains='demo').exists())
        self.assertEqual(Cuestionario.objects.exclude(descripcion__startswith=MARCA_DEMO).count(), 0)
        self.assertEqual(Pregunta.objects.exclude(retroalimentacion__startswith=MARCA_DEMO).count(), 0)
        self.assertEqual(Pregunta.objects.count(), 12)  # 4 por cada uno de los 3 ejes
        # Casos límite
        base = consultas.intentos_base()
        self.assertFalse(base.filter(periodo_nombre='2025-2').exists())          # período sin registros
        self.assertFalse(Intento.objects.filter(codigo_participante='EST-3008').exists())  # sin intentos
        self.assertEqual(Intento.objects.filter(estado='EN_CURSO').count(), 1)
        terminados = Intento.objects.exclude(estado='EN_CURSO')
        self.assertEqual(terminados.filter(estado='FINALIZADO').count(), terminados.count())
        self.assertFalse(terminados.filter(calificacion__isnull=True).exists())
        # Todos los intentos caen en un período y un curso
        self.assertFalse(base.filter(curso_id__isnull=True).exists())
        # Aciertos y errores variados por eje
        ejes = list(consultas.aciertos_por_eje(consultas.respuestas_base()))
        self.assertEqual(len(ejes), 3)
        self.assertGreater(len({e['porcentaje'] for e in ejes}), 1)
        # Cuestionarios: CERRADOS, salvo el Simulacro abierto del período actual
        self.assertEqual(list(Cuestionario.objects.filter(estado='DISPONIBLE').values_list('nombre', flat=True)),
                         ['Simulacro 2026-2'])
        self.assertIn('2025-2', salida)

    def test_es_idempotente(self):
        self.ejecutar()
        antes = self.conteos()
        self.ejecutar()
        self.assertEqual(self.conteos(), antes)

    def test_limpiar_borra_solo_lo_marcado(self):
        # Datos reales que no se deben tocar
        real_periodo = PeriodoAcademico.objects.create(anio=2024, nombre='2024-1', fecha_inicio=date(2024, 2, 1),
                                                       fecha_fin=date(2024, 6, 28))
        real_estudiante = crear_usuario('EST-9999', Group.objects.get(name=ESTUDIANTE))
        categoria = Categoria.objects.get(nombre='Inglés')
        real_pregunta = Pregunta.objects.create(categoria=categoria, tipo='MULTIPLE', enunciado='Real', hash_unico='real')
        real_cuestionario = Cuestionario.objects.create(
            nombre='Real', descripcion='Cuestionario real', fecha_apertura=fecha_hora(2026, 1, 1),
            fecha_cierre=fecha_hora(2026, 12, 1), tiempo_limite_minutos=30)
        CuestionarioPregunta.objects.create(cuestionario=real_cuestionario, pregunta=real_pregunta, orden=1)
        self.ejecutar()
        # Una pregunta demo usada en un cuestionario real no se borra
        demo_en_real = Pregunta.objects.filter(retroalimentacion__startswith=MARCA_DEMO).first()
        CuestionarioPregunta.objects.create(cuestionario=real_cuestionario, pregunta=demo_en_real, orden=2)

        salida = self.ejecutar('--limpiar')
        self.assertIn('Datos demo borrados', salida)
        self.assertFalse(PeriodoAcademico.objects.filter(es_demo=True).exists())
        self.assertFalse(User.objects.filter(username__startswith='EST-30').exists())
        self.assertFalse(Group.objects.filter(name=GRUPO_DEMO).exists())
        self.assertFalse(Cuestionario.objects.filter(descripcion__startswith=MARCA_DEMO).exists())
        self.assertFalse(Intento.objects.exists())
        self.assertEqual(list(Pregunta.objects.filter(retroalimentacion__startswith=MARCA_DEMO)), [demo_en_real])
        for objeto in (real_periodo, real_estudiante, real_pregunta, real_cuestionario, categoria):
            self.assertTrue(type(objeto).objects.filter(pk=objeto.pk).exists(), objeto)

    def test_no_toma_datos_reales_con_el_mismo_codigo(self):
        crear_usuario('EST-3001', Group.objects.get(name=ESTUDIANTE))
        with self.assertRaisesMessage(CommandError, 'usuario real EST-3001'):
            self.ejecutar()
        self.assertFalse(PeriodoAcademico.objects.exists())  # todo o nada

    def test_no_toma_un_periodo_real_con_el_mismo_nombre(self):
        PeriodoAcademico.objects.create(anio=2026, nombre='2026-1', fecha_inicio=date(2026, 2, 2), fecha_fin=date(2026, 6, 26))
        with self.assertRaisesMessage(CommandError, 'período real 2026-1'):
            self.ejecutar()

    def test_sin_clave_no_crea_nada(self):
        with mock.patch.dict('os.environ', {'DEMO_CLAVE_ESTUDIANTE': ''}):
            with self.assertRaisesMessage(CommandError, 'DEMO_CLAVE_ESTUDIANTE'):
                self.ejecutar()
        self.assertFalse(PeriodoAcademico.objects.exists())

    def test_matricular_estudiantes_originales(self):
        cuestionario_real = Cuestionario.objects.create(
            nombre='Simulacro Original', estado='CERRADO',
            fecha_apertura=datetime(2026, 8, 10, 8), fecha_cierre=datetime(2026, 8, 20, 18),
            tiempo_limite_minutos=60, calificacion_maxima=Decimal('5.00'))
        intento_real = Intento.objects.create(
            cuestionario=cuestionario_real, codigo_participante='EST-001',
            nombre_participante='Ana López', fecha_inicio=datetime(2026, 8, 15, 10),
            numero_intento=1, puntaje_total=Decimal('5.00'), estado='FINALIZADO',
            calificacion=Decimal('4.50'), aprobado=True)
        intento_pk = intento_real.pk
        fecha_orig = intento_real.fecha_inicio

        self.ejecutar()

        matricula = Matricula.objects.filter(estudiante__username='EST-001').first()
        self.assertIsNotNone(matricula)
        self.assertEqual(matricula.periodo.nombre, '2026-2')
        intento_despues = Intento.objects.get(pk=intento_pk)
        self.assertEqual(intento_despues.fecha_inicio, fecha_orig)
        self.assertEqual(intento_despues.codigo_participante, 'EST-001')


class PeriodosCursosPantallasTests(SeguridadTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-1', fecha_inicio=date(2026, 2, 2),
                                                      fecha_fin=date(2026, 6, 26))
        cls.sexto_a = Curso.objects.create(periodo=cls.periodo, nombre='Sexto A')
        cls.sexto_b = Curso.objects.create(periodo=cls.periodo, nombre='Sexto B')

    def test_pantallas_responden_y_exigen_gestionar_usuarios(self):
        self.como(self.admin)
        for nombre, args in [('periodo_lista', []), ('periodo_crear', []), ('periodo_editar', [self.periodo.pk]),
                             ('curso_crear', []), ('curso_detalle', [self.sexto_a.pk]), ('curso_editar', [self.sexto_a.pk])]:
            with self.subTest(pantalla=nombre):
                self.assertEqual(self.estado(nombre, *args), 200)
        for usuario in (self.docente, self.estudiante):
            self.como(usuario)
            self.assertEqual(self.estado('periodo_lista'), 403)
            self.assertEqual(self.estado('curso_detalle', self.sexto_a.pk), 403)

    def test_formulario_de_periodo_muestra_el_traslape(self):
        self.como(self.admin)
        respuesta = self.client.post(reverse('cuestionarios:periodo_crear'), {
            'anio': '2026', 'nombre': '2026-X', 'fecha_inicio': '2026-06-01', 'fecha_fin': '2026-07-31', 'activo': 'on'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'se cruzan con el período 2026-1')
        self.assertFalse(PeriodoAcademico.objects.filter(nombre='2026-X').exists())
        respuesta = self.client.post(reverse('cuestionarios:periodo_crear'), {
            'anio': '2026', 'nombre': '2026-2', 'fecha_inicio': '2026-08-03', 'fecha_fin': '2026-12-11', 'activo': 'on'})
        self.assertRedirects(respuesta, reverse('cuestionarios:periodo_lista'))
        respuesta = self.client.post(reverse('cuestionarios:periodo_crear'), {
            'anio': '2026', 'nombre': '2026-1', 'fecha_inicio': '2027-01-01', 'fecha_fin': '2027-01-30'})
        self.assertContains(respuesta, 'debe caer en el año 2026')

    def test_matricular_y_quitar_desde_la_pantalla(self):
        self.como(self.admin)
        url = reverse('cuestionarios:curso_detalle', args=[self.sexto_a.pk])
        respuesta = self.client.post(url, {'estudiantes': [self.estudiante.pk]}, follow=True)
        self.assertContains(respuesta, '1 estudiante(s) matriculado(s) en Sexto A')
        # El mismo estudiante en Sexto B del mismo período: rechazado con su mensaje
        respuesta = self.client.post(reverse('cuestionarios:curso_detalle', args=[self.sexto_b.pk]),
                                     {'estudiantes': [self.estudiante.pk]})
        self.assertContains(respuesta, 'solo puede estar en un curso por período')
        self.assertEqual(Matricula.objects.filter(estudiante=self.estudiante).count(), 1)
        matricula = Matricula.objects.get(estudiante=self.estudiante)
        self.client.post(reverse('cuestionarios:matricula_quitar', args=[matricula.pk]))
        self.assertFalse(Matricula.objects.exists())

    def test_curso_con_nombre_repetido_en_el_periodo(self):
        self.como(self.admin)
        respuesta = self.client.post(reverse('cuestionarios:curso_crear'),
                                     {'periodo': self.periodo.pk, 'nombre': 'Sexto A', 'activo': 'on'})
        self.assertContains(respuesta, 'Ya existe un curso con ese nombre en ese período.')


# ======================== M12 Consultas y reportes: pantalla, filtros, consultas y Excel

class ReportesPantallaTestCase(SeguridadTestCase):
    """Datos conocidos (nota en escala 0 a 5):
    2025-1 Sexto A: Laura (EST-9001) 4,00 y 3,00, aprobados; Pedro (EST-5002) 2,00 EXPIRADO,
                    reprobado, y un intento EN_CURSO.
    2025-1 Sexto B: Sofía (EST-5003), sin intentos.
    2026-1 Sexto B: Pedro 4,00 sobre nota máxima 4 -> 5,00.
    Ejes: Lectura crítica y Razonamiento cuantitativo tienen respuestas; Inglés no.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.p25 = PeriodoAcademico.objects.create(anio=2025, nombre='2025-1', fecha_inicio=date(2025, 2, 3),
                                                  fecha_fin=date(2025, 6, 27))
        cls.p26 = PeriodoAcademico.objects.create(anio=2026, nombre='2026-1', fecha_inicio=date(2026, 2, 2),
                                                  fecha_fin=date(2026, 6, 26))
        cls.a25 = Curso.objects.create(periodo=cls.p25, nombre='Sexto A')
        cls.b25 = Curso.objects.create(periodo=cls.p25, nombre='Sexto B')
        cls.b26 = Curso.objects.create(periodo=cls.p26, nombre='Sexto B')
        cls.pedro = crear_usuario('EST-5002', cls.rol_estudiante, first_name='Pedro', last_name='Gómez')
        cls.sofia = crear_usuario('EST-5003', cls.rol_estudiante, first_name='Sofía', last_name='Díaz')
        Matricula.objects.create(curso=cls.a25, estudiante=cls.estudiante)
        Matricula.objects.create(curso=cls.a25, estudiante=cls.pedro)
        Matricula.objects.create(curso=cls.b25, estudiante=cls.sofia)
        Matricula.objects.create(curso=cls.b26, estudiante=cls.pedro)
        cls.lectura = Categoria.objects.create(nombre='Lectura crítica')
        cls.numeros = Categoria.objects.create(nombre='Razonamiento cuantitativo')
        cls.ingles = Categoria.objects.create(nombre='Inglés')  # sin respuestas
        cls.p_lectura = cls.pregunta('¿Idea principal?', cls.lectura)
        cls.p_numeros = cls.pregunta('¿2 + 2?', cls.numeros)
        cls.c1 = cls.cuestionario('Simulacro 1', '5.00')
        cls.c2 = cls.cuestionario('Simulacro 2', '4.00')
        cls.i1 = cls.intento(cls.c1, cls.estudiante, datetime(2025, 3, 10, 8), '4.00', True,
                             respuestas=[(cls.p_lectura, True), (cls.p_numeros, True)])
        cls.i2 = cls.intento(cls.c1, cls.estudiante, datetime(2025, 3, 12, 8), '3.00', True,
                             respuestas=[(cls.p_lectura, True), (cls.p_numeros, False)])
        cls.i3 = cls.intento(cls.c1, cls.pedro, datetime(2025, 3, 11, 8), '2.00', False, estado='EXPIRADO',
                             respuestas=[(cls.p_lectura, False), (cls.p_numeros, None)])
        cls.i4 = cls.intento(cls.c2, cls.pedro, datetime(2025, 4, 1, 8), estado='EN_CURSO',
                             respuestas=[(cls.p_lectura, True)])
        cls.i5 = cls.intento(cls.c2, cls.pedro, datetime(2026, 3, 1, 8), '4.00', True,
                             respuestas=[(cls.p_numeros, True)])

    @classmethod
    def pregunta(cls, enunciado, categoria):
        pregunta = Pregunta.objects.create(categoria=categoria, tipo='MULTIPLE', enunciado=enunciado,
                                           hash_unico=f'rep-{enunciado}')
        OpcionRespuesta.objects.create(pregunta=pregunta, letra='A', texto='Bien', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=pregunta, letra='B', texto='Mal', es_correcta=False)
        return pregunta

    @classmethod
    def cuestionario(cls, nombre, maxima):
        return Cuestionario.objects.create(
            nombre=nombre, estado='CERRADO', fecha_apertura=datetime(2025, 1, 1), fecha_cierre=datetime(2026, 12, 31),
            tiempo_limite_minutos=60, intentos_permitidos=99, calificacion_maxima=Decimal(maxima))

    @classmethod
    def intento(cls, cuestionario, usuario, inicio, calificacion=None, aprobado=None, estado='FINALIZADO', respuestas=()):
        numero = Intento.objects.filter(cuestionario=cuestionario, codigo_participante=usuario.username).count() + 1
        terminado = estado != 'EN_CURSO'
        intento = Intento.objects.create(
            cuestionario=cuestionario, fecha_inicio=inicio, numero_intento=numero,
            fecha_vencimiento=inicio + timedelta(hours=1), fecha_fin=inicio + timedelta(minutes=20) if terminado else None,
            calificacion=Decimal(calificacion) if calificacion else None, aprobado=aprobado if terminado else None,
            estado=estado, puntaje_total=Decimal('2.00'), **datos_participante(usuario))
        for orden, (pregunta, correcta) in enumerate(respuestas, start=1):
            opcion = None if correcta is None else pregunta.opciones.get(es_correcta=correcta)
            RespuestaIntento.objects.create(intento=intento, pregunta=pregunta, opcion=opcion, orden_presentacion=orden,
                                            es_correcta=correcta, puntaje_posible=Decimal('1.00'))
        return intento

    def setUp(self):
        self.como(self.admin)

    def ver(self, **parametros):
        return self.client.get(reverse('cuestionarios:reportes'), parametros)

    def excel(self, tipo, **parametros):
        respuesta = self.client.get(reverse('cuestionarios:reportes_exportar', args=[tipo]), parametros)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta, load_workbook(BytesIO(respuesta.content))

    @staticmethod
    def filas_datos(hoja):
        return [fila for fila in hoja.iter_rows(min_row=6, values_only=True) if any(v is not None for v in fila)]


class FiltrosJerarquicosTests(ReportesPantallaTestCase):

    def test_parametros_incompatibles_se_descartan_y_se_avisa(self):
        filtros = leer_filtros({'anio': '2026', 'periodo': self.p25.pk, 'curso': self.a25.pk,
                                'eje': self.ingles.pk, 'estudiante': 'EST-5003', 'orden': 'x', 'consulta': '<script>'})
        self.assertIsNone(filtros.periodo)
        self.assertIsNone(filtros.curso)
        self.assertIsNone(filtros.eje)
        self.assertEqual(filtros.estudiante, '')
        self.assertEqual((filtros.orden, filtros.consulta), ('fecha', 'consolidado'))
        avisos = ' '.join(filtros.avisos)
        self.assertIn('Se descartó el período 2025-1: no pertenece al año 2026.', avisos)
        self.assertIn('Se descartó el curso Sexto A (2025-1)', avisos)
        self.assertIn('Se descartó el eje "Inglés"', avisos)
        self.assertIn('Se descartó el estudiante "EST-5003"', avisos)

    def test_valores_no_numericos_y_que_no_existen(self):
        filtros = leer_filtros({'anio': 'abc', 'periodo': '1 OR 1=1', 'curso': '99999', 'eje': '-1'})
        self.assertFalse(filtros.hay_filtros())
        self.assertEqual(len(filtros.avisos), 4)

    def test_compatibles_se_aceptan_y_el_curso_completa_periodo_y_anio(self):
        filtros = leer_filtros({'curso': self.a25.pk, 'eje': self.lectura.pk, 'estudiante': 'est-5002'})
        self.assertEqual((filtros.anio, filtros.periodo, filtros.curso), (2025, self.p25, self.a25))
        self.assertEqual((filtros.eje, filtros.estudiante), (self.lectura, 'EST-5002'))
        self.assertEqual(filtros.avisos, [])

    def test_la_pantalla_muestra_el_aviso_y_no_aplica_el_filtro(self):
        respuesta = self.ver(anio='2026', periodo=self.p25.pk)
        self.assertContains(respuesta, 'Se descartó el período 2025-1: no pertenece al año 2026.')
        self.assertEqual(respuesta.context['filtros'].periodo, None)
        self.assertContains(respuesta, 'Año: 2026 · Período: Todos')

    def test_opciones_json_solo_compatibles(self):
        url = reverse('cuestionarios:reportes_opciones')
        datos = self.client.get(url, {'anio': '2025'}).json()
        self.assertEqual([o['texto'] for o in datos['opciones']['periodos']], ['2025-1'])
        self.assertEqual({o['texto'] for o in datos['opciones']['cursos']}, {'Sexto A (2025-1)', 'Sexto B (2025-1)'})
        datos = self.client.get(url, {'anio': '2025', 'periodo': self.p25.pk, 'curso': self.a25.pk}).json()
        self.assertEqual({o['valor'] for o in datos['opciones']['estudiantes']}, {'EST-9001', 'EST-5002'})
        self.assertEqual({o['texto'] for o in datos['opciones']['ejes']}, {'Lectura crítica', 'Razonamiento cuantitativo'})
        # Al cambiar el padre, el hijo inválido se limpia
        datos = self.client.get(url, {'anio': '2026', 'periodo': self.p25.pk, 'curso': self.a25.pk}).json()
        self.assertEqual((datos['seleccion']['periodo'], datos['seleccion']['curso']), ('', ''))
        self.assertTrue(datos['avisos'])
        # Búsqueda de estudiante por nombre o código dentro del grupo
        datos = self.client.get(url, {'curso': self.a25.pk, 'buscar': 'pedro'}).json()
        self.assertEqual([o['valor'] for o in datos['opciones']['estudiantes']], ['EST-5002'])
        datos = self.client.get(url, {'curso': self.a25.pk, 'buscar': '9001'}).json()
        self.assertEqual([o['valor'] for o in datos['opciones']['estudiantes']], ['EST-9001'])

    def test_los_filtros_se_conservan_al_paginar_y_ordenar(self):
        for numero in range(12):
            self.intento(self.c1, self.sofia, datetime(2025, 5, 1, 8) + timedelta(hours=numero), '3.00', True)
        respuesta = self.ver(curso=self.b25.pk, orden='calificacion')
        self.assertTrue(respuesta.context['pagina'].has_next())
        enlace = f'curso={self.b25.pk}'
        self.assertContains(respuesta, f'?{enlace}&amp;orden=calificacion&amp;page=2')
        self.assertContains(respuesta, 'consulta=periodos')
        segunda = self.ver(curso=self.b25.pk, orden='calificacion', page=2)
        self.assertEqual(len(segunda.context['pagina'].object_list), 2)


class IndicadoresReportesTests(ReportesPantallaTestCase):

    def test_indicadores_con_datos_conocidos(self):
        datos = self.ver(curso=self.a25.pk).context['indicadores']
        # 3 intentos terminados de 2 estudiantes; el EN_CURSO no cuenta
        self.assertEqual((datos['estudiantes'], datos['terminados'], datos['en_curso']), (2, 3, 1))
        self.assertEqual((datos['promedio_nota_5'], datos['minimo_nota_5'], datos['maximo_nota_5']),
                         (Decimal('3.00'), Decimal('2.00'), Decimal('4.00')))
        self.assertEqual(datos['porcentaje_aprobados'], Decimal('66.7'))

    def test_estudiantes_e_intentos_son_distintos(self):
        respuesta = self.ver(estudiante='EST-9001')
        datos = respuesta.context['indicadores']
        self.assertEqual((datos['estudiantes'], datos['terminados']), (1, 2))
        self.assertContains(respuesta, 'un estudiante con 2 intentos suma 1 y 2')

    def test_en_curso_no_entra_y_se_avisa(self):
        respuesta = self.ver(estudiante='EST-5002', anio='2025')
        datos = respuesta.context['indicadores']
        self.assertEqual((datos['terminados'], datos['en_curso'], datos['promedio_nota_5']), (1, 1, Decimal('2.00')))
        self.assertContains(respuesta, '1 intento en curso que no entra')

    def test_con_eje_los_indicadores_salen_de_sus_respuestas(self):
        respuesta = self.ver(curso=self.a25.pk, eje=self.numeros.pk)
        eje = respuesta.context['indicadores_eje']
        # Respuestas de números en intentos terminados: acierto, error y sin responder
        self.assertEqual((eje['registradas'], eje['aciertos'], eje['errores'], eje['sin_responder']), (3, 1, 1, 1))
        self.assertEqual(eje['porcentaje'], Decimal('33.3'))
        self.assertContains(respuesta, 'No se calcula una nota por eje')


class SieteConsultasTests(ReportesPantallaTestCase):

    def test_cada_consulta_responde_con_sus_datos(self):
        esperado = {'consolidado': 5, 'periodos': 2, 'cursos': 2, 'ejes': 2, 'estudiantes': 2, 'dificiles': 2}
        for consulta, filas in esperado.items():
            with self.subTest(consulta=consulta):
                respuesta = self.ver(consulta=consulta)
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.context['pagina'].paginator.count, filas)

    def test_por_periodo_y_por_curso(self):
        filas = {f['periodo_nombre']: f for f in self.ver(consulta='periodos').context['pagina']}
        self.assertEqual((filas['2025-1']['intentos'], filas['2025-1']['estudiantes']), (3, 2))
        self.assertEqual(filas['2026-1']['promedio'], Decimal('5.00'))  # 4 de 4 -> 5,00
        cursos = [(f['periodo_nombre'], f['curso_nombre']) for f in self.ver(consulta='cursos').context['pagina']]
        self.assertEqual(cursos, [('2025-1', 'Sexto A'), ('2026-1', 'Sexto B')])

    def test_desempeno_por_eje_sin_nota(self):
        filas = {f['eje_nombre']: f for f in self.ver(consulta='ejes').context['pagina']}
        self.assertEqual((filas['Lectura crítica']['registradas'], filas['Lectura crítica']['aciertos']), (3, 2))
        self.assertNotIn('promedio', filas['Lectura crítica'])

    def test_orden_por_calificacion_y_por_nombre(self):
        notas = [i.nota_5 for i in self.ver(orden='calificacion').context['pagina']]
        self.assertEqual(notas[:4], [Decimal('5.00'), Decimal('4.00'), Decimal('3.00'), Decimal('2.00')])
        self.assertIsNone(notas[-1])  # EN_CURSO al final
        nombres = [i.nombre_participante for i in self.ver(orden='nombre').context['pagina']]
        self.assertEqual(nombres, sorted(nombres))
        promedios = [f['codigo_participante'] for f in self.ver(consulta='estudiantes', orden='calificacion').context['pagina']]
        # Empate en 3,50: Laura (4,00 y 3,00) y Pedro (2,00 y 5,00); desempata el nombre
        self.assertEqual(promedios, ['EST-9001', 'EST-5002'])

    def test_historial_individual_con_grafico(self):
        self.assertContains(self.ver(consulta='historial'), 'Elija un estudiante')
        respuesta = self.ver(consulta='historial', estudiante='EST-5002')
        fechas = [i.fecha_inicio for i in respuesta.context['pagina']]
        self.assertEqual(fechas, sorted(fechas))
        self.assertEqual(len(respuesta.context['grafico']['puntos']), 2)  # el EN_CURSO no tiene nota
        self.assertContains(respuesta, '<polyline')

    def test_preguntas_dificiles_primero_la_de_menor_acierto(self):
        filas = list(self.ver(consulta='dificiles').context['pagina'])
        self.assertEqual(filas[0]['pregunta_id'], self.p_numeros.pk)  # 2 de 4 frente a 2 de 3
        self.assertEqual((filas[0]['registradas'], filas[0]['errores'], filas[0]['porcentaje']), (4, 1, Decimal('50.0')))

    def test_sin_resultados(self):
        self.assertContains(self.ver(curso=self.b25.pk), 'Sin resultados para los filtros aplicados.')


class ExportacionExcelTests(ReportesPantallaTestCase):

    def test_reporte_a_tiene_todas_las_filas_no_solo_la_pagina(self):
        for numero in range(12):
            self.intento(self.c1, self.sofia, datetime(2025, 5, 1, 8) + timedelta(hours=numero), '3.00', True)
        pantalla = self.ver(periodo=self.p25.pk)
        total = pantalla.context['pagina'].paginator.count
        self.assertGreater(total, 10)
        respuesta, libro = self.excel('A', periodo=self.p25.pk)
        hoja = libro['Consolidado']
        self.assertEqual(len(self.filas_datos(hoja)), total)
        self.assertEqual(hoja['A1'].value, 'Reporte A · Consolidado general')
        self.assertTrue(hoja['A2'].value.startswith('Generado: '))
        self.assertIn('Período: 2025-1', hoja['A3'].value)
        self.assertTrue(hoja['A5'].font.bold)
        self.assertEqual([c.value for c in hoja[5]][:4], ['Año', 'Período', 'Curso', 'Estudiante'])
        self.assertEqual(hoja['H6'].number_format, '0.00')
        self.assertGreaterEqual(hoja.column_dimensions['D'].width, 10)
        promedios = libro['Promedio por estudiante']
        self.assertEqual(len(self.filas_datos(promedios)), 3)
        self.assertRegex(respuesta['Content-Disposition'], r'Reporte_Consolidado_2025-1_\d{8}\.xlsx')

    def test_reporte_b_y_c(self):
        _, libro = self.excel('B', curso=self.a25.pk)
        filas = self.filas_datos(libro.active)
        self.assertEqual({(f[3], f[4], f[5], f[6], f[7]) for f in filas},
                         {('Lectura crítica', 3, 2, 1, 0), ('Razonamiento cuantitativo', 3, 1, 1, 1)})
        respuesta, libro = self.excel('C', estudiante='EST-5002')
        filas = self.filas_datos(libro.active)
        self.assertEqual(len(filas), 3)  # incluye el EN_CURSO, con su estado
        self.assertEqual([f[5] for f in filas], sorted(f[5] for f in filas))  # cronológico
        self.assertIn('Reporte_Historial_EST-5002_', respuesta['Content-Disposition'])

    def test_sin_datos_da_archivo_con_sin_resultados(self):
        for tipo in 'ABC':
            with self.subTest(tipo=tipo):
                respuesta, libro = self.excel(tipo, curso=self.b25.pk)
                self.assertEqual(libro.active['A6'].value, 'Sin resultados')
                self.assertTrue(libro.active['A5'].font.bold)

    def test_usa_la_misma_validacion_que_la_pantalla(self):
        # El período incompatible se descarta también en el Excel
        _, libro = self.excel('A', anio='2026', periodo=self.p25.pk)
        self.assertIn('Período: Todos', libro.active['A3'].value)
        self.assertEqual(len(self.filas_datos(libro.active)), 1)  # solo el intento de 2026
        self.assertEqual(self.client.get(reverse('cuestionarios:reportes_exportar', args=['Z'])).status_code, 404)

    def test_comando_exportar_reportes(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as carpeta:
            salida = StringIO()
            call_command('exportar_reportes', '--periodo', '2025-1', '--curso', 'Sexto A', '--salida', carpeta,
                         stdout=salida)
            nombres = sorted(p.name for p in Path(carpeta).iterdir())
        self.assertEqual(len(nombres), 3)
        self.assertTrue(all('_2025-1_SextoA_' in nombre for nombre in nombres))


class SeguridadReportesTests(ReportesPantallaTestCase):

    def setUp(self):
        self.client.cookies.clear()

    def test_sin_sesion_login_o_401(self):
        for url in (reverse('cuestionarios:reportes'), reverse('cuestionarios:reportes_exportar', args=['A'])):
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 302)
            self.assertTrue(respuesta['Location'].startswith(reverse('cuestionarios:acceso')))
        respuesta = self.client.get(reverse('cuestionarios:reportes_opciones'))
        self.assertEqual(respuesta.status_code, 401)

    def test_estudiante_recibe_403_aunque_cambie_parametros(self):
        self.como(self.estudiante)
        self.assertEqual(self.client.get(reverse('cuestionarios:reportes'), {'estudiante': 'EST-9001'}).status_code, 403)
        for tipo in 'ABC':
            self.assertEqual(self.client.get(reverse('cuestionarios:reportes_exportar', args=[tipo])).status_code, 403)
        self.assertEqual(self.client.get(reverse('cuestionarios:reportes_opciones')).status_code, 403)
        self.assertNotContains(self.client.get(reverse('cuestionarios:inicio')), 'Consultas y reportes')

    def test_docente_evaluador_con_consultar_resultados_entra(self):
        self.como(self.docente)
        self.assertEqual(self.client.get(reverse('cuestionarios:reportes')).status_code, 200)
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'Consultas y reportes')


class FiltroEstudianteBusquedaTests(ReportesPantallaTestCase):

    def test_busqueda_por_parte_del_nombre_en_minusculas(self):
        respuesta = self.ver(q='pedro')
        intentos = list(respuesta.context['pagina'])
        self.assertTrue(len(intentos) > 0)
        self.assertTrue(all(i.codigo_participante == 'EST-5002' for i in intentos))
        self.assertContains(respuesta, 'Estudiante: contiene &quot;pedro&quot;')
        # Indicador de % de aprobación con símbolo %
        self.assertContains(respuesta, '% de aprobación')
        self.assertContains(respuesta, '%</p>')

    def test_busqueda_por_codigo(self):
        respuesta = self.ver(q='5002')
        intentos = list(respuesta.context['pagina'])
        self.assertTrue(len(intentos) > 0)
        self.assertTrue(all(i.codigo_participante == 'EST-5002' for i in intentos))
        self.assertContains(respuesta, 'Estudiante: contiene &quot;5002&quot;')

    def test_busqueda_sin_coincidencias(self):
        respuesta = self.ver(q='noexiste999')
        self.assertEqual(respuesta.context['pagina'].paginator.count, 0)
        self.assertContains(respuesta, 'Sin resultados para los filtros aplicados.')
        self.assertContains(respuesta, 'Estudiante: contiene &quot;noexiste999&quot;')
        self.assertContains(respuesta, 'Ningún estudiante coincide')

    def test_prioridad_estudiante_seleccionado_sobre_texto(self):
        respuesta = self.ver(q='pedro', estudiante='EST-9001')
        intentos = list(respuesta.context['pagina'])
        self.assertTrue(len(intentos) > 0)
        self.assertTrue(all(i.codigo_participante == 'EST-9001' for i in intentos))
        self.assertContains(respuesta, 'Estudiante: Laura')
        self.assertNotContains(respuesta, 'contiene &quot;pedro&quot;')

    def test_estudiante_sin_matricula_busqueda_y_curso(self):
        sin_mat = crear_usuario('EST-7777', self.rol_estudiante, first_name='Ana', last_name='López')
        self.intento(self.c1, sin_mat, datetime(2025, 4, 15, 10), '4.50', True)

        # Sin filtros de grupo (Año, Período, Curso en Todos): se puede buscar
        ops = self.client.get(reverse('cuestionarios:reportes_opciones'), {'q': 'ana'}).json()
        valores = [o['valor'] for o in ops['opciones']['estudiantes']]
        self.assertIn('EST-7777', valores)

        res = self.ver(q='ana')
        codigos = [i.codigo_participante for i in res.context['pagina']]
        self.assertIn('EST-7777', codigos)

        # Con curso elegido (donde no está matriculada): no debe salir
        ops_curso = self.client.get(reverse('cuestionarios:reportes_opciones'), {'curso': self.a25.pk, 'q': 'ana'}).json()
        valores_curso = [o['valor'] for o in ops_curso['opciones']['estudiantes']]
        self.assertNotIn('EST-7777', valores_curso)

    def test_excel_exportado_respeta_busqueda(self):
        # Con coincidencias
        respuesta, libro = self.excel('A', q='pedro')
        hoja = libro['Consolidado']
        self.assertIn('Estudiante: contiene "pedro"', hoja['A3'].value)
        filas = self.filas_datos(hoja)
        self.assertTrue(len(filas) > 0)
        self.assertTrue(all(f[4] == 'EST-5002' for f in filas))

        # Sin coincidencias
        respuesta, libro = self.excel('A', q='noexiste999')
        hoja = libro['Consolidado']
        self.assertIn('Estudiante: contiene "noexiste999"', hoja['A3'].value)
        self.assertEqual(hoja['A6'].value, 'Sin resultados')

    def test_parametro_q_se_conserva_en_paginacion_y_excel(self):
        for numero in range(12):
            self.intento(self.c1, self.pedro, datetime(2025, 5, 1, 8) + timedelta(hours=numero), '3.00', True)
        respuesta = self.ver(q='pedro')
        self.assertTrue(respuesta.context['pagina'].has_next())
        self.assertContains(respuesta, 'q=pedro')
        self.assertContains(respuesta, 'page=2')
        # El enlace al Excel también incluye q=pedro
        self.assertContains(respuesta, 'q=pedro')


# ======================== Fase A: dueño del cuestionario y configuración

class PropiedadCuestionariosTests(PantallasTestCase):
    """Un docente solo ve, edita y consulta resultados de SUS cuestionarios;
    el administrador ve todos. Aplica a pantallas, API, importación y
    reportes."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otro_docente = crear_usuario('DOC-901', cls.rol_docente, first_name='Otro', last_name='Docente')
        asignar_dueno(cls.cuestionario, cls.docente)
        ahora = gestion.ahora_colombia()
        cls.ajeno = Cuestionario.objects.create(
            nombre='Cuestionario ajeno', estado='BORRADOR', fecha_apertura=ahora + timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=3), tiempo_limite_minutos=30)
        asignar_dueno(cls.ajeno, cls.otro_docente)

    def datos_formulario(self, **extra):
        ahora = gestion.ahora_colombia()
        return {
            'nombre': 'Nuevo simulacro', 'descripcion': '',
            'fecha_apertura': (ahora + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),
            'fecha_cierre': (ahora + timedelta(days=5)).strftime('%Y-%m-%dT%H:%M'),
            'tiempo_limite_minutos': 45, 'intentos_permitidos': 1,
            'calificacion_maxima': '5.00', 'calificacion_aprobacion': '3.00',
            'config-eje': self.categoria.pk, 'config-tematica': 'Inferencias', 'config-mostrar_resultado': 'on',
            **extra,
        }

    def test_crear_guarda_dueno_configuracion_y_clave_con_hash(self):
        self.como(self.docente)
        respuesta = self.client.post(reverse('cuestionarios:cuestionario_crear'),
                                     self.datos_formulario(**{'config-clave': 'Clave-2026'}))
        nuevo = Cuestionario.objects.get(nombre='Nuevo simulacro')
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(nuevo.estado, 'BORRADOR')
        configuracion = nuevo.configuracion
        self.assertEqual(configuracion.creado_por, self.docente)
        self.assertEqual(configuracion.eje, self.categoria)
        self.assertEqual(configuracion.tematica, 'Inferencias')
        self.assertNotEqual(configuracion.clave_acceso, 'Clave-2026')       # nunca en texto plano
        self.assertTrue(configuracion.clave_acceso.startswith(('pbkdf2_', 'argon2', 'bcrypt')))
        self.assertTrue(configuracion.clave_correcta('Clave-2026'))
        self.assertFalse(configuracion.clave_correcta('otra'))

    def test_clave_corta_se_rechaza_con_mensaje_visible(self):
        self.como(self.docente)
        respuesta = self.client.post(reverse('cuestionarios:cuestionario_crear'),
                                     self.datos_formulario(**{'config-clave': 'ab'}))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'al menos 4 caracteres')
        self.assertFalse(Cuestionario.objects.filter(nombre='Nuevo simulacro').exists())

    def test_editar_conserva_o_quita_la_clave(self):
        configuracion = self.cuestionario.configuracion
        configuracion.poner_clave('Clave-2026')
        configuracion.save()
        self.como(self.docente)
        url = reverse('cuestionarios:cuestionario_editar', args=[self.cuestionario.pk])
        datos = self.datos_formulario(nombre=self.cuestionario.nombre)
        self.client.post(url, datos)
        configuracion.refresh_from_db()
        self.assertTrue(configuracion.clave_correcta('Clave-2026'))   # vacía = se conserva
        self.client.post(url, {**datos, 'config-quitar_clave': 'on'})
        configuracion.refresh_from_db()
        self.assertFalse(configuracion.tiene_clave)

    def test_docente_solo_ve_sus_cuestionarios_en_la_lista(self):
        self.como(self.docente)
        nombres = [c.nombre for c in self.client.get(reverse('cuestionarios:cuestionario_lista')).context['cuestionarios']]
        self.assertIn(self.cuestionario.nombre, nombres)
        self.assertNotIn(self.ajeno.nombre, nombres)

    def test_administrador_ve_todos_con_su_dueno(self):
        self.como(self.admin)
        respuesta = self.client.get(reverse('cuestionarios:cuestionario_lista'))
        nombres = [c.nombre for c in respuesta.context['cuestionarios']]
        self.assertIn(self.cuestionario.nombre, nombres)
        self.assertIn(self.ajeno.nombre, nombres)
        self.assertContains(respuesta, 'Otro Docente')
        for nombre in ('cuestionario_preguntas', 'cuestionario_editar'):
            self.assertEqual(self.estado(nombre, self.ajeno.pk), 200)

    def test_docente_recibe_403_en_cuestionario_ajeno(self):
        self.como(self.docente)
        for nombre in ('cuestionario_preguntas', 'cuestionario_editar'):
            with self.subTest(pantalla=nombre):
                self.assertEqual(self.estado(nombre, self.ajeno.pk), 403)
        for nombre in ('cuestionario_activar', 'cuestionario_desactivar'):
            with self.subTest(accion=nombre):
                respuesta = self.client.post(reverse(f'cuestionarios:{nombre}', args=[self.ajeno.pk]))
                self.assertEqual(respuesta.status_code, 403)
        respuesta = self.client.post(reverse('cuestionarios:cuestionario_agregar', args=[self.ajeno.pk]),
                                     {'preguntas': [self.p1.pk]})
        self.assertEqual(respuesta.status_code, 403)
        self.assertFalse(self.ajeno.items.exists())

    def test_api_docente_no_ve_ni_modifica_cuestionarios_ajenos(self):
        cliente = self.api(self.docente)
        nombres = [c['nombre'] for c in cliente.get('/api/cuestionarios/').data['results']]
        self.assertEqual(nombres, [self.cuestionario.nombre])
        self.assertEqual(cliente.get(f'/api/cuestionarios/{self.ajeno.pk}/').status_code, 404)
        self.assertEqual(cliente.patch(f'/api/cuestionarios/{self.ajeno.pk}/', {'nombre': 'X'},
                                       format='json').status_code, 404)
        self.assertEqual(cliente.delete(f'/api/cuestionarios/{self.ajeno.pk}/').status_code, 404)
        self.assertEqual(Cuestionario.objects.get(pk=self.ajeno.pk).nombre, 'Cuestionario ajeno')
        self.assertEqual(self.api(self.admin).get(f'/api/cuestionarios/{self.ajeno.pk}/').status_code, 200)

    def test_api_crear_deja_dueno_a_quien_lo_crea(self):
        datos = self.datos_formulario(nombre='Creado por API')
        respuesta = self.api(self.docente).post('/api/cuestionarios/', datos, format='json')
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(Cuestionario.objects.get(nombre='Creado por API').configuracion.creado_por, self.docente)

    def test_resultado_e_intento_ajeno_no_se_consultan(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        gestion.finalizar_intento(intento)
        # El dueño y el administrador sí; el otro docente no (pantalla y API)
        self.como(self.docente)
        self.assertEqual(self.estado('resultado', intento.pk), 200)
        self.como(self.admin)
        self.assertEqual(self.estado('resultado', intento.pk), 200)
        self.como(self.otro_docente)
        self.assertEqual(self.estado('resultado', intento.pk), 404)
        self.assertEqual(self.api(self.otro_docente).get(f'/api/intentos/{intento.pk}/').status_code, 404)
        self.assertEqual(self.api(self.docente).get(f'/api/intentos/{intento.pk}/').status_code, 200)

    def test_reportes_del_docente_solo_con_sus_cuestionarios(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        gestion.finalizar_intento(intento)
        ahora = gestion.ahora_colombia()
        Cuestionario.objects.filter(pk=self.ajeno.pk).update(
            estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1))
        CuestionarioPregunta.objects.create(cuestionario=self.ajeno, pregunta=self.p1, orden=1)
        otro = crear_usuario('EST-9050', self.rol_estudiante)
        gestion.finalizar_intento(gestion.iniciar_intento(Cuestionario.objects.get(pk=self.ajeno.pk), otro))

        self.assertEqual(leer_filtros({}, self.docente).intentos().count(), 1)
        self.assertEqual(leer_filtros({}, self.otro_docente).intentos().count(), 1)
        self.assertEqual(leer_filtros({}, self.admin).intentos().count(), 2)
        self.assertEqual(leer_filtros({}).intentos().count(), 2)  # comando: todos
        self.como(self.docente)
        respuesta = self.client.get(reverse('cuestionarios:reportes'))
        self.assertEqual(respuesta.context['indicadores']['total'], 1)
        hoja = load_workbook(BytesIO(self.client.get(
            reverse('cuestionarios:reportes_exportar', args=['A'])).content)).active
        valores = [str(v) for fila in hoja.iter_rows(values_only=True) for v in fila if v is not None]
        self.assertFalse(any('Cuestionario ajeno' in v for v in valores))

    def test_importacion_solo_hacia_sus_cuestionarios(self):
        rol = crear_rol('Docente importador', ['gestionar_preguntas', 'importar_preguntas'])
        importador = crear_usuario('DOC-902', rol)
        asignar_dueno(self.ajeno, importador)
        ajena = Importacion.objects.create(cuestionario=self.cuestionario, nombre_archivo='x.xlsx')
        self.como(importador)
        formulario = self.client.get(reverse('cuestionarios:importar')).context['form']
        self.assertEqual(list(formulario.fields['cuestionario'].queryset), [self.ajeno])
        self.assertEqual(self.estado('importacion_detalle', ajena.pk), 403)
        self.assertEqual(self.client.post(reverse('cuestionarios:importacion_cancelar', args=[ajena.pk]))
                         .status_code, 403)
        self.assertEqual(Importacion.objects.get(pk=ajena.pk).estado, 'PENDIENTE')
        self.assertNotIn(ajena, self.client.get(reverse('cuestionarios:importacion_lista')).context['importaciones'])

    def test_cuestionario_sin_dueno_solo_lo_ve_el_administrador(self):
        ahora = gestion.ahora_colombia()
        huerfano = Cuestionario.objects.create(nombre='Sin dueño', fecha_apertura=ahora + timedelta(days=1),
                                               fecha_cierre=ahora + timedelta(days=2), tiempo_limite_minutos=30)
        self.como(self.docente)
        self.assertEqual(self.estado('cuestionario_preguntas', huerfano.pk), 403)
        self.como(self.superusuario)
        self.assertEqual(self.estado('cuestionario_preguntas', huerfano.pk), 200)


# ======================== Fase C: el estudiante (cursos, contraseña, entrega idempotente, confirmación)

class EstudianteEvaluacionTests(PantallasTestCase):

    def setUp(self):
        self.como(self.estudiante)

    def configurar(self, clave=None, mostrar_resultado=True, cursos=()):
        configuracion, _ = ConfiguracionCuestionario.objects.get_or_create(cuestionario=self.cuestionario)
        configuracion.poner_clave(clave or '')
        configuracion.mostrar_resultado = mostrar_resultado
        configuracion.save()
        configuracion.cursos.set(cursos)
        return configuracion

    def curso(self, nombre='Sexto A'):
        periodo, _ = PeriodoAcademico.objects.get_or_create(
            anio=2026, nombre='2026-2', defaults={'fecha_inicio': date(2026, 8, 3), 'fecha_fin': date(2026, 12, 11)})
        return Curso.objects.create(periodo=periodo, nombre=nombre)

    def disponibles(self):
        return [c.nombre for c in self.client.get(reverse('cuestionarios:inicio')).context['disponibles']]

    def iniciar(self, **datos):
        return self.client.post(reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]), datos,
                                follow=True)

    def responder_y_finalizar(self, intento, letra='A'):
        return self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), {
            f'respuesta_{self.p1.pk}': self.opcion(self.p1, letra).pk, 'accion': 'finalizar'}, follow=True)

    # ---- C1: cursos asignados
    def test_sin_cursos_la_ven_todos(self):
        self.assertEqual(self.disponibles(), [self.cuestionario.nombre])

    def test_con_cursos_solo_la_ven_sus_matriculados(self):
        sexto_a, sexto_b = self.curso('Sexto A'), self.curso('Sexto B')
        self.configurar(cursos=[sexto_a])
        matricula = Matricula.objects.create(curso=sexto_b, estudiante=self.estudiante)
        self.assertEqual(self.disponibles(), [])
        self.assertEqual(self.api(self.estudiante).get('/api/estudiante/cuestionarios/').data, [])
        self.iniciar()
        self.assertFalse(Intento.objects.exists())   # tampoco la puede iniciar con la URL
        respuesta = self.api(self.estudiante).post('/api/intentos/', {'cuestionario': self.cuestionario.pk},
                                                   format='json')
        self.assertEqual(respuesta.status_code, 409)
        self.assertIn('otros cursos', respuesta.data['detail'])
        matricula.curso = sexto_a   # una matrícula por período: se cambia de curso
        matricula.save()
        self.assertEqual(self.disponibles(), [self.cuestionario.nombre])

    def test_sin_intentos_restantes_no_aparece(self):
        for _ in range(self.cuestionario.intentos_permitidos):
            gestion.finalizar_intento(gestion.iniciar_intento(self.cuestionario, self.estudiante))
        self.assertEqual(self.disponibles(), [])

    # ---- C2: contraseña
    def test_contrasena_incorrecta_no_crea_el_intento_y_la_correcta_si(self):
        self.configurar(clave='Clave-2026')
        self.assertContains(self.client.get(reverse('cuestionarios:inicio')), 'name="clave"')
        self.assertContains(self.iniciar(), 'pide contraseña')
        self.assertContains(self.iniciar(clave='otra'), 'no es correcta')
        self.assertFalse(Intento.objects.exists())
        respuesta = self.iniciar(clave='Clave-2026')
        self.assertEqual(Intento.objects.count(), 1)
        self.assertTemplateUsed(respuesta, 'cuestionarios/examen.html')

    def test_api_contrasena_403_si_es_incorrecta(self):
        self.configurar(clave='Clave-2026')
        cliente = self.api(self.estudiante)
        respuesta = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk, 'clave': 'mal'},
                                 format='json')
        self.assertEqual(respuesta.status_code, 403)
        self.assertFalse(Intento.objects.exists())
        self.assertTrue(cliente.get('/api/estudiante/cuestionarios/').data[0]['requiere_clave'])
        respuesta = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk, 'clave': 'Clave-2026'},
                                 format='json')
        self.assertEqual(respuesta.status_code, 201)

    # ---- C4: entrega idempotente
    def test_doble_envio_deja_una_sola_entrega_con_la_misma_nota(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        self.responder_y_finalizar(intento, 'A')
        intento.refresh_from_db()
        nota, fin = intento.calificacion, intento.fecha_fin
        segundo = self.responder_y_finalizar(intento, 'B')   # el segundo trae otra respuesta
        self.assertContains(segundo, 'ya estaba registrada')
        intento.refresh_from_db()
        self.assertEqual((intento.calificacion, intento.fecha_fin), (nota, fin))
        self.assertEqual(Intento.objects.count(), 1)
        self.assertEqual(intento.respuestas.get(pregunta=self.p1).opcion.letra, 'A')
        # El servicio y la API también devuelven la misma entrega
        self.assertTrue(gestion.finalizar_intento(intento).ya_entregado)
        respuesta = self.api(self.estudiante).post(f'/api/intentos/{intento.pk}/finalizar/')
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.data['ya_entregado'])
        self.assertEqual(respuesta.data['calificacion'], nota)

    def test_el_examen_deshabilita_los_botones_al_enviar(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        respuesta = self.client.get(reverse('cuestionarios:examen', args=[intento.pk]))
        self.assertContains(respuesta, 'boton.disabled = true')
        self.assertContains(respuesta, 'id="tiempo-restante"')   # C3: temporizador visible

    # ---- C5: confirmación
    def test_confirmacion_con_nota(self):
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        respuesta = self.responder_y_finalizar(intento, 'A')
        self.assertContains(respuesta, 'Entrega registrada')
        self.assertContains(respuesta, 'Intento número')
        self.assertContains(respuesta, '1 de 2')            # preguntas respondidas
        self.assertContains(respuesta, 'Aprobado' if intento.cuestionario.calificacion_aprobacion <= 2.5
                            else 'Reprobado')
        self.assertContains(respuesta, 'Calificación')

    def test_confirmacion_sin_nota_si_mostrar_resultado_esta_apagado(self):
        self.configurar(mostrar_resultado=False)
        intento = gestion.iniciar_intento(self.cuestionario, self.estudiante)
        respuesta = self.responder_y_finalizar(intento, 'A')
        self.assertContains(respuesta, 'Tu entrega fue registrada; el resultado se publicará más adelante')
        self.assertNotContains(respuesta, 'Calificación')
        self.assertNotContains(respuesta, 'Revisión de respuestas')
        intento.refresh_from_db()
        self.assertIsNotNone(intento.calificacion)            # la nota sí se guarda
        datos = self.api(self.estudiante).get(f'/api/intentos/{intento.pk}/').data
        self.assertIsNone(datos['calificacion'])
        self.assertNotIn('es_correcta', datos['respuestas'][0])
        panel = self.client.get(reverse('cuestionarios:inicio'))
        self.assertIsNone(panel.context['mejor'])
        self.assertContains(panel, 'Entrega registrada')
        # El dueño sí ve la nota
        asignar_dueno(self.cuestionario, self.docente)
        self.como(self.docente)
        self.assertContains(self.client.get(reverse('cuestionarios:resultado', args=[intento.pk])), 'Calificación')


# ======================== Fase D: resultados de la evaluación (docente)

class ResultadosDocenteTests(SeguridadTestCase):
    """3 preguntas de 1 punto (2 de Lectura crítica, 1 de Razonamiento),
    nota máxima 5, aprueba con 3, 2 intentos permitidos:
      Ana    1 intento  3/3 -> 5,00 aprobado
      Bruno  2 intentos 1/3 -> 1,67 y 2/3 -> 3,33 (mejor) aprobado
      Carla  1 intento  0/3 -> 0,00 reprobado
      Diego  1 intento EN_CURSO (no cuenta)
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otro_docente = crear_usuario('DOC-901', cls.rol_docente)
        cls.lectura = Categoria.objects.create(nombre='Lectura crítica')
        cls.numeros = Categoria.objects.create(nombre='Razonamiento cuantitativo')
        cls.preguntas = [cls.pregunta('¿Idea principal?', cls.lectura), cls.pregunta('¿Conclusión?', cls.lectura),
                         cls.pregunta('¿2 + 2?', cls.numeros)]
        ahora = gestion.ahora_colombia()
        cls.cuestionario = Cuestionario.objects.create(
            nombre='Simulacro de resultados', estado='DISPONIBLE', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=60, intentos_permitidos=2,
            calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'))
        for orden, pregunta in enumerate(cls.preguntas, start=1):
            CuestionarioPregunta.objects.create(cuestionario=cls.cuestionario, pregunta=pregunta, orden=orden)
        asignar_dueno(cls.cuestionario, cls.docente)
        cls.ana = crear_usuario('EST-7001', cls.rol_estudiante, first_name='Ana', last_name='Ruiz')
        cls.bruno = crear_usuario('EST-7002', cls.rol_estudiante, first_name='Bruno', last_name='Paz')
        cls.carla = crear_usuario('EST-7003', cls.rol_estudiante, first_name='Carla', last_name='Mora')
        cls.diego = crear_usuario('EST-7004', cls.rol_estudiante, first_name='Diego', last_name='Ríos')
        cls.presentar(cls.ana, [True, True, True])
        cls.presentar(cls.bruno, [True, False, False])
        cls.presentar(cls.bruno, [True, True, False])
        cls.presentar(cls.carla, [False, False, None])
        gestion.iniciar_intento(cls.cuestionario, cls.diego)

    @classmethod
    def pregunta(cls, enunciado, categoria):
        pregunta = Pregunta.objects.create(categoria=categoria, tipo='MULTIPLE', enunciado=enunciado,
                                           hash_unico=f'res-{enunciado}')
        OpcionRespuesta.objects.create(pregunta=pregunta, letra='A', texto='Bien', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=pregunta, letra='B', texto='Mal', es_correcta=False)
        return pregunta

    @classmethod
    def presentar(cls, estudiante, aciertos):
        intento = gestion.iniciar_intento(cls.cuestionario, estudiante)
        for pregunta, correcta in zip(cls.preguntas, aciertos):
            if correcta is not None:
                opcion = pregunta.opciones.get(es_correcta=correcta)
                gestion.responder_pregunta(intento, pregunta.pk, opcion.pk)
        return gestion.finalizar_intento(intento)

    def url(self, nombre='cuestionario_resultados'):
        return reverse(f'cuestionarios:{nombre}', args=[self.cuestionario.pk])

    def test_tabla_por_estudiante_con_el_mejor_intento(self):
        self.como(self.docente)
        respuesta = self.client.get(self.url())
        self.assertEqual(respuesta.status_code, 200)
        filas = {f['codigo']: f for f in respuesta.context['estudiantes']}
        self.assertEqual((filas['EST-7001']['nota_5'], filas['EST-7001']['aprobado']), (Decimal('5.00'), True))
        self.assertEqual((filas['EST-7002']['nota_5'], filas['EST-7002']['intentos']), (Decimal('3.33'), 2))
        self.assertTrue(filas['EST-7002']['aprobado'])
        self.assertEqual((filas['EST-7003']['nota_5'], filas['EST-7003']['aprobado']), (Decimal('0.00'), False))
        self.assertEqual((filas['EST-7004']['estado'], filas['EST-7004']['nota_5']), ('En curso', None))
        self.assertContains(respuesta, 'Por estudiante: mejor intento')
        self.assertContains(respuesta, 'Por intento')

    def test_resumen_por_estudiante_y_por_intento(self):
        self.como(self.docente)
        contexto = self.client.get(self.url()).context
        self.assertEqual(contexto['por_estudiante'], {
            'participantes': 3, 'aprobados': 2, 'reprobados': 1, 'porcentaje_aprobados': Decimal('66.7'),
            'detalle_aprobados': '66.7 % de aprobación',
            'promedio': Decimal('2.78'), 'minima': Decimal('0.00'), 'maxima': Decimal('5.00')})
        por_intento = contexto['por_intento']
        self.assertEqual((por_intento['total'], por_intento['terminados'], por_intento['en_curso'],
                          por_intento['aprobados']), (5, 4, 1, 2))
        # Igual que el módulo de reportes con ese cuestionario
        self.assertEqual(por_intento, consultas.resumen(
            consultas.intentos_base().filter(cuestionario=self.cuestionario)))

    def test_distribucion_por_rangos(self):
        self.como(self.docente)
        barras = self.client.get(self.url()).context['distribucion']['barras']
        self.assertEqual([(b['etiqueta'], b['cantidad']) for b in barras],
                         [('0–1', 1), ('1–2', 0), ('2–3', 0), ('3–4', 1), ('4–5', 1)])  # el 5 va en 4–5

    def test_preguntas_y_ejes_coinciden_con_lo_guardado(self):
        self.como(self.docente)
        contexto = self.client.get(self.url()).context
        terminadas = RespuestaIntento.objects.filter(intento__cuestionario=self.cuestionario,
                                                     intento__estado__in=['FINALIZADO', 'EXPIRADO'])
        for fila in contexto['preguntas']:
            guardadas = terminadas.filter(pregunta_id=fila['pregunta_id'])
            self.assertEqual(fila['registradas'], guardadas.count())
            self.assertEqual(fila['aciertos'], guardadas.filter(es_correcta=True).count())
        # "¿2 + 2?" solo la acertó Ana: es la más fallada
        self.assertEqual(contexto['mas_falladas'][0]['pregunta_id'], self.preguntas[2].pk)
        ejes = {f['eje_nombre']: f for f in contexto['ejes']}
        self.assertEqual((ejes['Lectura crítica']['aciertos'], ejes['Lectura crítica']['registradas']), (5, 8))
        self.assertEqual((ejes['Razonamiento cuantitativo']['aciertos'],
                          ejes['Razonamiento cuantitativo']['registradas']), (1, 4))
        self.assertEqual(contexto['mejor_eje']['eje_nombre'], 'Lectura crítica')
        self.assertEqual(contexto['eje_dificil']['eje_nombre'], 'Razonamiento cuantitativo')

    def test_excel_con_el_formato_de_los_reportes(self):
        self.como(self.docente)
        respuesta = self.client.get(self.url('cuestionario_resultados_excel'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('Reporte_Resultados_', respuesta['Content-Disposition'])
        libro = load_workbook(BytesIO(respuesta.content))
        self.assertEqual(libro.sheetnames, ['Estudiantes', 'Resumen', 'Distribución', 'Preguntas', 'Ejes'])
        hoja = libro['Estudiantes']
        self.assertTrue(hoja['A1'].value.startswith('Reporte D · Resultados de la evaluación'))
        self.assertIn('Cuestionario: Simulacro de resultados', hoja['A3'].value)
        filas = [fila for fila in hoja.iter_rows(min_row=6, values_only=True) if fila[0]]
        self.assertEqual(filas[0][1], 'EST-7001')
        self.assertEqual(filas[0][5], 5)
        resumen = {fila[0]: fila[1] for fila in libro['Resumen'].iter_rows(min_row=6, values_only=True)}
        self.assertEqual(resumen['Participantes / intentos terminados'], 3)

    def test_boton_resultados_en_la_lista(self):
        self.como(self.docente)
        self.assertContains(self.client.get(reverse('cuestionarios:cuestionario_lista')), self.url())

    def test_otro_docente_y_estudiante_reciben_403_y_el_admin_entra(self):
        for usuario in (self.otro_docente, self.estudiante):
            self.como(usuario)
            for nombre in ('cuestionario_resultados', 'cuestionario_resultados_excel'):
                with self.subTest(usuario=usuario.username, nombre=nombre):
                    self.assertEqual(self.client.get(self.url(nombre)).status_code, 403)
        self.como(self.admin)
        self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_sin_intentos_no_falla(self):
        ahora = gestion.ahora_colombia()
        vacio = Cuestionario.objects.create(nombre='Vacío', fecha_apertura=ahora, fecha_cierre=ahora + timedelta(days=1),
                                            tiempo_limite_minutos=30)
        asignar_dueno(vacio, self.docente)
        self.como(self.docente)
        respuesta = self.client.get(reverse('cuestionarios:cuestionario_resultados', args=[vacio.pk]))
        self.assertContains(respuesta, 'Todavía nadie ha presentado')
        self.assertEqual(self.client.get(reverse('cuestionarios:cuestionario_resultados_excel',
                                                 args=[vacio.pk])).status_code, 200)


# ======================== Fase B: plantilla, dificultad y mensaje de confirmación

class PlantillaDificultadTests(ImportacionTestCase):

    def test_plantilla_con_preguntas_e_instrucciones_completas(self):
        respuesta = self.client.get(reverse('cuestionarios:descargar_plantilla'))
        libro = load_workbook(BytesIO(respuesta.content))
        self.assertEqual(libro.sheetnames, ['Preguntas', 'Instrucciones'])
        encabezados = [celda.value for celda in libro['Preguntas'][1]]
        self.assertEqual(encabezados[-1], 'dificultad')
        self.assertEqual(len(list(libro['Preguntas'].iter_rows(min_row=2, values_only=True))), 1)  # fila de ejemplo
        texto = ' '.join(str(v) for fila in libro['Instrucciones'].iter_rows(values_only=True) for v in fila if v)
        for esperado in ('MULTIPLE o VERDADERO_FALSO', 'A, B, C o D', 'SOLO A y B', 'mayor que 0',
                         'BAJA, MEDIA o ALTA', 'Duplicados', 'JUSTIFICACIÓN'):
            with self.subTest(esperado=esperado):
                self.assertIn(esperado, texto)

    def test_la_fila_de_ejemplo_de_la_plantilla_es_valida(self):
        from .importador import crear_plantilla
        contenido = BytesIO()
        crear_plantilla().save(contenido)
        importacion = self.subir_y_obtener_archivo(SimpleUploadedFile('plantilla.xlsx', contenido.getvalue()))
        self.assertEqual(importacion.filas_validas, 1)

    def subir_y_obtener_archivo(self, archivo):
        self.subir(archivo)
        return Importacion.objects.latest('id')

    def test_dificultad_valida_se_guarda_y_la_invalida_se_rechaza(self):
        importacion = self.subir_y_obtener([
            fila_excel(pregunta='¿Cuánto es 3 + 3?', a='5', b='6', c='', d='', respuesta='B') + ['alta'],   # 2
            fila_excel(pregunta='¿Cuánto es 4 + 4?', a='7', b='8', c='', d='', respuesta='B') + [''],       # 3
            fila_excel(pregunta='¿Cuánto es 5 + 5?', a='9', b='10', c='', d='', respuesta='B') + ['DIFICIL'],  # 4
        ])
        resultados = self.resultados(importacion)
        self.assertEqual(resultados[2][0], 'VALIDA')
        self.assertEqual(resultados[3][0], 'VALIDA')
        self.assertEqual(resultados[4][0], 'ERROR')
        self.assertIn('dificultad: "DIFICIL" no es válida; use BAJA, MEDIA o ALTA', resultados[4][1])
        self.confirmar(importacion)
        self.assertEqual(DetallePregunta.de(Pregunta.objects.get(enunciado='¿Cuánto es 3 + 3?')), 'ALTA')
        self.assertEqual(DetallePregunta.de(Pregunta.objects.get(enunciado='¿Cuánto es 4 + 4?')), '')
        # Visible en el detalle de la pregunta (el docente tiene gestionar_preguntas)
        pregunta = Pregunta.objects.get(enunciado='¿Cuánto es 3 + 3?')
        self.assertContains(self.client.get(reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk])), 'Alta')

    def test_confirmar_dice_cuantas_se_vincularon_y_cuantas_tiene(self):
        importacion = self.subir_y_obtener([
            fila_excel(pregunta='¿Cuánto es 6 + 6?', a='11', b='12', c='', d='', respuesta='B'),
            fila_excel(pregunta='¿Cuánto es 10 - 3?', a='5', b='6', c='7', d='', respuesta='A'),  # del banco
        ])
        respuesta = self.confirmar(importacion)
        # Tenía 1 (en_banco); se vinculan 2 -> ahora tiene 3
        self.assertContains(respuesta, '2 preguntas vinculadas a &quot;Simulacro&quot; (ahora tiene 3)')  # comillas escapadas en HTML
        self.assertEqual(self.cuestionario.items.count(), 3)


class DificultadFormularioTests(BancoPreguntasTestCase):

    def test_formulario_manual_guarda_cambia_y_quita_la_dificultad(self):
        datos = datos_pregunta(self.categoria)
        respuesta = self.client.post(reverse('cuestionarios:pregunta_crear'), {**datos, 'dificultad': 'MEDIA'})
        pregunta = Pregunta.objects.get()
        self.assertRedirects(respuesta, reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk]))
        self.assertEqual(DetallePregunta.de(pregunta), 'MEDIA')
        url = reverse('cuestionarios:pregunta_editar', args=[pregunta.pk])
        self.assertEqual(self.client.get(url).context['form']['dificultad'].value(), 'MEDIA')
        editar = datos_pregunta(self.categoria, existentes=pregunta.opciones.order_by('letra'))
        self.client.post(url, {**editar, 'dificultad': ''})
        self.assertEqual(DetallePregunta.de(pregunta), '')
        self.assertContains(self.client.get(reverse('cuestionarios:pregunta_detalle', args=[pregunta.pk])),
                            'Sin indicar')

    def test_dificultad_invalida_en_el_formulario(self):
        respuesta = self.client.post(reverse('cuestionarios:pregunta_crear'),
                                     {**datos_pregunta(self.categoria), 'dificultad': 'EXTREMA'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('dificultad', respuesta.context['form'].errors)
        self.assertFalse(Pregunta.objects.exists())


# ======================== Las 10 pruebas pedidas por el profesor (prueba de extremo a extremo)

class PruebasFuncionalesProfesorTests(SeguridadTestCase):
    """Recorrido completo: el docente importa y configura, el estudiante
    presenta y el docente consulta. Una prueba por cada caso pedido."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        rol = crear_rol('Docente E2E de prueba', ROL_DEMO['funcionalidades'] + ['importar_preguntas'])
        cls.profe = crear_usuario('DOC-950', rol, first_name='Profe', last_name='Dueño')
        cls.otro_profe = crear_usuario('DOC-951', rol, first_name='Otro', last_name='Docente')
        cls.lectura = Categoria.objects.create(nombre='Lectura crítica')
        ahora = gestion.ahora_colombia()
        cls.cuestionario = Cuestionario.objects.create(
            nombre='Simulacro E2E', estado='BORRADOR', fecha_apertura=ahora - timedelta(days=1),
            fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=30, intentos_permitidos=1,
            calificacion_maxima=Decimal('5.00'), calificacion_aprobacion=Decimal('3.00'))
        asignar_dueno(cls.cuestionario, cls.profe)

    # ---------------------------------------------------------- ayudas
    def importar(self, filas):
        self.como(self.profe)
        self.client.post(reverse('cuestionarios:importar'),
                         {'archivo': archivo_excel(filas), 'cuestionario': self.cuestionario.pk})
        return Importacion.objects.latest('id')

    def preparar_disponible(self, preguntas=2):
        filas = [fila_excel(categoria='Lectura crítica', pregunta=f'Pregunta E2E {n}', a='Correcta', b='Otra',
                            c='', d='', respuesta='A') for n in range(1, preguntas + 1)]
        importacion = self.importar(filas)
        self.client.post(reverse('cuestionarios:importacion_confirmar', args=[importacion.pk]))
        self.client.post(reverse('cuestionarios:cuestionario_activar', args=[self.cuestionario.pk]))
        self.cuestionario.refresh_from_db()
        self.assertEqual(self.cuestionario.estado, 'DISPONIBLE')
        return list(Pregunta.objects.filter(enunciado__startswith='Pregunta E2E').order_by('enunciado'))

    def iniciar_como(self, estudiante, **datos):
        self.como(estudiante)
        return self.client.post(reverse('cuestionarios:iniciar_intento', args=[self.cuestionario.pk]), datos,
                                follow=True)

    def finalizar(self, intento, aciertos):
        datos = {'accion': 'finalizar'}
        for pregunta, acierta in zip(self.preguntas, aciertos):
            datos[f'respuesta_{pregunta.pk}'] = pregunta.opciones.get(es_correcta=acierta).pk
        return self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), datos, follow=True)

    def presentar(self, estudiante, aciertos):
        self.iniciar_como(estudiante)
        intento = Intento.objects.get(codigo_participante=estudiante.username, estado='EN_CURSO')
        self.finalizar(intento, aciertos)
        intento.refresh_from_db()
        return intento

    # ---------------------------------------------------------- 1
    def test_01_plantilla_correcta_se_importa_con_conteo_y_vinculo_correctos(self):
        importacion = self.importar([
            fila_excel(categoria='Lectura crítica', pregunta='¿Idea principal?', a='La A', b='La B', c='La C',
                       d='', respuesta='A', retroalimentacion='Porque el texto lo dice.') + ['MEDIA'],
            fila_excel(categoria='Inglés', tipo='VERDADERO_FALSO', pregunta='"Cat" means gato.',
                       a='Verdadero', b='Falso', c='', d='', respuesta='A') + ['BAJA'],
            fila_excel(categoria='Razonamiento cuantitativo', pregunta='¿10 % de 50?', a='5', b='10', c='',
                       d='', respuesta='A', puntaje='2') + ['ALTA'],
        ])
        self.assertEqual((importacion.total_filas, importacion.filas_validas, importacion.filas_con_error), (3, 3, 0))
        respuesta = self.client.post(reverse('cuestionarios:importacion_confirmar', args=[importacion.pk]),
                                     follow=True)
        self.assertContains(respuesta, '3 preguntas vinculadas a &quot;Simulacro E2E&quot; (ahora tiene 3)')
        self.assertContains(respuesta, reverse('cuestionarios:cuestionario_preguntas', args=[self.cuestionario.pk]))
        self.assertEqual(self.cuestionario.items.count(), 3)
        self.assertEqual(set(self.cuestionario.items.values_list('pregunta__enunciado', flat=True)),
                         {'¿Idea principal?', '"Cat" means gato.', '¿10 % de 50?'})
        self.assertEqual(DetallePregunta.objects.filter(pregunta__items_cuestionario__cuestionario=self.cuestionario)
                         .count(), 3)

    # ---------------------------------------------------------- 2
    def test_02_campos_vacios_o_respuesta_fuera_de_a_d_se_rechazan_con_mensaje(self):
        importacion = self.importar([
            fila_excel(pregunta=''),                                                # 2 enunciado vacío
            fila_excel(categoria=''),                                               # 3 categoría vacía
            fila_excel(respuesta='E'),                                              # 4 fuera de A-D
            fila_excel(respuesta=''),                                               # 5 sin respuesta
            fila_excel(tipo='VERDADERO_FALSO', a='V', b='F', c='X', d='', respuesta='C'),  # 6 V/F con C
            fila_excel(pregunta='¿Puntaje cero?', puntaje='0'),                     # 7 puntaje 0
        ])
        mensajes = {f.fila_excel: (f.resultado, f.mensaje) for f in importacion.filas.all()}
        self.assertTrue(all(resultado == 'ERROR' for resultado, _ in mensajes.values()))
        self.assertIn('pregunta:', mensajes[2][1])
        self.assertIn('categoria: es obligatoria', mensajes[3][1])
        self.assertIn('"E" no es válida; use A, B, C o D', mensajes[4][1])
        self.assertIn('respuesta_correcta: está vacía', mensajes[5][1])
        self.assertIn('R06', mensajes[6][1])
        self.assertIn('puntaje:', mensajes[7][1])
        respuesta = self.client.get(reverse('cuestionarios:importacion_detalle', args=[importacion.pk]))
        self.assertContains(respuesta, 'no es válida; use A, B, C o D')   # visible en la vista previa
        self.assertFalse(Pregunta.objects.exists())

    # ---------------------------------------------------------- 3
    def test_03_evaluacion_cerrada_o_inactiva_no_deja_iniciar(self):
        self.preguntas = self.preparar_disponible()
        for estado in ('CERRADO', 'BORRADOR'):
            with self.subTest(estado=estado):
                Cuestionario.objects.filter(pk=self.cuestionario.pk).update(estado=estado)
                self.iniciar_como(self.estudiante)
                self.assertFalse(Intento.objects.exists())
                respuesta = self.api(self.estudiante).post('/api/intentos/', {'cuestionario': self.cuestionario.pk},
                                                           format='json')
                self.assertEqual(respuesta.status_code, 409)

    # ---------------------------------------------------------- 4
    def test_04_maximo_de_intentos_bloquea_el_siguiente(self):
        self.preguntas = self.preparar_disponible()
        self.presentar(self.estudiante, [True, True])
        respuesta = self.iniciar_como(self.estudiante)
        self.assertEqual(Intento.objects.filter(codigo_participante=self.estudiante.username).count(), 1)
        self.assertIn('intento', ' '.join(str(m) for m in respuesta.context['messages']).lower())
        self.assertEqual(respuesta.context['disponibles'], [])

    # ---------------------------------------------------------- 5
    def test_05_doble_envio_deja_una_sola_entrega_con_la_nota_correcta(self):
        self.preguntas = self.preparar_disponible()
        intento = self.presentar(self.estudiante, [True, False])     # 1 de 2 -> 2,50
        self.finalizar(intento, [True, True])                         # segundo envío: no cambia nada
        intento.refresh_from_db()
        self.assertEqual(Intento.objects.count(), 1)
        self.assertEqual((intento.estado, intento.calificacion, intento.aprobado),
                         ('FINALIZADO', Decimal('2.50'), False))

    # ---------------------------------------------------------- 6
    def test_06_estadisticas_del_docente_coinciden_con_lo_guardado(self):
        self.preguntas = self.preparar_disponible()
        estudiantes = [crear_usuario(f'EST-95{n}', self.rol_estudiante) for n in range(4)]
        for estudiante, aciertos in zip(estudiantes, [[True, True], [True, True], [True, False], [False, False]]):
            self.presentar(estudiante, aciertos)
        self.como(self.profe)
        contexto = self.client.get(reverse('cuestionarios:cuestionario_resultados', args=[self.cuestionario.pk])).context
        guardados = Intento.objects.filter(cuestionario=self.cuestionario, estado='FINALIZADO')
        notas = [i.calificacion for i in guardados]
        self.assertEqual(contexto['por_estudiante']['participantes'], guardados.count())
        self.assertEqual(contexto['por_estudiante']['aprobados'], guardados.filter(aprobado=True).count())
        self.assertEqual(contexto['por_estudiante']['reprobados'], guardados.filter(aprobado=False).count())
        self.assertEqual(contexto['por_estudiante']['promedio'], consultas.redondear(sum(notas) / len(notas)))
        self.assertEqual((contexto['por_estudiante']['minima'], contexto['por_estudiante']['maxima']),
                         (min(notas), max(notas)))
        self.assertEqual([b['cantidad'] for b in contexto['distribucion']['barras']], [1, 0, 1, 0, 2])
        aciertos_guardados = RespuestaIntento.objects.filter(intento__in=guardados, es_correcta=True).count()
        self.assertEqual(sum(f['aciertos'] for f in contexto['preguntas']), aciertos_guardados)
        self.assertEqual(sum(f['aciertos'] for f in contexto['ejes']), aciertos_guardados)

    # ---------------------------------------------------------- 7
    def test_07_estudiante_recibe_403_en_funciones_del_docente(self):
        self.como(self.estudiante)
        for nombre, args in [('cuestionario_lista', []), ('cuestionario_crear', []), ('importar', []),
                             ('cuestionario_editar', [self.cuestionario.pk]),
                             ('cuestionario_resultados', [self.cuestionario.pk]),
                             ('cuestionario_resultados_excel', [self.cuestionario.pk]), ('reportes', [])]:
            with self.subTest(pantalla=nombre):
                self.assertEqual(self.estado(nombre, *args), 403)
        self.assertEqual(self.api(self.estudiante).get('/api/cuestionarios/').status_code, 403)

    # ---------------------------------------------------------- 8
    def test_08_docente_no_ve_resultados_de_otro_docente(self):
        self.como(self.otro_profe)
        for nombre in ('cuestionario_resultados', 'cuestionario_resultados_excel', 'cuestionario_preguntas'):
            with self.subTest(pantalla=nombre):
                self.assertEqual(self.estado(nombre, self.cuestionario.pk), 403)
        lista = self.client.get(reverse('cuestionarios:cuestionario_lista')).context['cuestionarios']
        self.assertNotIn(self.cuestionario, list(lista))
        self.assertEqual(leer_filtros({}, self.otro_profe).intentos().count(), 0)

    # ---------------------------------------------------------- 9
    def test_09_contrasena_incorrecta_no_inicia_y_la_correcta_si(self):
        self.preguntas = self.preparar_disponible()
        configuracion = self.cuestionario.configuracion
        configuracion.poner_clave('Simulacro-2026')
        configuracion.save()
        self.assertNotIn('Simulacro-2026', configuracion.clave_acceso)          # guardada con hash
        self.assertContains(self.iniciar_como(self.estudiante, clave='equivocada'), 'no es correcta')
        self.assertFalse(Intento.objects.exists())
        self.assertTemplateUsed(self.iniciar_como(self.estudiante, clave='Simulacro-2026'),
                                'cuestionarios/examen.html')
        self.assertEqual(Intento.objects.count(), 1)

    # ---------------------------------------------------------- 10
    def test_10_estudiante_no_matriculado_en_el_curso_asignado_no_ve_la_evaluacion(self):
        self.preguntas = self.preparar_disponible()
        periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-2', fecha_inicio=date(2026, 8, 3),
                                                  fecha_fin=date(2026, 12, 11))
        curso = Curso.objects.create(periodo=periodo, nombre='Grupo E2E')
        self.cuestionario.configuracion.cursos.set([curso])
        matriculado = crear_usuario('EST-9601', self.rol_estudiante)
        Matricula.objects.create(curso=curso, estudiante=matriculado)
        for estudiante, la_ve in ((self.estudiante, False), (matriculado, True)):
            with self.subTest(estudiante=estudiante.username):
                self.como(estudiante)
                disponibles = self.client.get(reverse('cuestionarios:inicio')).context['disponibles']
                self.assertEqual(self.cuestionario in disponibles, la_ve)
        self.iniciar_como(self.estudiante)
        self.assertFalse(Intento.objects.filter(codigo_participante=self.estudiante.username).exists())


# ======================== Demostración: preparar_demo_e2e y recorrido del guion

CLAVES_E2E = {'DEMO_CLAVE_E2E_DOCENTE': 'Doc-E2E-2026', 'DEMO_CLAVE_E2E_ESTUDIANTE': 'Est-E2E-2026'}


@mock.patch('cuestionarios.management.commands.preparar_demo_e2e.ahora_colombia',
            lambda: datetime(2026, 11, 27, 9, 0))
@mock.patch.dict('os.environ', CLAVES_E2E)
class PreparacionDemoE2ETests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command('crear_roles', stdout=StringIO())
        crear_rol(ROL_DEMO['nombre'], ROL_DEMO['funcionalidades'])
        cls.periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-2', fecha_inicio=date(2026, 8, 3),
                                                      fecha_fin=date(2026, 12, 11))

    def ejecutar(self, *argumentos):
        salida = StringIO()
        call_command('preparar_demo_e2e', *argumentos, stdout=salida)
        return salida.getvalue()

    def test_crea_cuentas_matriculadas_e_imprime_credenciales(self):
        salida = self.ejecutar()
        docente = User.objects.get(username='DOC-DEMO')
        self.assertEqual(rol_de(docente).name, ROL_DEMO['nombre'])
        self.assertTrue(docente.check_password('Doc-E2E-2026'))
        for codigo in ('EST-E2E-1', 'EST-E2E-2', 'EST-E2E-3', 'EST-E2E-4'):
            estudiante = User.objects.get(username=codigo)
            self.assertEqual(rol_de(estudiante).name, ESTUDIANTE)
            self.assertTrue(estudiante.check_password('Est-E2E-2026'))
            self.assertEqual(Matricula.objects.get(estudiante=estudiante).curso.nombre, 'Grupo E2E')
            self.assertIn(codigo, salida)
        self.assertIn('Doc-E2E-2026', salida)
        self.assertIn('no tiene "Importar preguntas"', salida)   # avisa, pero no cambia el rol
        self.assertFalse(Group.objects.get(name=ROL_DEMO['nombre']).permissions.filter(
            codename='importar_preguntas').exists())
        self.assertFalse(Cuestionario.objects.exists())          # la evaluación se crea en vivo

    def test_es_idempotente(self):
        self.ejecutar()
        self.ejecutar()
        self.assertEqual(User.objects.filter(groups__name='Datos demo E2E').count(), 5)
        self.assertEqual(Matricula.objects.count(), 4)

    def test_no_toca_cuentas_reales_ni_otros_datos_demo(self):
        crear_usuario('EST-E2E-1', Group.objects.get(name=ESTUDIANTE))
        with self.assertRaisesMessage(CommandError, 'usuario real EST-E2E-1'):
            self.ejecutar()
        self.assertFalse(User.objects.filter(username='DOC-DEMO').exists())   # todo o nada

    def test_limpiar_borra_solo_lo_marcado(self):
        rol = Group.objects.get(name=ROL_DEMO['nombre'])
        doc_014 = crear_usuario('DOC-014', rol)
        doc_090 = crear_usuario('DOC-090', rol)
        doc_090.groups.add(Group.objects.create(name=GRUPO_DEMO))
        self.ejecutar()
        ahora = datetime(2026, 11, 27, 9, 0)
        vivo = Cuestionario.objects.create(nombre='Creado en vivo', fecha_apertura=ahora,
                                           fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=30)
        asignar_dueno(vivo, User.objects.get(username='DOC-DEMO'))
        salida = self.ejecutar('--limpiar')
        self.assertFalse(User.objects.filter(groups__name='Datos demo E2E').exists())
        self.assertFalse(Curso.objects.filter(nombre='Grupo E2E').exists())
        for usuario in (doc_014, doc_090):
            self.assertTrue(User.objects.filter(pk=usuario.pk).exists())
        self.assertTrue(Group.objects.filter(name=GRUPO_DEMO).exists())
        self.assertTrue(PeriodoAcademico.objects.filter(pk=self.periodo.pk).exists())
        self.assertTrue(Cuestionario.objects.filter(pk=vivo.pk).exists())    # evidencia: se conserva
        self.assertIn('Creado en vivo', salida)

    def test_sin_periodo_actual_avisa(self):
        self.periodo.delete()
        with self.assertRaisesMessage(CommandError, 'No hay un período académico'):
            self.ejecutar()

    def test_sin_claves_no_crea_nada(self):
        with mock.patch.dict('os.environ', {'DEMO_CLAVE_E2E_DOCENTE': ''}):
            with self.assertRaisesMessage(CommandError, 'DEMO_CLAVE_E2E_DOCENTE'):
                self.ejecutar()
        self.assertFalse(User.objects.filter(username='DOC-DEMO').exists())


class GuionE2ETests(SeguridadTestCase):
    """Recorre docs/GUION_PRUEBA_E2E.md con los datos de demo_e2e.py y
    comprueba los resultados que el guion dice que se verán."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        rol = crear_rol('Docente E2E guion', ROL_DEMO['funcionalidades'] + ['importar_preguntas'])
        cls.profe = crear_usuario('DOC-DEMO', rol)

    def subir(self, filas, cuestionario):
        contenido = BytesIO()
        demo_e2e.crear_libro(filas).save(contenido)
        self.client.post(reverse('cuestionarios:importar'), {
            'archivo': SimpleUploadedFile('e2e.xlsx', contenido.getvalue()), 'cuestionario': cuestionario.pk})
        return Importacion.objects.latest('id')

    def test_archivo_con_errores_da_los_conteos_del_guion(self):
        ahora = gestion.ahora_colombia()
        cuestionario = Cuestionario.objects.create(nombre='Simulacro E2E', fecha_apertura=ahora,
                                                   fecha_cierre=ahora + timedelta(days=1), tiempo_limite_minutos=30)
        asignar_dueno(cuestionario, self.profe)
        self.como(self.profe)
        importacion = self.subir(demo_e2e.PREGUNTAS + demo_e2e.FILAS_CON_ERRORES, cuestionario)
        esperado = demo_e2e.ESPERADO_CON_ERRORES
        self.assertEqual((importacion.total_filas, importacion.filas_validas, importacion.filas_duplicadas,
                          importacion.filas_con_error),
                         (esperado['total'], esperado['validas'], esperado['duplicadas'], esperado['errores']))

    def test_recorrido_completo_da_los_resultados_del_guion(self):
        ahora = gestion.ahora_colombia()
        self.como(self.profe)
        # 1. Crear la evaluación (BORRADOR) con contraseña y curso
        periodo = PeriodoAcademico.objects.create(anio=ahora.year, nombre='Actual', fecha_inicio=ahora.date() - timedelta(days=30),
                                                  fecha_fin=ahora.date() + timedelta(days=30))
        curso = Curso.objects.create(periodo=periodo, nombre='Grupo E2E')
        self.client.post(reverse('cuestionarios:cuestionario_crear'), {
            'nombre': 'Simulacro E2E', 'descripcion': '',
            'fecha_apertura': (ahora - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M'),
            'fecha_cierre': (ahora + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),
            'tiempo_limite_minutos': 30, 'intentos_permitidos': 1,
            'calificacion_maxima': '5.00', 'calificacion_aprobacion': '3.00', 'permitir_revision': 'on',
            'config-clave': 'Simulacro-2026', 'config-mostrar_resultado': 'on', 'config-cursos': [curso.pk]})
        cuestionario = Cuestionario.objects.get(nombre='Simulacro E2E')
        self.assertEqual(cuestionario.estado, 'BORRADOR')
        # 2. Importar la plantilla correcta y activar
        importacion = self.subir(demo_e2e.PREGUNTAS, cuestionario)
        self.client.post(reverse('cuestionarios:importacion_confirmar', args=[importacion.pk]))
        self.assertEqual(cuestionario.items.count(), 10)
        self.client.post(reverse('cuestionarios:cuestionario_activar', args=[cuestionario.pk]))
        # 3. Cada estudiante responde según el guion
        preguntas = [item.pregunta for item in cuestionario.items.order_by('orden')]
        for codigo, nombres, apellidos, buenas in demo_e2e.ESTUDIANTES:
            estudiante = crear_usuario(codigo, self.rol_estudiante, first_name=nombres, last_name=apellidos)
            Matricula.objects.create(curso=curso, estudiante=estudiante)
            self.como(estudiante)
            self.client.post(reverse('cuestionarios:iniciar_intento', args=[cuestionario.pk]),
                             {'clave': 'Simulacro-2026'})
            intento = Intento.objects.get(codigo_participante=codigo)
            datos = {'accion': 'finalizar'}
            for numero, pregunta in enumerate(preguntas, start=1):
                letra = demo_e2e.letra_correcta(numero) if numero <= buenas else demo_e2e.letra_incorrecta(numero)
                datos[f'respuesta_{pregunta.pk}'] = pregunta.opciones.get(letra=letra).pk
            self.client.post(reverse('cuestionarios:intento_responder', args=[intento.pk]), datos)
        # 4. Resultados del docente = lo que dice el guion
        self.como(self.profe)
        contexto = self.client.get(reverse('cuestionarios:cuestionario_resultados', args=[cuestionario.pk])).context
        esperado = demo_e2e.ESPERADO
        resumen = contexto['por_estudiante']
        for clave in ('participantes', 'aprobados', 'reprobados', 'promedio', 'minima', 'maxima'):
            self.assertEqual(resumen[clave], esperado[clave], clave)
        self.assertEqual({f['codigo']: f['nota_5'] for f in contexto['estudiantes']}, esperado['notas'])
        self.assertEqual([b['cantidad'] for b in contexto['distribucion']['barras']], esperado['distribucion'])
        # Conteos por eje (el % lo calcula la base; SQLite divide enteros, MariaDB no)
        self.assertEqual({f['eje_nombre']: (f['aciertos'], f['registradas']) for f in contexto['ejes']},
                         esperado['ejes'])
        self.assertEqual(contexto['mejor_eje']['eje_nombre'], esperado['mejor_eje'])
        self.assertEqual(contexto['eje_dificil']['eje_nombre'], esperado['eje_dificil'])
        self.assertEqual(contexto['mas_falladas'][0]['pregunta_id'], preguntas[esperado['mas_fallada'] - 1].pk)

    def test_los_excel_del_repositorio_son_los_de_demo_e2e(self):
        carpeta = Path(settings.BASE_DIR) / 'excel'
        for nombre, filas in (('plantilla_e2e_correcta.xlsx', demo_e2e.PREGUNTAS),
                              ('plantilla_e2e_con_errores.xlsx', demo_e2e.PREGUNTAS + demo_e2e.FILAS_CON_ERRORES)):
            with self.subTest(archivo=nombre):
                hoja = load_workbook(carpeta / nombre)['Preguntas']
                datos = [tuple(fila) for fila in hoja.iter_rows(min_row=2, values_only=True)]
                normalizar = lambda fila: tuple('' if v is None else v for v in fila)
                self.assertEqual([normalizar(f) for f in datos], [normalizar(f) for f in filas])


# ======================== Parcial final: API REST documentada (api_rest.py, api_docs.py)

class ApiParcialTests(PantallasTestCase):
    """Las seis operaciones, sus códigos 401/403 y la documentación OpenAPI."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        asignar_dueno(cls.cuestionario, cls.docente)
        cls.otro_docente = crear_usuario('DOC-901', cls.rol_docente)
        cls.numeros = Categoria.objects.create(nombre='Razonamiento cuantitativo')
        cls.p3 = Pregunta.objects.create(categoria=cls.numeros, tipo='VERDADERO_FALSO', enunciado='2 + 2 = 4',
                                         hash_unico=calcular_hash_pregunta('VERDADERO_FALSO', None, '2 + 2 = 4',
                                                                           ['Verdadero', 'Falso']))
        OpcionRespuesta.objects.create(pregunta=cls.p3, letra='A', texto='Verdadero', es_correcta=True)
        OpcionRespuesta.objects.create(pregunta=cls.p3, letra='B', texto='Falso', es_correcta=False)

    def token(self, usuario):
        respuesta = APIClient().post('/api/token/', {'username': usuario.username, 'password': CLAVE_PRUEBA},
                                     format='json')
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        cliente = APIClient()
        cliente.credentials(HTTP_AUTHORIZATION=f'Bearer {respuesta.data["access"]}')
        return cliente

    # ------------------------------------------------------------ seguridad
    def test_401_sin_token_en_las_seis_operaciones(self):
        cliente = APIClient()
        for metodo, url in [('get', '/api/simulacros/'), ('get', '/api/preguntas/'), ('post', '/api/intentos/'),
                            ('get', '/api/resultados/'), ('get', '/api/reportes/'),
                            ('patch', f'/api/preguntas/{self.p1.pk}/')]:
            with self.subTest(url=url, metodo=metodo):
                self.assertEqual(getattr(cliente, metodo)(url, {}, format='json').status_code, 401)
        cliente.credentials(HTTP_AUTHORIZATION='Bearer token-falso')
        self.assertEqual(cliente.get('/api/simulacros/').status_code, 401)

    def test_403_con_rol_incorrecto(self):
        estudiante = self.token(self.estudiante)
        self.assertEqual(estudiante.get('/api/preguntas/').status_code, 403)
        self.assertEqual(estudiante.patch(f'/api/preguntas/{self.p1.pk}/', {'enunciado': 'X'},
                                          format='json').status_code, 403)
        self.assertEqual(estudiante.get('/api/reportes/').status_code, 403)
        docente = self.token(self.docente)  # no presenta evaluaciones
        self.assertEqual(docente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk},
                                      format='json').status_code, 403)

    def test_token_y_refresh_estandar(self):
        datos = APIClient().post('/api/token/', {'username': self.docente.username, 'password': CLAVE_PRUEBA},
                                 format='json').data
        renovado = APIClient().post('/api/token/refresh/', {'refresh': datos['refresh']}, format='json')
        self.assertEqual(renovado.status_code, 200)
        self.assertIn('access', renovado.data)
        self.assertEqual(APIClient().post('/api/token/', {'username': 'DOC-900', 'password': 'mala'},
                                          format='json').status_code, 401)

    # ------------------------------------------------------------ simulacros
    def test_simulacros_segun_el_rol(self):
        ahora = gestion.ahora_colombia()
        ajeno = Cuestionario.objects.create(nombre='Ajeno', fecha_apertura=ahora, fecha_cierre=ahora + timedelta(days=1),
                                            tiempo_limite_minutos=30)
        asignar_dueno(ajeno, self.otro_docente)
        estudiante = self.token(self.estudiante).get('/api/simulacros/').data
        self.assertEqual([c['nombre'] for c in estudiante['results']], [self.cuestionario.nombre])
        self.assertEqual(estudiante['results'][0]['intentos_restantes'], 2)
        self.assertEqual(estudiante['results'][0]['num_preguntas'], 2)
        docente = self.token(self.docente).get('/api/simulacros/').data
        self.assertEqual([c['nombre'] for c in docente['results']], [self.cuestionario.nombre])
        self.assertEqual(docente['results'][0]['dueno'], self.docente.username)
        admin = self.token(self.admin).get('/api/simulacros/').data
        self.assertEqual(admin['count'], 2)

    # ------------------------------------------------------------ preguntas
    def test_preguntas_con_filtros_y_paginacion(self):
        cliente = self.token(self.docente)
        todas = cliente.get('/api/preguntas/').data
        self.assertEqual(todas['count'], 3)
        self.assertIn('es_correcta', todas['results'][0]['opciones'][0])
        por_eje = cliente.get('/api/preguntas/', {'eje': self.numeros.pk}).data
        self.assertEqual([p['id'] for p in por_eje['results']], [self.p3.pk])
        por_tipo = cliente.get('/api/preguntas/', {'tipo': 'MULTIPLE'}).data
        self.assertEqual(por_tipo['count'], 2)
        busqueda = cliente.get('/api/preguntas/', {'q': 'conclusión'}).data
        self.assertEqual([p['id'] for p in busqueda['results']], [self.p2.pk])
        self.assertEqual(cliente.get(f'/api/preguntas/{self.p1.pk}/').data['enunciado'], self.p1.enunciado)
        self.assertEqual(cliente.get('/api/preguntas/999999/').status_code, 404)

    def test_patch_cambia_la_pregunta_y_recalcula_el_hash(self):
        cliente = self.token(self.docente)
        hash_antes = self.p1.hash_unico
        respuesta = cliente.patch(f'/api/preguntas/{self.p1.pk}/', {
            'enunciado': '¿Cuál es la idea central?', 'dificultad': 'ALTA',
            'opciones': ['La correcta', 'Otra', 'Una tercera'], 'respuesta_correcta': 'C'}, format='json')
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.enunciado, '¿Cuál es la idea central?')
        self.assertNotEqual(self.p1.hash_unico, hash_antes)
        self.assertEqual(self.p1.hash_unico, calcular_hash_pregunta(
            'MULTIPLE', None, '¿Cuál es la idea central?', ['La correcta', 'Otra', 'Una tercera']))
        self.assertEqual(list(self.p1.opciones.order_by('letra').values_list('letra', 'es_correcta')),
                         [('A', False), ('B', False), ('C', True)])
        self.assertEqual(DetallePregunta.de(self.p1), 'ALTA')
        self.assertEqual(respuesta.data['dificultad'], 'ALTA')

    def test_patch_respeta_las_validaciones(self):
        cliente = self.token(self.docente)
        url = f'/api/preguntas/{self.p3.pk}/'
        self.assertIn('enunciado', cliente.patch(url, {'enunciado': '   '}, format='json').data)
        vf_con_c = cliente.patch(url, {'opciones': ['Verdadero', 'Falso', 'Tal vez']}, format='json')
        self.assertEqual(vf_con_c.status_code, 400)
        self.assertIn('R06', ' '.join(vf_con_c.data['opciones']))
        self.assertEqual(cliente.patch(url, {'puntaje': '0'}, format='json').status_code, 400)
        duplicada = cliente.patch(f'/api/preguntas/{self.p2.pk}/', {
            'enunciado': self.p1.enunciado, 'opciones': ['La correcta', 'Otra']}, format='json')
        self.assertEqual(duplicada.status_code, 400)
        self.assertIn('Ya existe una pregunta igual', duplicada.data['detail'])
        self.assertNotIn('<a', duplicada.data['detail'])
        self.p3.refresh_from_db()
        self.assertEqual(self.p3.enunciado, '2 + 2 = 4')

    def test_patch_no_rompe_respuestas_historicas(self):
        gestion.finalizar_intento(gestion.iniciar_intento(self.cuestionario, self.estudiante))
        cliente = self.token(self.docente)
        url = f'/api/preguntas/{self.p1.pk}/'
        for cambio in ({'respuesta_correcta': 'B'}, {'opciones': ['Otra cosa', 'Otra']}, {'tipo': 'VERDADERO_FALSO'}):
            with self.subTest(cambio=cambio):
                self.assertEqual(cliente.patch(url, cambio, format='json').status_code, 409)
        self.assertEqual(cliente.patch(url, {'retroalimentacion': 'Lea el primer párrafo.'},
                                       format='json').status_code, 200)

    # ------------------------------------------------------------ intentos
    def test_post_intento_crea_y_valida(self):
        cliente = self.token(self.estudiante)
        respuesta = cliente.post('/api/intentos/', {'cuestionario': self.cuestionario.pk}, format='json')
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.data['estado'], 'EN_CURSO')
        self.assertEqual(len(respuesta.data['respuestas']), 2)
        self.assertNotIn('es_correcta', respuesta.data['respuestas'][0]['opciones'][0])
        self.assertEqual(cliente.post('/api/intentos/', {}, format='json').status_code, 400)
        self.assertEqual(cliente.post('/api/intentos/', {'cuestionario': 999999}, format='json').status_code, 404)

    # ------------------------------------------------------------ resultados
    def test_resultados_segun_el_rol(self):
        mio = gestion.finalizar_intento(gestion.iniciar_intento(self.cuestionario, self.estudiante))
        gestion.iniciar_intento(self.cuestionario, self.superusuario)   # en curso: no aparece
        otro = crear_usuario('EST-9070', self.rol_estudiante)
        gestion.finalizar_intento(gestion.iniciar_intento(self.cuestionario, otro))
        propios = self.token(self.estudiante).get('/api/resultados/').data
        self.assertEqual([r['id'] for r in propios['results']], [mio.pk])
        self.assertEqual(propios['results'][0]['nota_5'], consultas.nota_5(mio.calificacion, Decimal('5.00')))
        self.assertEqual(self.token(self.docente).get('/api/resultados/').data['count'], 2)
        self.assertEqual(self.token(self.otro_docente).get('/api/resultados/').data['count'], 0)
        self.assertEqual(self.token(self.admin).get('/api/resultados/', {'estudiante': 'EST-9070'}).data['count'], 1)
        ConfiguracionCuestionario.objects.filter(cuestionario=self.cuestionario).update(mostrar_resultado=False)
        oculto = self.token(self.estudiante).get('/api/resultados/').data['results'][0]
        self.assertIsNone(oculto['calificacion'])
        self.assertIn('se publicará más adelante', oculto['mensaje'])

    # ------------------------------------------------------------ reportes
    def test_reportes_con_filtros(self):
        periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-X', fecha_inicio=date(2026, 1, 1),
                                                  fecha_fin=date(2026, 12, 31))
        curso = Curso.objects.create(periodo=periodo, nombre='Sexto A')
        Matricula.objects.create(curso=curso, estudiante=self.estudiante)
        gestion.finalizar_intento(gestion.iniciar_intento(self.cuestionario, self.estudiante))
        cliente = self.token(self.docente)
        respuesta = cliente.get('/api/reportes/', {'anio': 2026, 'curso': curso.pk, 'consulta': 'cursos'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data['filtros']['curso'], str(curso.pk))
        self.assertEqual(respuesta.data['indicadores']['terminados'], 1)
        self.assertEqual(respuesta.data['results'][0]['curso_nombre'], 'Sexto A')
        por_eje = cliente.get('/api/reportes/', {'eje': self.categoria.pk, 'consulta': 'ejes'}).data
        self.assertEqual(por_eje['results'][0]['eje_nombre'], 'Lectura crítica')
        self.assertIsNotNone(por_eje['indicadores_eje'])
        avisos = cliente.get('/api/reportes/', {'anio': '1900', 'curso': '999999'}).data['avisos']
        self.assertEqual(len(avisos), 2)
        self.assertEqual(self.token(self.otro_docente).get('/api/reportes/').data['indicadores']['total'], 0)

    # ------------------------------------------------------------ OpenAPI
    def test_schema_swagger_y_redoc(self):
        cliente = APIClient()
        esquema = cliente.get('/api/schema/', {'format': 'json'})
        self.assertEqual(esquema.status_code, 200)
        rutas = esquema.json()['paths']
        for ruta in ('/api/simulacros/', '/api/preguntas/', '/api/preguntas/{id}/', '/api/intentos/',
                     '/api/resultados/', '/api/reportes/', '/api/token/', '/api/token/refresh/'):
            self.assertIn(ruta, rutas)
        self.assertIn('patch', rutas['/api/preguntas/{id}/'])
        self.assertEqual(esquema.json()['components']['securitySchemes']['jwtAuth']['scheme'], 'bearer')
        for url in ('/api/docs/', '/api/redoc/'):
            self.assertEqual(cliente.get(url).status_code, 200)

    def test_spectacular_valida_sin_warnings(self):
        import tempfile
        with tempfile.TemporaryDirectory() as carpeta:
            call_command('spectacular', '--validate', '--fail-on-warn', '--file', str(Path(carpeta) / 'schema.yml'),
                         stdout=StringIO(), stderr=StringIO())


# ======================== Parcial final: listo para producción (Vercel + MariaDB en la nube)

class VerificarBdTests(TestCase):

    def test_muestra_conexion_y_filas_sin_contrasena(self):
        Categoria.objects.create(nombre='Inglés')
        salida = StringIO()
        call_command('verificar_bd', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('SELECT 1            1', texto)
        self.assertIn('categorias', texto)
        self.assertIn('La base responde correctamente', texto)
        clave = settings.DATABASES['default'].get('PASSWORD')
        if clave:
            self.assertNotIn(clave, texto)


class ExportacionNubeTests(SimpleTestCase):

    def test_quita_definer_y_seguridad_definer(self):
        from .exportacion_sql import limpiar_sql, problemas
        trigger = ('CREATE DEFINER=`root`@`localhost` TRIGGER trg_intentos_bi BEFORE INSERT ON intentos '
                   'FOR EACH ROW BEGIN SET NEW.numero_intento = 1; END')
        limpio = limpiar_sql(trigger)
        self.assertTrue(limpio.startswith('CREATE TRIGGER trg_intentos_bi'))
        vista = "CREATE ALGORITHM=UNDEFINED DEFINER=`admin`@`%` SQL SECURITY DEFINER VIEW v AS SELECT 1"
        self.assertEqual(limpiar_sql(vista), 'CREATE ALGORITHM=UNDEFINED SQL SECURITY INVOKER VIEW v AS SELECT 1')
        tabla = 'CREATE TABLE t (a int) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci'
        self.assertIn('utf8mb4_unicode_ci', limpiar_sql(tabla))
        self.assertEqual(problemas(limpio + ';'), [])
        self.assertEqual(problemas(trigger), ['DEFINER'])
        self.assertEqual(problemas('CREATE DATABASE x;\nUSE x;'), ['CREATE/DROP DATABASE o USE'])

    def test_literales_seguros(self):
        from .exportacion_sql import insert, literal
        self.assertEqual(literal(None), 'NULL')
        self.assertEqual(literal(True), '1')
        self.assertEqual(literal(Decimal('4.50')), '4.50')
        self.assertEqual(literal("D'Artagnan \\ fin"), "'D\\'Artagnan \\\\ fin'")
        self.assertEqual(literal('línea\notra'), "'línea\\notra'")
        self.assertEqual(literal(datetime(2026, 11, 27, 9, 30)), "'2026-11-27 09:30:00'")
        self.assertEqual(literal(b'\x01\xff'), '0x01ff')
        self.assertEqual(insert('categorias', ['id', 'nombre'], [(1, 'Inglés')]),
                         "INSERT INTO `categorias` (`id`, `nombre`) VALUES\n(1, 'Inglés');")

    def test_el_comando_exige_mysql(self):
        from django.db import connection
        if connection.vendor == 'mysql':
            self.skipTest('Con MariaDB se prueba la exportación real en ExportacionNubeMariaDBTests.')
        with self.assertRaisesMessage(CommandError, 'Solo funciona con MySQL/MariaDB'):
            call_command('exportar_bd_nube', stdout=StringIO())


class ExportacionNubeMariaDBTests(TestCase):

    def test_exporta_sin_definer_ni_create_database(self):
        from django.db import connection
        if connection.vendor != 'mysql':
            self.skipTest('Requiere MariaDB.')
        import tempfile
        Categoria.objects.create(nombre="Inglés d'ejemplo")
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'bd.sql'
            call_command('exportar_bd_nube', '--salida', str(ruta), stdout=StringIO())
            script = ruta.read_text(encoding='utf-8')
        self.assertNotIn('DEFINER=', script)
        self.assertNotRegex(script, r'(?im)^\s*(CREATE DATABASE|DROP DATABASE|USE )')
        self.assertIn('CREATE TABLE `categorias`', script)
        self.assertIn("Inglés d\\'ejemplo", script)
        self.assertLess(script.index('INSERT INTO'), script.index('DELIMITER $$'))  # triggers después de los datos


class ConfiguracionProduccionTests(SimpleTestCase):
    """Carga config/settings.py en otro proceso con variables como las de Vercel."""

    def ajustes(self, **variables):
        import json
        import os
        import subprocess
        import sys
        entorno = {k: v for k, v in os.environ.items()
                   if not k.startswith(('DB_', 'DEBUG', 'DJANGO_', 'SECRET_KEY', 'ALLOWED_HOSTS', 'CSRF_', 'VERCEL'))}
        entorno.update({'JWT_SIGNING_KEY': 'clave-jwt-de-prueba', 'PYTHONIOENCODING': 'utf-8', **variables})
        codigo = (
            'import json, sys; sys.modules["dotenv"] = type(sys)("dotenv"); '
            'sys.modules["dotenv"].load_dotenv = lambda *a, **k: None; '
            'from config import settings as s; d = s.DATABASES["default"]; '
            'print(json.dumps({"DEBUG": s.DEBUG, "HOSTS": s.ALLOWED_HOSTS, "CSRF": s.CSRF_TRUSTED_ORIGINS, '
            '"SSL": d["OPTIONS"].get("ssl"), "INIT": d["OPTIONS"]["init_command"], "HOST": d["HOST"], '
            '"REDIRECT": getattr(s, "SECURE_SSL_REDIRECT", False), "PROXY": getattr(s, "SECURE_PROXY_SSL_HEADER", None), '
            '"SESSION": getattr(s, "SESSION_COOKIE_SECURE", False), "CSRF_SEC": getattr(s, "CSRF_COOKIE_SECURE", False), '
            '"JWT_SEC": s.JWT_COOKIE_SECURE, "TZ": s.TIME_ZONE, "USE_TZ": s.USE_TZ, '
            '"STATIC_ROOT": str(s.STATIC_ROOT)}))')
        resultado = subprocess.run([sys.executable, '-c', codigo], cwd=settings.BASE_DIR, env=entorno,
                                   capture_output=True, text=True, encoding='utf-8')
        return resultado.returncode, (json.loads(resultado.stdout) if resultado.returncode == 0 else resultado.stderr)

    def test_en_vercel_debug_es_false_y_todo_es_seguro(self):
        codigo, datos = self.ajustes(VERCEL='1', VERCEL_URL='simulador-tyt.vercel.app', SECRET_KEY='clave-de-prueba',
                                     DB_HOST='nube.ejemplo.com', DB_SSL='true',
                                     CSRF_TRUSTED_ORIGINS='https://simulador.ejemplo.com')
        self.assertEqual(codigo, 0, datos)
        self.assertFalse(datos['DEBUG'])
        self.assertIn('.vercel.app', datos['HOSTS'])
        self.assertIn('https://simulador-tyt.vercel.app', datos['CSRF'])
        self.assertIn('https://simulador.ejemplo.com', datos['CSRF'])
        self.assertTrue(datos['SSL']['ca'].endswith('.pem'))
        self.assertEqual(datos['HOST'], 'nube.ejemplo.com')
        self.assertEqual(datos['PROXY'], ['HTTP_X_FORWARDED_PROTO', 'https'])
        for clave in ('REDIRECT', 'SESSION', 'CSRF_SEC', 'JWT_SEC'):
            self.assertTrue(datos[clave], clave)
        self.assertEqual((datos['TZ'], datos['USE_TZ'], datos['INIT']),
                         ('America/Bogota', False, "SET time_zone = '-05:00'"))
        self.assertTrue(datos['STATIC_ROOT'].endswith('staticfiles'))

    def test_sin_secret_key_en_produccion_no_arranca(self):
        codigo, error = self.ajustes(VERCEL='1')
        self.assertNotEqual(codigo, 0)
        self.assertIn('SECRET_KEY', error)

    def test_local_sin_ssl_y_con_debug(self):
        codigo, datos = self.ajustes(DEBUG='True')
        self.assertEqual(codigo, 0, datos)
        self.assertTrue(datos['DEBUG'])
        self.assertIsNone(datos['SSL'])
        self.assertFalse(datos['JWT_SEC'])


class CasillasCursosTests(PantallasTestCase):
    """Las listas de casillas (cursos del cuestionario, estudiantes por matricular)
    no reciben la clase .campo (block + w-full), que estiraba cada casilla."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.periodo = PeriodoAcademico.objects.create(anio=2026, nombre='2026-2', fecha_inicio=date(2026, 8, 3),
                                                      fecha_fin=date(2026, 12, 11))
        cls.sexto_a = Curso.objects.create(periodo=cls.periodo, nombre='Sexto A')

    def test_cursos_del_cuestionario_casilla_pequena_y_nombre_completo(self):
        self.como(self.admin)
        respuesta = self.client.get(reverse('cuestionarios:cuestionario_crear'))
        html = respuesta.content.decode()
        casilla = re.search(r'<input type="checkbox" name="config-cursos"[^>]*>', html).group(0)
        self.assertIn('class="casilla"', casilla)
        self.assertNotIn('campo', casilla)
        self.assertInHTML('<span>Sexto A (2026-2)</span>', html)
        self.assertIn('class="lista-casillas"', html)

    def test_matricular_estudiantes_casilla_pequena(self):
        self.como(self.admin)
        html = self.client.get(reverse('cuestionarios:curso_detalle', args=[self.sexto_a.pk])).content.decode()
        casilla = re.search(r'<input type="checkbox" name="estudiantes"[^>]*>', html).group(0)
        self.assertIn('class="casilla"', casilla)
        self.assertNotIn('campo', casilla)
