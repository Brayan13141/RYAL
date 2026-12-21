"""Escudo del producto (u2net vía rembg), v5.

Antes rembg se usaba (y se descartó) para separar el producto del fondo del
listing. Acá se reutiliza AL REVÉS -no para borrar nada, sino para PROTEGER el
producto cuando `relleno.tapar_con_pared` cubre el letrero completo con el
color de la pared: sin saber dónde está la gorra, un rectángulo que tapa el
letrero entero se comería también la parte de arriba del producto (letrero y
producto se superponen en las escenas del proveedor).

u2net devuelve una máscara SUAVE en el borde del objeto (valores intermedios,
no 0/255 duros): `endurecer()` la lleva a 0/255 con un umbral doble -por
debajo de UMBRAL_BAJO es fondo, por encima de UMBRAL_ALTO es producto sólido,
en el medio se interpola-. Sin este endurecimiento el "escudo" quedaría con
agujeros semitransparentes en el borde: exactamente donde el borde del
producto se solapa con el letrero, que es el caso que más importa proteger.

Ningún test de este módulo carga rembg real: `endurecer` es pura, y `Silueta`
(que sí carga el modelo) no se instancia en los tests -se inyecta un doble."""
import numpy as np

MODELO = 'u2net'
UMBRAL_BAJO = 40
UMBRAL_ALTO = 90


def endurecer(alpha, bajo=UMBRAL_BAJO, alto=UMBRAL_ALTO):
    """Lleva `alpha` (0-255, la máscara suave de u2net) a 0/255 duro:
    clip((alpha - bajo) / (alto - bajo) * 255), uint8. `bajo` tiene que ser
    menor que `alto` -si no, ValueError."""
    if bajo >= alto:
        raise ValueError(f'bajo ({bajo}) debe ser menor que alto ({alto})')
    alpha = np.asarray(alpha, dtype=np.float32)
    endurecido = (alpha - bajo) / (alto - bajo) * 255.0
    endurecido = np.clip(endurecido, 0, 255)
    return np.round(endurecido).astype(np.uint8)


class Silueta:
    """Envuelve una sesión de rembg (u2net). Cargarla tarda: el caller la crea
    una sola vez por imagen, y sólo cuando hace falta -nunca si no hay ninguna
    zona de letrero grande (ver runner.procesar). Para tests se inyecta un
    doble con `.mascara(imagen)`: esta clase nunca se instancia en los tests."""

    def __init__(self, modelo=MODELO):
        from rembg import new_session  # perezoso: el servidor no tiene esto
        self._session = new_session(modelo)

    def mascara(self, imagen):
        """imagen: PIL.Image (RGB). Devuelve un ndarray uint8 (alto, ancho),
        la silueta del producto ya endurecida (ver `endurecer`)."""
        from rembg import remove
        salida = remove(imagen, session=self._session, only_mask=True)
        alpha = np.asarray(salida)
        if alpha.ndim == 3:
            alpha = alpha[:, :, 0]
        return endurecer(alpha)
