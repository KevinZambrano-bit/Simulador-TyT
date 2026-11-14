"""
Vistas de acceso, paneles de inicio y administración del sistema.

M01 Acceso       AccesoView (JWT en cookies), salir, OlvideClaveView
M02 Inicio       inicio (elige el panel según las funcionalidades),
                 PanelGestionView, PanelEstudianteView
M03 Mi perfil    PerfilView (datos + cambio de contraseña)
M04 Usuarios     UsuarioListView, UsuarioCreateView, UsuarioUpdateView,
                 usuario_cambiar_estado
M05 Roles        RolListView, RolCreateView, RolUpdateView, rol_cambiar_estado,
                 rol_eliminar
M06 Config.      ConfiguracionView (solo lectura, desde settings)

Autenticación: no hay sesión de Django. El login entrega los tokens JWT en
cookies HttpOnly y jwt_middleware.py los valida en cada petición. Las vistas
del banco de preguntas y de la importación siguen en views.py.
"""
from urllib.parse import urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.views import PasswordChangeView
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse, reverse_lazy
from django.utils import formats, timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, FormView, ListView, TemplateView, UpdateView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from evaluaciones import acceso

from . import gestion_cuestionarios as gestion, reglas
from .autenticacion_jwt import borrar_cookies, emitir_tokens, poner_cookies, revocar_tokens
from .context_processors import datos_sistema
from .cuentas_demo import CUENTAS_DEMO
from .forms_cuentas import AccesoForm, CambiarClaveForm, RolForm, UsuarioForm
from .funcionalidades import FUNCIONALIDADES
from .models import Categoria, Cuestionario, Importacion, Intento, Pregunta
from .permisos import (
    FUNCIONALIDADES_ESTUDIANTE, FUNCIONALIDADES_GESTION, ModuloRequeridoMixin, PermisoRequeridoMixin,
    modulo_de_url, permiso_requerido, rol_de, roles, tiene_acceso, tiene_alguna,
)
from .views import _volver

# Paleta categórica para la dona (orden fijo; el color sigue a la categoría)
COLORES_SERIE = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948']


# ------------------------------------------------------------ M01 Acceso

class AccesoView(FormView):
    """Login con usuario (o correo) y contraseña. Si es correcto, emite el
    par de tokens JWT y lo guarda en cookies HttpOnly. No crea sesión."""
    template_name = 'cuestionarios/acceso.html'
    form_class = AccesoForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.destino(request.user))
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request  # AuthenticationForm(request, data=...)
        return kwargs

    def form_valid(self, form):
        usuario = form.get_user()
        respuesta = redirect(self.destino(usuario))
        return poner_cookies(respuesta, emitir_tokens(usuario))

    def siguiente(self):
        return self.request.POST.get('next') or self.request.GET.get('next') or ''

    def destino(self, usuario):
        """Respeta ?next= solo si es del sitio y si el usuario puede entrar
        ahí; si no, lleva al inicio."""
        destino = self.siguiente()
        seguro = url_has_allowed_host_and_scheme(destino, allowed_hosts={self.request.get_host()},
                                                 require_https=self.request.is_secure())
        if destino and seguro:
            try:
                coincidencia = resolve(urlparse(destino).path)
            except Resolver404:
                coincidencia = None
            if coincidencia:
                modulo = modulo_de_url(coincidencia.url_name)
                if modulo is None or tiene_acceso(usuario, modulo):
                    return destino
        return reverse('cuestionarios:inicio')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['next'] = self.siguiente()
        if settings.DEBUG:
            existentes = set(User.objects.filter(
                username__in=[c['username'] for c in CUENTAS_DEMO]).values_list('username', flat=True))
            contexto['cuentas_demo'] = [c for c in CUENTAS_DEMO if c['username'] in existentes]
            contexto['mostrar_demo'] = True
        return contexto


@require_POST
def salir(request):
    """Cierra la sesión: el refresh va a la lista negra y se borran las
    cookies. El access que quede en otro lado vence en máximo 15 minutos."""
    refresh = request.COOKIES.get(settings.JWT_COOKIE_REFRESH)
    if refresh:
        try:
            RefreshToken(refresh).blacklist()
        except TokenError:
            pass  # ya vencido o ya en la lista negra
    request.session.flush()  # vistas previas de importación que quedaran
    respuesta = redirect('cuestionarios:acceso')
    return borrar_cookies(respuesta)


