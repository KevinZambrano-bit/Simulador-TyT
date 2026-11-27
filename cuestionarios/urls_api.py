"""URLs de la API (se incluyen bajo /api/ en config/urls.py)."""
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from rest_framework.routers import SimpleRouter

from . import api, api_docs, api_rest  # noqa: F401  (api_docs documenta las vistas de api.py)

router = SimpleRouter()
router.register('usuarios', api.UsuarioViewSet, basename='api-usuario')
router.register('roles', api.RolViewSet, basename='api-rol')
router.register('cuestionarios', api.CuestionarioViewSet, basename='api-cuestionario')
router.register('estudiante/cuestionarios', api.EstudianteCuestionarioViewSet, basename='api-estudiante-cuestionario')
router.register('intentos', api.IntentoViewSet, basename='api-intento')
# Parcial final (cuestionarios/api_rest.py)
router.register('simulacros', api_rest.SimulacroViewSet, basename='api-simulacro')
router.register('preguntas', api_rest.PreguntaViewSet, basename='api-pregunta')
router.register('resultados', api_rest.ResultadoViewSet, basename='api-resultado')

urlpatterns = [
    path('auth/login/', api.LoginView.as_view(), name='api-login'),
    path('auth/refresh/', api.RenovarView.as_view(), name='api-refresh'),
    path('auth/logout/', api.LogoutView.as_view(), name='api-logout'),
    path('auth/yo/', api.YoView.as_view(), name='api-yo'),
    # Mismo login y renovación, con los nombres estándar de SimpleJWT (botón Authorize de Swagger)
    path('token/', api.LoginView.as_view(), name='api-token'),
    path('token/refresh/', api.RenovarView.as_view(), name='api-token-refresh'),
    path('reportes/', api_rest.ReportesAPIView.as_view(), name='api-reportes'),
    # Documentación OpenAPI
    path('schema/', SpectacularAPIView.as_view(), name='api-schema'),
    path('docs/', SpectacularSwaggerView.as_view(url_name='api-schema'), name='api-docs'),
    path('redoc/', SpectacularRedocView.as_view(url_name='api-schema'), name='api-redoc'),
] + router.urls
