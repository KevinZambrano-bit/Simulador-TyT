"""
PyMySQL reemplaza a mysqlclient: es Python puro, así funciona en Vercel (no
necesita compilar la librería de MySQL). Django exige mysqlclient >= 2.2.1;
se declara esa versión para que acepte PyMySQL como driver de
django.db.backends.mysql.
"""
import pymysql

pymysql.version_info = (2, 2, 1, "final", 0)
pymysql.install_as_MySQLdb()