class OlvideClaveView(TemplateView):
    """No hay correo saliente configurado: se indica cómo pedir el cambio."""
    template_name = 'cuestionarios/olvide_clave.html'


# ------------------------------------------------------------ M02 Inicio

@permiso_requerido()  # solo exige estar autenticado
def inicio(request):
    """Muestra el panel que corresponde a las funcionalidades del usuario."""
    if tiene_alguna(request.user, FUNCIONALIDADES_GESTION):
        return PanelGestionView.as_view()(request)
    if tiene_alguna(request.user, FUNCIONALIDADES_ESTUDIANTE):
        return PanelEstudianteView.as_view()(request)
    rol = rol_de(request.user)
    return render(request, 'cuestionarios/panel_vacio.html', {
        'rol_inactivo': bool(rol and not rol.rol_sistema.activo), 'rol_usuario': rol})


def segmentos_dona(filas):
    """Arma los arcos SVG de la dona a partir de [(nombre, cantidad)].

    El círculo tiene r = 15.915 (perímetro 100), así cada porcentaje es
    directamente el largo del trazo. Las cifras se entregan como texto con
    punto decimal porque la plantilla las formatearía con coma (es-co).
    Más de 8 categorías: las menores se agrupan en "Otras".
    """
    filas = [(nombre, valor) for nombre, valor in filas if valor]
    total = sum(valor for _, valor in filas)
    if not total:
        return []
    if len(filas) > len(COLORES_SERIE):
        mayores = sorted(filas, key=lambda fila: -fila[1])[:len(COLORES_SERIE) - 1]
        otras = total - sum(valor for _, valor in mayores)
        filas = [fila for fila in filas if fila in mayores] + [('Otras', otras)]
    separacion = 0.8 if len(filas) > 1 else 0  # espacio blanco entre arcos
    segmentos, acumulado = [], 0.0
    for color, (nombre, valor) in zip(COLORES_SERIE, filas):
        porcentaje = valor * 100 / total
        largo = max(porcentaje - separacion, 0.1)
        segmentos.append({
            'nombre': nombre, 'valor': valor, 'porcentaje': round(porcentaje, 1), 'color': color,
            'trazo': f'{largo:.3f} {100 - largo:.3f}',
            'desfase': f'{25 - acumulado:.3f}',  # 25 = empieza arriba (12 en punto)
        })
        acumulado += porcentaje
    return segmentos


class PanelGestionView(PermisoRequeridoMixin, TemplateView):
    """Panel de quien gestiona algo. Cada bloque se muestra según sus
    permisos (perms.seguridad.* en la plantilla)."""
    permisos = FUNCIONALIDADES_GESTION
    template_name = 'cuestionarios/panel_gestion.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        multiple = Q(preguntas__tipo=Pregunta.Tipo.MULTIPLE)
        vf = Q(preguntas__tipo=Pregunta.Tipo.VERDADERO_FALSO)
        categorias = list(Categoria.objects.annotate(
            total=Count('preguntas'),
            multiple=Count('preguntas', filter=multiple),
            verdadero_falso=Count('preguntas', filter=vf),
            activas=Count('preguntas', filter=Q(preguntas__activa=True)),
        ))
        contexto['categorias'] = categorias
        contexto['totales'] = Pregunta.objects.aggregate(
            total=Count('id'),
            multiple=Count('id', filter=Q(tipo=Pregunta.Tipo.MULTIPLE)),
            verdadero_falso=Count('id', filter=Q(tipo=Pregunta.Tipo.VERDADERO_FALSO)),
            activas=Count('id', filter=Q(activa=True)),
        )
        contexto['dona'] = segmentos_dona([(c.nombre, c.total) for c in categorias])
        contexto['num_categorias'] = len(categorias)
        contexto['categorias_activas'] = sum(1 for c in categorias if c.activa)

        # order_by() quita el orden por defecto, que si no entraría al GROUP BY
        # Un docente solo cuenta sus cuestionarios e importaciones (admin: todos)
        visibles = acceso.cuestionarios_visibles(self.request.user)
        importaciones = Importacion.objects.filter(cuestionario__in=visibles)
        por_estado = dict(visibles.order_by().values_list('estado').annotate(n=Count('id')))
        contexto['cuestionarios_por_estado'] = [
            {'estado': valor, 'nombre': nombre, 'cantidad': por_estado.get(valor, 0)}
            for valor, nombre in Cuestionario.Estado.choices
        ]
        contexto['num_cuestionarios'] = sum(por_estado.values())
        disponibles = por_estado.get(Cuestionario.Estado.DISPONIBLE, 0)
        contexto['detalle_cuestionarios'] = f'{disponibles} disponible{"s" if disponibles != 1 else ""}'

        contexto['num_importaciones'] = importaciones.count()
        contexto['importaciones_pendientes'] = importaciones.filter(
            estado=Importacion.Estado.PENDIENTE).count()
        contexto['recientes'] = importaciones.select_related('cuestionario').order_by(
            '-fecha_importacion', '-id')[:5]

        contexto['num_usuarios'] = User.objects.count()
        contexto['usuarios_activos'] = User.objects.filter(is_active=True).count()
        return contexto


