"""
Formularios de acceso, perfil, usuarios y roles.

Los usuarios son User de Django; los roles, Group + RolSistema. Las reglas de
seguridad están en reglas.py (las comparte la API).
"""
from django import forms
from django.contrib.auth import authenticate, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.models import Group, User

from .backends import buscar_usuario
from .forms import EstiloMixin
from .funcionalidades import ADMINISTRADOR, CODENAMES, ESTUDIANTE, FUNCIONALIDADES, PERSONALES, PROTEGIDAS_ADMINISTRADOR
from .permisos import asignar_rol, funcionalidades_de, rol_de, roles
from . import reglas

# codigo_participante en la tabla intentos es VARCHAR(50) y guarda el username
LARGO_MAXIMO_CODIGO = 50


class AccesoForm(EstiloMixin, AuthenticationForm):
    """M01: usuario (código) o correo, más contraseña."""

    error_messages = {
        'invalid_login': 'Usuario, correo o contraseña incorrectos. Revise los datos e intente de nuevo.',
        'inactive': 'Su cuenta está inactiva. Comuníquese con la mesa de ayuda para activarla.',
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        usuario = self.fields['username']
        usuario.label = 'Usuario o correo institucional'
        usuario.max_length = 254  # un correo puede ser más largo que un username
        usuario.widget.attrs.update({
            'placeholder': 'ej. estudiante@sabertyt.edu.co o EST-2031',
            'maxlength': 254, 'autocomplete': 'username',
        })
        usuario.error_messages['required'] = 'Escriba su usuario o correo institucional.'
        clave = self.fields['password']
        clave.label = 'Contraseña'
        clave.widget.attrs['placeholder'] = '••••••••'
        clave.error_messages['required'] = 'Escriba su contraseña.'

    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        if username and password:
            self.user_cache = authenticate(self.request, username=username, password=password)
            if self.user_cache is None:
                # El backend descarta las cuentas inactivas sin decir por qué.
                # Si la contraseña es correcta pero la cuenta está inactiva,
                # se avisa eso en lugar de "credenciales incorrectas".
                usuario = buscar_usuario(username)
                if usuario and not usuario.is_active and usuario.check_password(password):
                    raise forms.ValidationError(self.error_messages['inactive'], code='inactive')
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)
        return self.cleaned_data


