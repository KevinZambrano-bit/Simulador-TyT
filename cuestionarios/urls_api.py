"""URLs de la API (se incluyen bajo /api/ en config/urls.py)."""
from django.urls import path
from rest_framework.routers import SimpleRouter

from . import api

router = SimpleRouter()
router.register('usuarios', api.UsuarioViewSet, basename='api-usuario')
router.register('roles', api.RolViewSet, basename='api-rol')
router.register('cuestionarios', api.CuestionarioViewSet, basename='api-cuestionario')
router.register('estudiante/cuestionarios', api.EstudianteCuestionarioViewSet, basename='api-estudiante-cuestionario')
router.register('intentos', api.IntentoViewSet, basename='api-intento')

urlpatterns = [
    path('auth/login/', api.LoginView.as_view(), name='api-login'),
    path('auth/refresh/', api.RenovarView.as_view(), name='api-refresh'),
    path('auth/logout/', api.LogoutView.as_view(), name='api-logout'),
    path('auth/yo/', api.YoView.as_view(), name='api-yo'),
] + router.urls