class PanelEstudianteView(PermisoRequeridoMixin, TemplateView):
    """Panel del estudiante: cuestionarios disponibles (presentar_evaluaciones)
    y sus intentos (ver_calificacion_propia).

    Solo ve SUS intentos: se filtran por codigo_participante = username
    (ver permisos.datos_participante).
    """
    permisos = FUNCIONALIDADES_ESTUDIANTE
    template_name = 'cuestionarios/panel_estudiante.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        codigo = self.request.user.username
        ahora = gestion.ahora_colombia()  # USE_TZ = False: hora de Colombia, igual que la base
        gestion.actualizar_estados(ahora)  # PROGRAMADO -> DISPONIBLE -> CERRADO según las fechas
        intentos = Intento.objects.filter(codigo_participante=codigo).select_related('cuestionario')
        usados = dict(intentos.order_by().values_list('cuestionario').annotate(n=Count('id')))

        # Misma ventana que el trigger R08: apertura <= ahora < cierre
        disponibles = list(Cuestionario.objects.filter(
            estado=Cuestionario.Estado.DISPONIBLE, fecha_apertura__lte=ahora, fecha_cierre__gt=ahora,
        ).annotate(num_preguntas=Count('items')).filter(num_preguntas__gt=0).order_by('fecha_cierre'))
        for cuestionario in disponibles:
            cuestionario.intentos_usados = usados.get(cuestionario.pk, 0)
            cuestionario.intentos_restantes = max(cuestionario.intentos_permitidos - cuestionario.intentos_usados, 0)

        contexto['disponibles'] = disponibles
        contexto['intentos'] = intentos.order_by('-fecha_inicio')
        contexto['num_intentos'] = intentos.count()
        mejor = intentos.filter(
            estado=Intento.Estado.FINALIZADO, calificacion__isnull=False).order_by('-calificacion').first()
        contexto['mejor'] = mejor
        if mejor:
            maxima = formats.localize(mejor.cuestionario.calificacion_maxima)
            contexto['mejor_detalle'] = f'de {maxima} · {mejor.cuestionario.nombre}'
        return contexto


# --------------------------------------------------------- M03 Mi perfil

class PerfilView(ModuloRequeridoMixin, PasswordChangeView):
    """Datos del usuario y cambio de contraseña (formulario de Django). Al
    cambiarla se revocan todos sus refresh (otros equipos quedan fuera) y se
    entrega un par nuevo a este navegador."""
    modulo = 'M03'
    template_name = 'cuestionarios/perfil.html'
    form_class = CambiarClaveForm
    success_url = reverse_lazy('cuestionarios:perfil')

    def form_valid(self, form):
        usuario = form.save()
        revocar_tokens(usuario)
        messages.success(self.request, 'Contraseña actualizada. Se cerraron sus sesiones en otros equipos.')
        return poner_cookies(redirect(self.success_url), emitir_tokens(usuario))


