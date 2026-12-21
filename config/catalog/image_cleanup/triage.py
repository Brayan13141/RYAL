"""Triage: ahora sólo decide qué imágenes Bryan saca del flujo automático.

En v1 la clase salía del prefijo de familia del nombre del producto. En v2 la
detección de la marca (deteccion.py) decide por sí sola qué hacer con cada
imagen -ok, sin_marca, manual/choca_con_texto-, así que acá sólo queda el
override explícito: por defecto todo es AUTO, y un archivo de overrides
(ruta o nombre -> clase) permite a Bryan mandar cualquier imagen a manual sin
tocar código (o revertir una que ya esté en manual).
"""
import json
from pathlib import Path

MANUAL = 'manual'
AUTO = 'auto'
CLASES = frozenset({AUTO, MANUAL})


def clase_de(nombre, overrides=None, ruta=None):
    """overrides por ruta le gana a overrides por nombre (necesario para productos
    con varias imágenes: cada ruta se puede corregir sin afectar a las demás).
    Sin override, todo es AUTO."""
    if overrides:
        if ruta is not None and ruta in overrides:
            return overrides[ruta]
        if nombre in overrides:
            return overrides[nombre]
    return AUTO


def cargar_overrides(path):
    datos = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(datos, dict):
        raise ValueError('overrides: se esperaba un objeto {nombre: clase}')
    invalidas = {k: v for k, v in datos.items() if v not in CLASES}
    if invalidas:
        raise ValueError(f'overrides con clase inválida (válidas: {sorted(CLASES)}): {invalidas}')
    return datos
