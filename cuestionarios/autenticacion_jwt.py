"""
Piezas de JWT (SimpleJWT) que comparten la API y el frontend.

- emitir_tokens(usuario)      par access/refresh nuevo (login).
- RenovarSerializer           renovación que rechaza cuentas desactivadas.
- LoginSerializer             login de la API con el mensaje "Cuenta desactivada".
- JWTCuentaActivaAuthentication  autenticación de la API (cabecera Bearer).
- revocar_tokens(usuario)     pone en la lista negra todos sus refresh vigentes.
- poner_cookies / borrar_cookies  cookies HttpOnly del frontend.
"""
from django.conf import settings
from django.contrib.auth.models import User, update_last_login
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from .backends import buscar_usuario

CUENTA_DESACTIVADA = 'Cuenta desactivada. Comuníquese con la mesa de ayuda.'
CREDENCIALES_INCORRECTAS = 'Usuario o contraseña incorrectos.'


def emitir_tokens(usuario):
    """Crea un par nuevo. RefreshToken.for_user lo registra como
    OutstandingToken (así luego se puede poner en la lista negra)."""
    refresh = RefreshToken.for_user(usuario)
    update_last_login(None, usuario)
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


def usuario_del_token(token):
    """Usuario ACTIVO dueño del token, o None. Se consulta la base en cada
    petición: desactivar la cuenta invalida al instante sus tokens."""
    usuario_id = token.get(api_settings.USER_ID_CLAIM)
    if usuario_id is None:
        return None
    return User.objects.filter(**{api_settings.USER_ID_FIELD: usuario_id}, is_active=True).first()


def revocar_tokens(usuario):
    """Pone en la lista negra todos los refresh del usuario que sigan
    pendientes (al desactivarlo o al cambiar su contraseña)."""
    pendientes = OutstandingToken.objects.filter(user=usuario, blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create([BlacklistedToken(token=token) for token in pendientes],
                                         ignore_conflicts=True)


class LoginSerializer(TokenObtainPairSerializer):
    """POST /api/auth/login/. Acepta el usuario (código) o el correo, como el
    formulario de acceso, porque authenticate() usa el mismo backend."""
    default_error_messages = {'no_active_account': CREDENCIALES_INCORRECTAS}

    def validate(self, attrs):
        usuario = buscar_usuario(attrs.get(self.username_field))
        if usuario and not usuario.is_active and usuario.check_password(attrs.get('password', '')):
            raise AuthenticationFailed(CUENTA_DESACTIVADA, code='cuenta_desactivada')
        return super().validate(attrs)


class RenovarSerializer(TokenRefreshSerializer):
    """Renovación con rotación. Antes de renovar revisa en la base que la
    cuenta exista y siga activa (SimpleJWT lanza un error sin controlar si el
    usuario ya no existe)."""

    def validate(self, attrs):
        refresh = self.token_class(attrs['refresh'])  # valida firma, vencimiento y lista negra
        if usuario_del_token(refresh) is None:
            raise AuthenticationFailed(CUENTA_DESACTIVADA, code='cuenta_desactivada')
        return super().validate(attrs)


class JWTCuentaActivaAuthentication(JWTAuthentication):
    """Autenticación de la API: 'Authorization: Bearer <access>'."""

    def get_user(self, validated_token):
        if api_settings.USER_ID_CLAIM not in validated_token:
            raise InvalidToken('El token no identifica a ningún usuario.')
        usuario = User.objects.filter(
            **{api_settings.USER_ID_FIELD: validated_token[api_settings.USER_ID_CLAIM]}).first()
        if usuario is None:
            raise AuthenticationFailed('Usuario no encontrado.', code='user_not_found')
        if not usuario.is_active:
            raise AuthenticationFailed(CUENTA_DESACTIVADA, code='cuenta_desactivada')
        return usuario


# --------------------------------------------------------------- cookies

def poner_cookies(respuesta, tokens):
    """Guarda los tokens en cookies HttpOnly (JavaScript no las puede leer),
    SameSite=Lax y Secure fuera de DEBUG. Cada cookie dura lo que su token."""
    duracion = {
        settings.JWT_COOKIE_ACCESS: api_settings.ACCESS_TOKEN_LIFETIME,
        settings.JWT_COOKIE_REFRESH: api_settings.REFRESH_TOKEN_LIFETIME,
    }
    for nombre, valor in [(settings.JWT_COOKIE_ACCESS, tokens['access']),
                          (settings.JWT_COOKIE_REFRESH, tokens.get('refresh'))]:
        if valor:
            respuesta.set_cookie(
                nombre, valor, max_age=int(duracion[nombre].total_seconds()), httponly=True,
                secure=settings.JWT_COOKIE_SECURE, samesite=settings.JWT_COOKIE_SAMESITE, path='/')
    return respuesta


def borrar_cookies(respuesta):
    for nombre in (settings.JWT_COOKIE_ACCESS, settings.JWT_COOKIE_REFRESH):
        respuesta.delete_cookie(nombre, path='/', samesite=settings.JWT_COOKIE_SAMESITE)
    return respuesta