# ---------------------------------------------------------- M04 Usuarios

class UsuarioListView(ModuloRequeridoMixin, ListView):
    modulo = 'M04'
    template_name = 'cuestionarios/usuario_list.html'
    context_object_name = 'usuarios'
    paginate_by = 10

    def get_queryset(self):
        return filtrar_usuarios(self.request.GET)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['filtros'] = self.request.GET
        contexto['roles'] = roles()
        contexto['num_usuarios'] = User.objects.count()
        contexto['num_activos'] = User.objects.filter(is_active=True).count()
        contexto['num_inactivos'] = contexto['num_usuarios'] - contexto['num_activos']
        contexto['num_roles'] = roles().count()

        # Confirmación de desactivar en la misma página (?confirmar=<id>)
        confirmar = self.request.GET.get('confirmar', '')
        if confirmar.isdigit():
            contexto['por_desactivar'] = User.objects.filter(
                pk=confirmar, is_active=True).exclude(pk=self.request.user.pk).first()
        return contexto


def filtrar_usuarios(filtros):
    """Búsqueda y filtros de M04 (también los usa la API)."""
    usuarios = User.objects.prefetch_related('groups__rol_sistema').order_by('username')
    texto = (filtros.get('q') or '').strip()
    if texto:
        usuarios = usuarios.filter(
            Q(username__icontains=texto) | Q(first_name__icontains=texto)
            | Q(last_name__icontains=texto) | Q(email__icontains=texto))
    rol = str(filtros.get('rol') or '')
    if rol.isdigit():
        usuarios = usuarios.filter(groups__pk=rol)
    if filtros.get('estado') == 'activo':
        usuarios = usuarios.filter(is_active=True)
    elif filtros.get('estado') == 'inactivo':
        usuarios = usuarios.filter(is_active=False)
    return usuarios


class UsuarioGuardarMixin(ModuloRequeridoMixin):
    modulo = 'M04'
    model = User
    form_class = UsuarioForm
    template_name = 'cuestionarios/usuario_form.html'
    context_object_name = 'usuario'
    success_url = reverse_lazy('cuestionarios:usuario_lista')
    mensaje_exito = ''

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['editor'] = self.request.user
        return kwargs

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        messages.success(self.request, self.mensaje_exito.format(usuario=self.object))
        return respuesta


class UsuarioCreateView(UsuarioGuardarMixin, CreateView):
    mensaje_exito = 'Usuario {usuario.username} creado.'

    def get_initial(self):
        return {'is_active': True}


class UsuarioUpdateView(UsuarioGuardarMixin, UpdateView):
    mensaje_exito = 'Usuario {usuario.username} actualizado.'


@permiso_requerido(modulo='M04')
@require_POST
def usuario_cambiar_estado(request, pk):
    """Activa o desactiva una cuenta (no se borran: sus intentos quedan con
    su código). Al desactivarla, sus refresh van a la lista negra."""
    usuario = get_object_or_404(User, pk=pk)
    try:
        reglas.cambiar_estado_usuario(request.user, usuario, not usuario.is_active)
    except reglas.ReglaError as error:
        messages.error(request, str(error))
    else:
        if usuario.is_active:
            messages.success(request, f'Cuenta {usuario.username} activada.')
        else:
            messages.warning(request, f'Cuenta {usuario.username} desactivada. Ya no podrá iniciar sesión.')
    return _volver(request, reverse('cuestionarios:usuario_lista'))


# ---------------------------------------------------- M05 Roles y permisos

class RolListView(ModuloRequeridoMixin, TemplateView):
    modulo = 'M05'
    template_name = 'cuestionarios/rol_list.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        lista = list(roles().annotate(
            num_usuarios=Count('user', distinct=True),
            num_activos=Count('user', filter=Q(user__is_active=True), distinct=True),
        ).prefetch_related('permissions'))
        for grupo in lista:
            grupo.funcionalidades = {p.codename for p in grupo.permissions.all()}
        contexto['roles'] = lista
        contexto['matriz'] = [{
            'codename': codename, 'nombre': nombre, 'grupo': grupo_matriz,
            'por_rol': [codename in grupo.funcionalidades for grupo in lista],
        } for codename, nombre, _, grupo_matriz in FUNCIONALIDADES]
        contexto['resumen'] = {
            'total': len(lista),
            'activos': sum(1 for g in lista if g.rol_sistema.activo),
            'personalizados': sum(1 for g in lista if not g.rol_sistema.es_predeterminado),
            'sin_rol': User.objects.exclude(groups__rol_sistema__isnull=False).count(),
        }
        confirmar = self.request.GET.get('eliminar', '')
        if confirmar.isdigit():
            contexto['por_eliminar'] = next((g for g in lista if g.pk == int(confirmar)), None)
        return contexto


