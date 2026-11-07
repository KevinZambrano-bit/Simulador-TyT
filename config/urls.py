"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Administrador de Django: login por sesión, solo superusuarios (cuestionarios/admin.py)
    path("admin/", admin.site.urls),
    # API REST con JWT (cuestionarios/api.py)
    path("api/", include("cuestionarios.urls_api")),
    # Pantallas del simulador (Avance 4 en adelante)
    path("", include("cuestionarios.urls")),
]
