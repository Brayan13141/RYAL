"""Detección de la marca CAPVERSE (y el letrero del proveedor) en la escena,
vía OCR.

RapidOCR corre en CPU sobre la imagen completa y devuelve una caja por cada
bloque de texto que encuentra, con su confianza. `clasificar()` es la función
pura (sin OCR) que separa esas cajas en tres grupos: `marcas` -las que dicen
CAPVERSE y nada más (con variantes: minúsculas, espacio de por medio, el
símbolo ™ pegado) o que son la línea del proveedor (`LINEAS_PROVEEDOR`,
"Chinas Trend Hat Supplier, Factory Direct": el mismo letrero que CAPVERSE,
pegada debajo en una de las dos variantes de diseño)-, `mixtas` -las que traen
CAPVERSE pegado a otro texto en la misma línea ("CAPVERSE HATS",
"CAPVERSEMEXICO")- y `otras` -todo el resto, incluido el eslogan del OTRO
diseño de letrero, "HATS · CULTURE · LIFESTYLE", que Bryan eligió conservar-.
`otras` es lo que `relleno.zona_neon()` usa para no invadir texto vecino.
`mixtas` (I3a) existe porque RapidOCR a veces funde la marca y el texto
vecino en una sola línea: borrar esa caja entera se llevaría texto que Bryan
eligió conservar, así que se manda a revisión manual en vez de arriesgar el
inpaint. La línea del proveedor no pasa por `mixtas`: es una línea propia del
proveedor de punta a punta, así que se borra entera cuando coincide.

La clasificación es siempre por TEXTO, nunca por posición: una caja no se
considera marca por estar pegada o debajo de CAPVERSE, sino porque su propio
texto normalizado coincide con MARCA o con LINEAS_PROVEEDOR.

Ningún test de este módulo carga RapidOCR real: los tests prueban `clasificar`
directamente, con resultados fabricados con la misma forma que devuelve
RapidOCR. `Detector` (que sí carga el modelo) no se instancia en los tests.

v4: el fondo de la escena trae, aparte del letrero grande, apariciones chicas
del logo de dos partes -el monograma "CV" pegado arriba de la palabra
CAPVERSE- que el OCR devuelve como dos cajas de `otras` que se superponen: sin
margen que las separe, la imagen entera caía en `manual` (`choca_con_texto`).
`clasificar` sigue sin decidir nada por geometría -sólo devuelve, además de
las tres listas de siempre, el texto normalizado de cada caja de `otras`
(`texto_otras`, un dict caja -> texto): con eso, `relleno.promover_monogramas`
decide -ya con la geometría en la mano- qué "CV" está pegado a un CAPVERSE y
cuál es un "CV" suelto (p. ej. bordado en una gorra) que no se debe tocar.
"""

Caja = tuple[int, int, int, int]

MARCA = 'CAPVERSE'
CONFIANZA_MIN = 0.8  # medido sobre las imágenes reales: la mínima observada fue 0.88

# v4: el monograma del logo de dos partes (ver docstring del módulo). Sólo
# cuenta como parte de la marca cuando `relleno.promover_monogramas` lo
# encuentra pegado a una caja de `marcas`: acá, sin geometría, es sólo texto.
LOGO_MONOGRAMA = 'CV'

# v3: la línea que va pegada a CAPVERSE en uno de los dos diseños de letrero
# -"Chinas Trend Hat Supplier, Factory Direct"- es parte del mismo letrero:
# también es marca. Normalizado igual que el texto del OCR (mayúsculas, sin
# espacios); no hace falta la coma porque el substring cae siempre de un solo
# lado de ella.
LINEAS_PROVEEDOR = ('TRENDHATSUPPLIER', 'FACTORYDIRECT')

# I3a: lo que puede quedar pegado a MARCA en la misma línea sin que se
# considere "texto extra". 'TM' tolera 'CAPVERSE TM' (el ™ separado en dos
# letras); cualquier otro caracter alfanumérico manda la caja a `mixtas`. Los
# símbolos no alfanuméricos (™, ®, guiones, ·) se toleran sin necesidad de
# listarlos: `str.isalnum()` ya los excluye.
_TOLERADO_JUNTO_A_MARCA = 'TM'


def clasificar(resultados_ocr):
    """resultados_ocr: la lista cruda de RapidOCR, [(poligono, texto, confianza),
    ...], o None cuando no detecta nada de texto. Devuelve (marcas, otras,
    mixtas, texto_otras): `marcas` son las cajas (esquinas del rectángulo que
    envuelve el polígono) con confianza >= CONFIANZA_MIN cuyo texto -en
    mayúsculas y sin espacios- es MARCA (tolerando 'TM' y símbolos no
    alfanuméricos) o contiene alguna de LINEAS_PROVEEDOR; `mixtas` son las
    cajas de MARCA cuando, además, les queda pegado algún otro caracter
    alfanumérico en la misma línea (I3a; no aplica a LINEAS_PROVEEDOR, que se
    borra entera); `otras` es todo el resto de texto detectado; `texto_otras`
    es un dict caja -> texto normalizado (mismo formato), una entrada por cada
    caja de `otras` (v4: lo necesita `relleno.promover_monogramas` para saber
    cuál de `otras` dice exactamente LOGO_MONOGRAMA)."""
    marcas, otras, mixtas = [], [], []
    texto_otras = {}
    for poligono, texto, confianza in (resultados_ocr or []):
        xs = [p[0] for p in poligono]
        ys = [p[1] for p in poligono]
        caja = (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
        normalizado = (texto or '').upper().replace(' ', '')
        if float(confianza) < CONFIANZA_MIN:
            otras.append(caja)
            texto_otras[caja] = normalizado
            continue
        if MARCA in normalizado:
            resto = normalizado.replace(MARCA, '', 1).replace(_TOLERADO_JUNTO_A_MARCA, '')
            if any(c.isalnum() for c in resto):
                mixtas.append(caja)
            else:
                marcas.append(caja)
        elif any(linea in normalizado for linea in LINEAS_PROVEEDOR):
            marcas.append(caja)
        else:
            otras.append(caja)
            texto_otras[caja] = normalizado
    return marcas, otras, mixtas, texto_otras


class Detector:
    """Envuelve una sesión de RapidOCR. Cargarla tarda: se crea una vez por corrida."""

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR  # perezoso: el servidor no tiene esto
        self._ocr = RapidOCR()

    def detectar(self, imagen):
        """imagen: PIL.Image. Devuelve (marcas, otras, mixtas, texto_otras),
        igual que `clasificar`."""
        import numpy as np
        resultados, _ = self._ocr(np.asarray(imagen))
        return clasificar(resultados)