class RolFormMixin(ModuloRequeridoMixin):
    modulo = 'M05'
    form_class = RolForm
    template_name = 'cuestionarios/rol_form.html'
    grupo = None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(grupo=self.grupo, editor=self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['grupo'] = self.grupo
        if self.grupo is not None:
            contexto['num_usuarios'] = self.grupo.user_set.count()
        return contexto

    def form_valid(self, form):
        grupo = form.save()
        messages.success(self.request, f'Rol "{grupo.name}" guardado. Los cambios aplican de inmediato.')
        return redirect('cuestionarios:roles')


class RolCreateView(RolFormMixin, FormView):
    pass


class RolUpdateView(RolFormMixin, FormView):
    def dispatch(self, request, *args, **kwargs):
        # Se busca el rol solo después de comprobar el acceso: sin sesión,
        # login; sin permiso, 403 (nunca un 404 que revele qué existe).
        if request.user.is_authenticated and self.tiene_permiso(request.user):
            self.grupo = get_object_or_404(roles(), pk=kwargs['pk'])
        return super().dispatch(request, *args, **kwargs)


@permiso_requerido(modulo='M05')
@require_POST
def rol_cambiar_estado(request, pk):
    grupo = get_object_or_404(roles(), pk=pk)
    activo = not grupo.rol_sistema.activo
    try:
        reglas.cambiar_estado_rol(request.user, grupo, activo)
    except reglas.ReglaError as error:
        messages.error(request, str(error))
    else:
        if activo:
            messages.success(request, f'Rol "{grupo.name}" activado.')
        else:
            messages.warning(request, f'Rol "{grupo.name}" desactivado: sus usuarios ya no tienen ninguna '
                                      'funcionalidad de ese rol.')
    return redirect('cuestionarios:roles')


@permiso_requerido(modulo='M05')
@require_POST
def rol_eliminar(request, pk):
    grupo = get_object_or_404(roles(), pk=pk)
    nombre = grupo.name
    try:
        reglas.eliminar_rol(request.user, grupo)
    except reglas.ReglaError as error:
        messages.error(request, str(error))
    else:
        messages.warning(request, f'Rol "{nombre}" eliminado.')
    return redirect('cuestionarios:roles')


# ------------------------------------------------- M06 Configuración general

class ConfiguracionView(ModuloRequeridoMixin, TemplateView):
    modulo = 'M06'
    template_name = 'cuestionarios/configuracion.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        sistema = datos_sistema()
        contexto['secciones'] = [
            {'titulo': 'Identidad', 'icono': 'badge', 'datos': [
                ('Nombre del sistema', sistema['nombre']),
                ('Institución', sistema['institucion']),
                ('Sede', sistema['sede']),
            ]},
            {'titulo': 'Fecha y hora', 'icono': 'schedule', 'datos': [
                ('Zona horaria', sistema['zona_horaria']),
                ('Formato de hora', '24 horas (ej. 14:30)'),
                ('Hora actual del servidor', timezone.now().strftime('%d/%m/%Y %H:%M')),
            ]},
            {'titulo': 'Seguridad', 'icono': 'shield_lock', 'datos': [
                ('Autenticación', 'JWT en cookies HttpOnly'),
                ('Duración del access token', '15 minutos'),
                ('Duración del refresh token', '1 día (con rotación y lista negra)'),
            ]},
            {'titulo': 'Soporte', 'icono': 'support_agent', 'datos': [
                ('Correo de la mesa de ayuda', sistema['soporte']),
                ('Idioma', 'Español (Colombia)'),
            ]},
        ]
        return contexto

