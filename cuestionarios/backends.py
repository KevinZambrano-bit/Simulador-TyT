"""
Backend de autenticación y de permisos.

Autenticación: entrar con el usuario (código, ej. EST-2031) o con el correo
institucional. Django no exige que el correo sea único. Si un correo
coincide con más de una cuenta, no se deja entrar con él (habría que adivinar
cuál es); la pantalla de usuarios (M04) valida que no se repita.

Permisos: user.has_perm() solo cuenta los permisos de grupos que son roles
ACTIVOS (Group con RolSistema.activo = True). Si se desactiva el rol, sus
usuarios pierden todas sus funcionalidades en la siguiente petición.
"""
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission, User


def buscar_usuario(texto):
    """Usuario cuyo username o correo es `texto`, o None.

    No revisa la contraseña ni si está activo: lo usan el backend y el
    formulario de acceso (para avisar que la cuenta está inactiva).
    """
    texto = (texto or '').strip()
    if not texto:
        return None
    if '@' in texto:
        usuarios = User.objects.filter(email__iexact=texto)
    else:
        usuarios = User.objects.filter(username__iexact=texto)
    usuarios = list(usuarios[:2])
    return usuarios[0] if len(usuarios) == 1 else None


class UsuarioOCorreoBackend(ModelBackend):

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)
        if not username or password is None:
            return None
        usuario = buscar_usuario(username)
        if usuario is None:
            # Igual que ModelBackend: se calcula un hash para que la respuesta
            # tarde lo mismo exista o no el usuario.
            User().set_password(password)
            return None
        if usuario.check_password(password) and self.user_can_authenticate(usuario):
            return usuario
        return None

    def _get_group_permissions(self, user_obj):
        # Igual que ModelBackend, pero solo grupos que son roles activos.
        # Django guarda el resultado en user_obj._group_perm_cache, que dura
        # lo que dura el objeto (una petición).
        return Permission.objects.filter(group__user=user_obj, group__rol_sistema__activo=True)

    def _get_user_permissions(self, user_obj):
        # Los permisos se dan solo por rol, nunca sueltos a un usuario
        return Permission.objects.none()
