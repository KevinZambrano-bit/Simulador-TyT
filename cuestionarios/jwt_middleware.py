"""
Middleware de autenticación del frontend con JWT en cookies.

En cada petición (salvo /admin/ y /api/):

  1. Lee la cookie del access token y lo valida con SimpleJWT (firma y
     vencimiento). Si es válido y la cuenta sigue activa -> request.user.
  2. Si el access venció (o falta) pero el refresh es válido, renueva el par
     con RenovarSerializer (rotación + lista negra del refresh anterior) y
     deja los tokens nuevos para escribirlos en las cookies de la respuesta.
  3. Si nada sirve, el usuario queda anónimo y se borran las cookies.

La sesión de Django NO autentica fuera de /admin/: aunque exista una sesión,
sin JWT válido el usuario es anónimo. /api/ se autentica en DRF con la
cabecera Authorization, nunca con estas cookies (así la API no depende de CSRF).
"""
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from .autenticacion_jwt import RenovarSerializer, borrar_cookies, poner_cookies, usuario_del_token

RUTAS_CON_SESION = ('/admin/',)
RUTAS_API = ('/api/',)


class JWTCookieMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.jwt_nuevos = None    # tokens renovados que hay que guardar
        request.jwt_borrar = False   # cookies inválidas que hay que borrar
        if request.path.startswith(RUTAS_CON_SESION):
            return self.get_response(request)  # el admin usa su sesión
        if request.path.startswith(RUTAS_API):
            request.user = AnonymousUser()     # DRF autentica con la cabecera
            return self.get_response(request)

        request.user = self.autenticar(request) or AnonymousUser()
        respuesta = self.get_response(request)

        # Si la vista ya escribió las cookies (login, logout, cambio de
        # contraseña), se respeta lo que hizo.
        if settings.JWT_COOKIE_ACCESS in respuesta.cookies:
            return respuesta
        if request.jwt_nuevos:
            poner_cookies(respuesta, request.jwt_nuevos)
        elif request.jwt_borrar:
            borrar_cookies(respuesta)
        return respuesta

    def autenticar(self, request):
        access = request.COOKIES.get(settings.JWT_COOKIE_ACCESS)
        refresh = request.COOKIES.get(settings.JWT_COOKIE_REFRESH)
        if not access and not refresh:
            return None

        if access:
            try:
                usuario = usuario_del_token(AccessToken(access))
            except TokenError:
                usuario = None  # vencido, alterado o firmado con otra clave
            if usuario:
                return usuario

        if refresh:
            serializer = RenovarSerializer(data={'refresh': refresh})
            try:
                if serializer.is_valid():
                    tokens = serializer.validated_data
                    usuario = usuario_del_token(AccessToken(tokens['access']))
                    if usuario:
                        request.jwt_nuevos = tokens
                        return usuario
            except (TokenError, APIException):
                pass  # refresh vencido, en lista negra o cuenta desactivada

        request.jwt_borrar = True
        return None
