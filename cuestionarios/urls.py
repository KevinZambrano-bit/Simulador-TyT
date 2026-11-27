from django.urls import path

from . import views, views_academico as va, views_cuentas, views_cuestionarios as vc, views_reportes as vr

# Namespace: en plantillas y vistas se usa 'cuestionarios:nombre'
app_name = 'cuestionarios'

urlpatterns = [
    # M01 Acceso (públicas). El login entrega JWT en cookies; salir solo por POST.
    path('acceso/', views_cuentas.AccesoView.as_view(), name='acceso'),
    path('acceso/olvide-clave/', views_cuentas.OlvideClaveView.as_view(), name='olvide_clave'),
    path('salir/', views_cuentas.salir, name='salir'),

    # M02 Inicio: el panel depende de las funcionalidades del usuario
    path('', views_cuentas.inicio, name='inicio'),

    # M03 Mi perfil (incluye el cambio de contraseña)
    path('perfil/', views_cuentas.PerfilView.as_view(), name='perfil'),

    # M04 Usuarios, M05 Roles y permisos, M06 Configuración general
    path('usuarios/', views_cuentas.UsuarioListView.as_view(), name='usuario_lista'),
    path('usuarios/nuevo/', views_cuentas.UsuarioCreateView.as_view(), name='usuario_crear'),
    path('usuarios/<int:pk>/editar/', views_cuentas.UsuarioUpdateView.as_view(), name='usuario_editar'),
    path('usuarios/<int:pk>/estado/', views_cuentas.usuario_cambiar_estado, name='usuario_estado'),
    path('roles/', views_cuentas.RolListView.as_view(), name='roles'),
    path('roles/nuevo/', views_cuentas.RolCreateView.as_view(), name='rol_crear'),
    path('roles/<int:pk>/editar/', views_cuentas.RolUpdateView.as_view(), name='rol_editar'),
    path('roles/<int:pk>/estado/', views_cuentas.rol_cambiar_estado, name='rol_estado'),
    path('roles/<int:pk>/eliminar/', views_cuentas.rol_eliminar, name='rol_eliminar'),
    path('configuracion/', views_cuentas.ConfiguracionView.as_view(), name='configuracion'),

    # M13 Períodos y cursos (filtros de los reportes)
    path('periodos/', va.PeriodoListView.as_view(), name='periodo_lista'),
    path('periodos/nuevo/', va.PeriodoCreateView.as_view(), name='periodo_crear'),
    path('periodos/<int:pk>/editar/', va.PeriodoUpdateView.as_view(), name='periodo_editar'),
    path('cursos/nuevo/', va.CursoCreateView.as_view(), name='curso_crear'),
    path('cursos/<int:pk>/', va.CursoDetalleView.as_view(), name='curso_detalle'),
    path('cursos/<int:pk>/editar/', va.CursoUpdateView.as_view(), name='curso_editar'),
    path('matriculas/<int:pk>/quitar/', va.matricula_quitar, name='matricula_quitar'),

    # M07 Categorías y competencias
    path('categorias/', views.CategoriaListView.as_view(), name='categoria_lista'),
    path('categorias/nueva/', views.CategoriaCreateView.as_view(), name='categoria_crear'),
    path('categorias/<int:pk>/editar/', views.CategoriaUpdateView.as_view(), name='categoria_editar'),
    path('categorias/<int:pk>/estado/', views.categoria_cambiar_estado, name='categoria_estado'),

    # M08 Banco de preguntas
    path('preguntas/', views.PreguntaListView.as_view(), name='pregunta_lista'),
    path('preguntas/nueva/', views.PreguntaCreateView.as_view(), name='pregunta_crear'),
    path('preguntas/<int:pk>/', views.PreguntaDetailView.as_view(), name='pregunta_detalle'),
    path('preguntas/<int:pk>/editar/', views.PreguntaUpdateView.as_view(), name='pregunta_editar'),
    path('preguntas/<int:pk>/estado/', views.pregunta_cambiar_estado, name='pregunta_estado'),

    # M10 Cuestionarios
    path('cuestionarios/', vc.CuestionarioListView.as_view(), name='cuestionario_lista'),
    path('cuestionarios/nuevo/', vc.CuestionarioCreateView.as_view(), name='cuestionario_crear'),
    path('cuestionarios/<int:pk>/', vc.CuestionarioPreguntasView.as_view(), name='cuestionario_preguntas'),
    path('cuestionarios/<int:pk>/editar/', vc.CuestionarioUpdateView.as_view(), name='cuestionario_editar'),
    path('cuestionarios/<int:pk>/preguntas/agregar/', vc.cuestionario_agregar, name='cuestionario_agregar'),
    path('cuestionarios/<int:pk>/preguntas/<int:pregunta_id>/quitar/', vc.cuestionario_quitar,
         name='cuestionario_quitar'),
    path('cuestionarios/<int:pk>/preguntas/<int:pregunta_id>/mover/', vc.cuestionario_mover,
         name='cuestionario_mover'),
    path('cuestionarios/<int:pk>/preguntas/<int:pregunta_id>/puntaje/', vc.cuestionario_puntaje,
         name='cuestionario_puntaje'),
    path('cuestionarios/<int:pk>/activar/', vc.cuestionario_activar, name='cuestionario_activar'),
    path('cuestionarios/<int:pk>/desactivar/', vc.cuestionario_desactivar, name='cuestionario_desactivar'),
    path('cuestionarios/<int:pk>/iniciar/', vc.iniciar_intento_view, name='iniciar_intento'),
    path('cuestionarios/<int:pk>/resultados/', vr.resultados_cuestionario, name='cuestionario_resultados'),
    path('cuestionarios/<int:pk>/resultados/excel/', vr.resultados_cuestionario_exportar,
         name='cuestionario_resultados_excel'),
    path('intentos/<int:pk>/', vc.examen_view, name='examen'),
    path('intentos/<int:pk>/responder/', vc.intento_responder, name='intento_responder'),
    path('intentos/<int:pk>/resultado/', vc.resultado_view, name='resultado'),

    # M12 Consultas y reportes
    path('reportes/', vr.ReportesView.as_view(), name='reportes'),
    path('reportes/opciones/', vr.reportes_opciones, name='reportes_opciones'),
    path('reportes/exportar/<str:tipo>/', vr.reportes_exportar, name='reportes_exportar'),

    # M09 Importar Excel
    path('importaciones/', views.ImportacionListView.as_view(), name='importacion_lista'),
    path('importaciones/nueva/', views.importar, name='importar'),
    path('importaciones/plantilla/', views.descargar_plantilla, name='descargar_plantilla'),
    path('importaciones/<int:pk>/', views.ImportacionDetailView.as_view(), name='importacion_detalle'),
    path('importaciones/<int:pk>/confirmar/', views.importacion_confirmar, name='importacion_confirmar'),
    path('importaciones/<int:pk>/cancelar/', views.importacion_cancelar, name='importacion_cancelar'),
]
