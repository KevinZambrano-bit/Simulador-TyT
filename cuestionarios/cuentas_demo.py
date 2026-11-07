"""
Cuentas de la demostración. Las crea `python manage.py crear_roles --demo`
y la pantalla de acceso las lista solo si DEBUG = True.

Las contraseñas NO están aquí: se leen de las variables de .env indicadas en
`variable_clave` (ver .env.example).
"""
from .funcionalidades import ADMINISTRADOR, ESTUDIANTE, ROL_DEMO

CUENTAS_DEMO = [
    {'username': 'ADM-001', 'first_name': 'Andrés Felipe', 'last_name': 'Rosero',
     'email': 'administrador@sabertyt.edu.co', 'rol': ADMINISTRADOR, 'activo': True,
     'etiqueta': 'Administrador', 'variable_clave': 'DEMO_CLAVE_ADMIN'},
    {'username': 'DOC-014', 'first_name': 'Claudia Patricia', 'last_name': 'Benavides',
     'email': 'docente@sabertyt.edu.co', 'rol': ROL_DEMO['nombre'], 'activo': True,
     'etiqueta': 'Docente Evaluador', 'variable_clave': 'DEMO_CLAVE_DOCENTE'},
    {'username': 'EST-2031', 'first_name': 'Laura Valentina', 'last_name': 'Ortiz',
     'email': 'estudiante@sabertyt.edu.co', 'rol': ESTUDIANTE, 'activo': True,
     'etiqueta': 'Estudiante', 'variable_clave': 'DEMO_CLAVE_ESTUDIANTE'},
    {'username': 'EST-2044', 'first_name': 'Juan Sebastián', 'last_name': 'Muñoz',
     'email': 'inactiva@sabertyt.edu.co', 'rol': ESTUDIANTE, 'activo': False,
     'etiqueta': 'Inactiva', 'variable_clave': 'DEMO_CLAVE_INACTIVA'},
]