class CambiarClaveForm(EstiloMixin, PasswordChangeForm):
    """M03: el formulario de Django con las etiquetas en español."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].label = 'Contraseña actual'
        self.fields['new_password1'].label = 'Contraseña nueva'
        self.fields['new_password2'].label = 'Repita la contraseña nueva'
        self.fields['new_password1'].help_text = (
            'Mínimo 8 caracteres; no puede ser solo números ni parecerse a su usuario.')


def _a_validacion(funcion, *args):
    """Convierte un ReglaError de reglas.py en error de formulario."""
    try:
        return funcion(*args)
    except reglas.ReglaError as error:
        raise forms.ValidationError(str(error))


class RolChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, grupo):
        return grupo.name if grupo.rol_sistema.activo else f'{grupo.name} (rol inactivo)'


class UsuarioForm(EstiloMixin, forms.ModelForm):
    """M04 (y la API /api/usuarios/): crear y editar usuarios con su rol.

    Cada usuario tiene exactamente un rol. El código (username) es el que el
    estudiante usará como codigo_participante al presentar un examen.
    """
    rol = RolChoiceField(label='Rol', queryset=Group.objects.none(), empty_label='Seleccione...',
                         error_messages={'required': 'Seleccione el rol.',
                                         'invalid_choice': 'Ese rol no existe.'})
    clave1 = forms.CharField(label='Contraseña', required=False, strip=False,
                             widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    clave2 = forms.CharField(label='Repita la contraseña', required=False, strip=False,
                             widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'is_active']
        labels = {
            'username': 'Código de usuario',
            'first_name': 'Nombres',
            'last_name': 'Apellidos',
            'email': 'Correo institucional',
            'is_active': 'Cuenta activa',
        }
        help_texts = {
            'username': 'Ej. EST-2031, DOC-014. Con él se inicia sesión y es el código del estudiante en sus intentos.',
        }

    def __init__(self, *args, editor=None, bloquear_rol_propio=True, **kwargs):
        """bloquear_rol_propio: en la pantalla el rol propio se muestra
        bloqueado; la API (False) lo valida y responde 400 si lo cambian."""
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.fields['rol'].queryset = roles()
        for nombre in ['first_name', 'last_name', 'email']:
            self.fields[nombre].required = True
        self.fields['first_name'].error_messages['required'] = 'Escriba los nombres.'
        self.fields['last_name'].error_messages['required'] = 'Escriba los apellidos.'
        self.fields['email'].error_messages['required'] = 'Escriba el correo institucional.'
        self.fields['username'].error_messages.update({
            'required': 'Escriba el código de usuario.',
            'unique': 'Ya existe un usuario con ese código.',
        })
        self.fields['username'].widget.attrs['placeholder'] = 'EST-2031'
        self.fields['email'].widget.attrs['placeholder'] = 'nombre@sabertyt.edu.co'

        if self.instance.pk:
            self.fields['rol'].initial = rol_de(self.instance)
            self.fields['clave1'].label = 'Contraseña nueva (opcional)'
            self.fields['clave1'].help_text = 'Déjela vacía para conservar la contraseña actual.'
            if self.editando_a_si_mismo and bloquear_rol_propio:
                self.fields['rol'].disabled = True
                self.fields['rol'].help_text = 'No puede cambiar su propio rol.'
        else:
            self.fields['rol'].initial = roles().filter(name=ESTUDIANTE).first()
            self.fields['clave1'].required = True
            self.fields['clave2'].required = True
            self.fields['clave1'].error_messages['required'] = 'Escriba una contraseña.'
            self.fields['clave2'].error_messages['required'] = 'Repita la contraseña.'

    @property
    def editando_a_si_mismo(self):
        return bool(self.editor and self.instance.pk == self.editor.pk)

    def clean_username(self):
        codigo = self.cleaned_data['username'].strip()
        if len(codigo) > LARGO_MAXIMO_CODIGO:
            raise forms.ValidationError(f'El código puede tener máximo {LARGO_MAXIMO_CODIGO} caracteres.')
        repetido = User.objects.filter(username__iexact=codigo).exclude(pk=self.instance.pk)
        if repetido.exists():
            raise forms.ValidationError('Ya existe un usuario con ese código.')
        return codigo

    def clean_email(self):
        # Se puede entrar con el correo: no debe repetirse
        correo = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=correo).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe un usuario con ese correo.')
        return correo

    def clean_rol(self):
        rol = self.cleaned_data.get('rol')
        if rol is not None and self.editor:
            _a_validacion(reglas.validar_rol_usuario, self.editor, self.instance, rol)
        return rol

    def clean_is_active(self):
        activo = self.cleaned_data.get('is_active')
        if self.editor:
            _a_validacion(reglas.validar_estado_usuario, self.editor, self.instance, activo)
        return activo

    def clean(self):
        datos = super().clean()
        if self.editor:
            try:
                reglas.validar_gestion_usuario(self.editor, self.instance)
            except reglas.ReglaError as error:
                raise forms.ValidationError(str(error))
        clave1, clave2 = datos.get('clave1'), datos.get('clave2')
        if clave1 or clave2:
            if clave1 != clave2:
                self.add_error('clave2', 'Las dos contraseñas no coinciden.')
            else:
                # Mismas reglas de AUTH_PASSWORD_VALIDATORS que usa Django. Se
                # valida contra una copia con los datos nuevos (la similitud
                # con el usuario o el correo cuenta) sin tocar la instancia.
                usuario = User(**{campo: datos.get(campo, '') for campo in
                                  ['username', 'first_name', 'last_name', 'email']})
                try:
                    password_validation.validate_password(clave1, usuario)
                except forms.ValidationError as error:
                    self.add_error('clave1', error)
        return datos

    def save(self, commit=True):
        estaba_activo = bool(self.instance.pk) and User.objects.filter(pk=self.instance.pk, is_active=True).exists()
        usuario = super().save(commit=False)
        if self.cleaned_data.get('clave1'):
            usuario.set_password(self.cleaned_data['clave1'])
        if commit:
            usuario.save()
            asignar_rol(usuario, self.cleaned_data['rol'])
            if (estaba_activo and not usuario.is_active) or self.cleaned_data.get('clave1'):
                # Desactivada o con contraseña nueva: sus tokens dejan de servir
                reglas.revocar_tokens(usuario)
        return usuario


class RolForm(EstiloMixin, forms.Form):
    """M05 (y la API /api/roles/): crear y editar un rol con una casilla por
    funcionalidad.

    Las casillas que el editor no puede cambiar (las protegidas del
    Administrador y las que él mismo no tiene) se muestran bloqueadas y
    conservan su valor actual.
    """
    nombre = forms.CharField(label='Nombre del rol', max_length=150,
                             error_messages={'required': 'Escriba el nombre del rol.'})
    descripcion = forms.CharField(label='Descripción', max_length=255, required=False,
                                  widget=forms.Textarea(attrs={'rows': 2}))
    activo = forms.BooleanField(label='Rol activo', required=False, initial=True)
    funcionalidades = forms.MultipleChoiceField(
        label='Funcionalidades', required=False, widget=forms.CheckboxSelectMultiple,
        choices=[(codename, nombre) for codename, nombre, *_ in FUNCIONALIDADES],
        error_messages={'invalid_choice': '"%(value)s" no es una funcionalidad.'})

    def __init__(self, *args, grupo=None, editor=None, **kwargs):
        self.grupo = grupo
        self.editor = editor
        self.actuales = reglas.funcionalidades_rol(grupo)
        if grupo is not None:
            kwargs.setdefault('initial', {
                'nombre': grupo.name, 'descripcion': grupo.rol_sistema.descripcion,
                'activo': grupo.rol_sistema.activo, 'funcionalidades': sorted(self.actuales),
            })
        super().__init__(*args, **kwargs)
        self.predeterminado = bool(grupo and grupo.rol_sistema.es_predeterminado)
        if self.predeterminado:
            self.fields['nombre'].disabled = True
            self.fields['activo'].disabled = True
            self.fields['nombre'].help_text = 'Los roles predeterminados no se pueden renombrar ni desactivar.'

        self.bloqueadas = set()
        if grupo is not None and grupo.name == ADMINISTRADOR:
            self.bloqueadas |= set(PROTEGIDAS_ADMINISTRADOR)
        if editor is not None and not editor.is_superuser:
            self.bloqueadas |= set(CODENAMES) - funcionalidades_de(editor) - set(PERSONALES)

    def filas(self):
        """Para la matriz de la plantilla: grupos con sus casillas."""
        marcadas = set(self['funcionalidades'].value() or [])
        grupos = []
        for codename, nombre, descripcion, grupo in FUNCIONALIDADES:
            if not grupos or grupos[-1]['nombre'] != grupo:
                grupos.append({'nombre': grupo, 'items': []})
            grupos[-1]['items'].append({
                'codename': codename, 'nombre': nombre, 'descripcion': descripcion,
                'marcada': codename in marcadas, 'bloqueada': codename in self.bloqueadas,
            })
        return grupos

    def clean_nombre(self):
        nombre = ' '.join(self.cleaned_data['nombre'].split())
        if not nombre:
            raise forms.ValidationError('Escriba el nombre del rol.')
        repetido = Group.objects.filter(name__iexact=nombre)
        if self.grupo is not None:
            repetido = repetido.exclude(pk=self.grupo.pk)
        if repetido.exists():
            raise forms.ValidationError('Ya existe un rol (o grupo) con ese nombre.')
        return nombre

    def clean_funcionalidades(self):
        enviadas = set(self.cleaned_data.get('funcionalidades') or [])
        # Las bloqueadas conservan su valor actual, se envíen o no
        return sorted((enviadas - self.bloqueadas) | (self.actuales & self.bloqueadas))

    def clean(self):
        datos = super().clean()
        if self.editor and 'nombre' in datos and 'funcionalidades' in datos:
            try:
                reglas.validar_rol(self.editor, self.grupo, datos['nombre'], datos['funcionalidades'],
                                   datos.get('activo', False))
            except reglas.ReglaError as error:
                raise forms.ValidationError(str(error))
        return datos

    def save(self):
        datos = self.cleaned_data
        self.grupo = reglas.guardar_rol(self.grupo, datos['nombre'], datos['descripcion'],
                                        datos['funcionalidades'], datos['activo'])
        return self.grupo


