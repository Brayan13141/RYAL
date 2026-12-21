"""Tapado del letrero CAPVERSE con el color de la pared, sin tocar el producto.

`fusionar_marcas()` une, antes de calcular ninguna zona, las cajas de marca
que forman un solo letrero (v3: CAPVERSE y la línea del proveedor pegada
debajo) en su envolvente. `promover_monogramas()` (v4) suma a las marcas el
"CV" pegado a un CAPVERSE de fondo.

v8: `zona_neon()` toma el letrero de neón COMPLETO alrededor de cada marca
-palabra, dibujo o corona, eslogan y marco-, sin invadir el texto vecino que
Bryan eligió conservar. `filtrar_escudo()` quita de la silueta del producto lo
que no puede ser una gorra (letras del letrero que u2net tomó como producto).
`tapar_con_pared()` tapa la zona con el color real de la pared, restando la
silueta del producto: fuera de la zona, y dentro del producto, cero cambios.
Hasta v7 los logos chicos iban por LaMa; desde v8 todo va por el tapado.

numpy/PIL se importan arriba (son dependencias de todo el proyecto). scipy
NO: sólo se importa dentro de las funciones que lo usan -el servidor no lo
tiene y no tiene por qué tenerlo.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import deteccion

DISTANCIA_FUSION_REL = 0.6  # ver fusionar_marcas()

# v5: constantes de tapar_con_pared (ver docstrings más abajo).
DIFUMINADO_PARED = 18
ANILLO_PARED = 40  # px alrededor de la zona, de donde se muestrea el color de la pared
FRACCION_OSCURA = 0.4  # se usa el 40% más oscuro del anillo -evita brillos/reflejos
RUIDO_PARED_SIGMA = 2  # ruido gaussiano por canal: que el tapado no quede un rectángulo plano

# v8: constantes de zona_neon/filtrar_escudo (ver docstrings más abajo).
# Medidas en el prototipo sobre 109 fotos ZA, aprobado por Bryan el 2026-09-28.
NEON_DELTA = 45  # brillo por encima de la pared para contar como neón
NEON_UNIR = 9  # px de dilatación para que los trazos del mismo letrero se toquen
NEON_PAD = 14  # margen alrededor del neón: el halo
NEON_SEPARACION = 2 * DIFUMINADO_PARED  # hasta un texto lateral: el difuminado va hacia afuera
VENTANA_LATERAL_REL = 0.15  # x ancho de la palabra
VENTANA_ARRIBA_REL = 0.75  # x ancho de la palabra: la corona va arriba
ESCUDO_MIN_REL = 0.05  # componentes del escudo < 5% del mayor no son una gorra
ESCUDO_CORTE_MIN = 0.2
ESCUDO_CORTE_ANCHO_MIN = 200


def _color_de_pared(imagen, zona, producto, ancho, alto):
    """Mediana de FRACCION_OSCURA (40%) más oscuro de los píxeles de un anillo
    de ANILLO_PARED (40px) alrededor de `zona`, fuera de la zona y fuera del
    producto -es la pared real que rodea el letrero, sin el brillo del propio
    letrero ni el color del producto contaminando la muestra."""
    x0, y0, x1, y1 = (int(round(v)) for v in zona)
    ax0 = max(0, x0 - ANILLO_PARED)
    ay0 = max(0, y0 - ANILLO_PARED)
    ax1 = min(ancho, x1 + ANILLO_PARED)
    ay1 = min(alto, y1 + ANILLO_PARED)

    anillo = np.zeros((alto, ancho), dtype=bool)
    anillo[ay0:ay1, ax0:ax1] = True
    anillo[max(0, y0):min(alto, y1), max(0, x0):min(ancho, x1)] = False

    array = np.asarray(imagen, dtype=np.float32)
    fuera_producto = np.asarray(producto) == 0
    candidatos = anillo & fuera_producto
    pix = array[candidatos]
    if pix.size == 0:
        pix = array[anillo]
    if pix.size == 0:  # la zona cubre toda la imagen: no hay pared que muestrear
        pix = array.reshape(-1, 3)

    brillo = pix.mean(axis=1)
    n_oscuro = max(1, int(len(pix) * FRACCION_OSCURA))
    orden = np.argsort(brillo)
    oscuros = pix[orden[:n_oscuro]]
    return np.median(oscuros, axis=0)


def tapar_con_pared(imagen, zona, producto, difuminado=DIFUMINADO_PARED):
    """v5: tapa `zona` (Caja) con el color muestreado de la pared real que la
    rodea (`_color_de_pared`), restándole la silueta del producto para que el
    producto NUNCA se toque -letrero y producto se superponen en la escena, así
    que un rectángulo liso se comería la parte de arriba de la gorra.

    `producto`: ndarray uint8 (alto, ancho) ya endurecido (ver
    producto.Silueta/endurecer), 255 = producto sólido. La máscara de la zona
    se difumina (GaussianBlur) para que el borde del tapado no quede duro, y
    recién ENTONCES se le resta el producto -así el producto queda protegido
    incluso en el borde difuminado. Un ruido gaussiano σ=RUIDO_PARED_SIGMA se
    suma al color de relleno para que no quede un rectángulo plano.

    Devuelve (imagen_compuesta, mascara_efectiva): `mascara_efectiva` es un
    ndarray float (alto, ancho) 0-1, ya restado el producto -el caller la usa
    para la verificación de integridad (fuera de ella, cero cambios)."""
    ancho, alto = imagen.size
    x0, y0, x1, y1 = zona

    rectangulo = Image.new('L', imagen.size, 0)
    ImageDraw.Draw(rectangulo).rectangle([x0, y0, x1, y1], fill=255)
    duro = np.asarray(rectangulo, dtype=np.float32) / 255.0
    suave = np.asarray(rectangulo.filter(ImageFilter.GaussianBlur(difuminado)),
                       dtype=np.float32) / 255.0
    # v8: el interior va entero y el difuminado se extiende sólo hacia afuera.
    # Centrado en el borde, dejaba tapadas a medias las letras pegadas al
    # borde de la zona (el fantasma de ZA-316).
    mascara_zona = np.maximum(duro, np.clip(suave * 2, 0, 1))

    mascara = np.clip(mascara_zona - np.asarray(producto, dtype=np.float32) / 255.0, 0, 1)

    color = _color_de_pared(imagen, zona, producto, ancho, alto)
    ruido = np.random.normal(0, RUIDO_PARED_SIGMA, size=(alto, ancho, 3))
    relleno_color = np.clip(color + ruido, 0, 255)

    array = np.asarray(imagen, dtype=np.float32)
    m3 = mascara[:, :, None]
    compuesta = array * (1 - m3) + relleno_color * m3
    resultado = Image.fromarray(np.clip(compuesta, 0, 255).astype(np.uint8))
    return resultado, mascara


def filtrar_escudo(escudo, marcas, alto_palabra):
    """v8: quita del escudo del producto (`producto.Silueta`) lo que no puede
    ser una gorra, para que no proteja el letrero del tapado:

    - componentes de menos de ESCUDO_MIN_REL del mayor (manchas sueltas);
    - componentes con el centro dentro de una palabra de `marcas` o hasta un
      alto de palabra por encima (u2net toma las letras brillantes como
      producto: ZA-341, ZA-331);
    - si lo que queda cubre más de ESCUDO_CORTE_MIN de una palabra ancha
      (> ESCUDO_CORTE_ANCHO_MIN px), u2net tomó el letrero entero como parte
      de las gorras (ZA-358): se corta todo el escudo por encima de media
      `alto_palabra` bajo el borde inferior de esa palabra.

    Devuelve una copia; `escudo` no se toca."""
    from scipy import ndimage  # perezoso: el servidor no tiene esto

    solido = np.asarray(escudo) > 0
    etiquetas, n = ndimage.label(solido)
    salida = np.array(escudo, copy=True)
    if n == 0:
        return salida
    indices = range(1, n + 1)
    areas = np.asarray(ndimage.sum(solido, etiquetas, indices))
    centros = ndimage.center_of_mass(solido, etiquetas, indices)
    conservar = np.zeros(n + 1, dtype=bool)
    conservar[1:] = areas >= ESCUDO_MIN_REL * areas.max()
    for i, (cy, cx) in enumerate(centros, 1):
        for x0, y0, x1, y1 in marcas:
            if y0 - (y1 - y0) <= cy <= y1 and x0 <= cx <= x1:
                conservar[i] = False
    salida[~conservar[etiquetas]] = 0
    for x0, y0, x1, y1 in marcas:
        if (x1 - x0) > ESCUDO_CORTE_ANCHO_MIN and (salida[y0:y1, x0:x1] > 0).mean() > ESCUDO_CORTE_MIN:
            salida[:int(y1 + 0.5 * alto_palabra), :] = 0
    return salida


def zona_neon(array, marca, otras, producto, alto_palabra):
    """v8: la zona a tapar con la pared es el letrero de neón COMPLETO -la
    palabra, el dibujo o la corona, el eslogan pegado y el marco-, no la caja
    de la palabra con márgenes fijos (Bryan: "que todas queden como ZA-253").

    Dentro de una ventana alrededor de `marca` (VENTANA_LATERAL_REL del ancho
    de la palabra a los costados, VENTANA_ARRIBA_REL hacia arriba y media
    `alto_palabra` hacia abajo), se toman los píxeles más brillantes que la
    pared por NEON_DELTA, fuera del `producto`; se unen por dilatación
    (NEON_UNIR) y se quedan los grupos que tocan la palabra. La zona es su
    envolvente más NEON_PAD (el halo), acotada a la ventana. Un texto de
    `otras` pegado debajo de la palabra (el eslogan de la corona) se suma a la
    zona; uno lateral la limita, con NEON_SEPARACION de por medio para que el
    difuminado no lo alcance. Sin neón alrededor, devuelve la propia `marca`."""
    from scipy import ndimage  # perezoso: el servidor no tiene esto

    alto, ancho = array.shape[:2]
    x0, y0, x1, y1 = marca
    ancho_palabra = x1 - x0
    vx0 = max(0, int(x0 - VENTANA_LATERAL_REL * ancho_palabra))
    vy0 = max(0, int(y0 - VENTANA_ARRIBA_REL * ancho_palabra))
    vx1 = min(ancho, int(x1 + VENTANA_LATERAL_REL * ancho_palabra))
    vy1 = min(alto, int(y1 + 0.5 * alto_palabra))

    pared = _color_de_pared(Image.fromarray(array), marca, producto, ancho, alto)
    brillante = array.max(axis=2).astype(np.float32) > pared.max() + NEON_DELTA
    brillante &= np.asarray(producto) == 0
    ventana = np.zeros_like(brillante)
    ventana[vy0:vy1, vx0:vx1] = True
    brillante &= ventana

    etiquetas, _ = ndimage.label(ndimage.binary_dilation(brillante, iterations=NEON_UNIR))
    semillas = set(np.unique(etiquetas[y0:y1, x0:x1])) - {0}
    ys, xs = np.nonzero(np.isin(etiquetas, list(semillas)) & brillante)
    if len(xs) == 0:
        return tuple(marca)
    zx0 = max(xs.min() - NEON_PAD, vx0)
    zy0 = max(ys.min() - NEON_PAD, vy0)
    zx1 = min(xs.max() + NEON_PAD, vx1)
    zy1 = min(ys.max() + NEON_PAD, vy1)

    for ox0, oy0, ox1, oy1 in otras:
        if x0 <= (ox0 + ox1) / 2 <= x1 and oy0 >= y0 and oy0 - y1 <= alto_palabra:
            zy1 = max(zy1, min(alto, oy1 + NEON_PAD))
    for ox0, oy0, ox1, oy1 in otras:
        cx = (ox0 + ox1) / 2
        if x0 <= cx <= x1:
            continue  # encima o debajo de la palabra: es parte del letrero
        if oy0 < zy1 and oy1 > zy0:
            if cx < x0 and ox1 + NEON_SEPARACION > zx0:
                zx0 = ox1 + NEON_SEPARACION
            if cx > x1 and ox0 - NEON_SEPARACION < zx1:
                zx1 = ox0 - NEON_SEPARACION
    return (int(zx0), int(zy0), int(zx1), int(zy1))


def _cerca(a, b, distancia_rel):
    """True si `a` y `b` forman parte del mismo letrero: se solapan en un eje
    y, en el otro, la separación es <= distancia_rel x el alto de la más alta
    de las dos -apiladas (CAPVERSE arriba, la línea del proveedor debajo) o
    lado a lado-."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    alto_mayor = max(ay1 - ay0, by1 - by0)

    solapa_x = ax0 < bx1 and bx0 < ax1
    if solapa_x:
        if ay0 >= by1:
            separacion = ay0 - by1
        elif by0 >= ay1:
            separacion = by0 - ay1
        else:
            separacion = 0  # también se solapan en y: seguro cerca
        if separacion <= alto_mayor * distancia_rel:
            return True

    solapa_y = ay0 < by1 and by0 < ay1
    if solapa_y:
        if ax0 >= bx1:
            separacion = ax0 - bx1
        elif bx0 >= ax1:
            separacion = bx0 - ax1
        else:
            separacion = 0
        if separacion <= alto_mayor * distancia_rel:
            return True

    return False


def fusionar_marcas(marcas, distancia_rel=DISTANCIA_FUSION_REL):
    """Une, en su envolvente, las cajas de `marcas` que forman un solo
    letrero (ver `_cerca`). Repite hasta que no haya más uniones: una unión
    en cadena (a se pega a b, b se pega a c) tiene que converger en una sola
    caja aunque a y c no estén directamente cerca."""
    cajas = list(marcas)
    fusiono = True
    while fusiono:
        fusiono = False
        for i in range(len(cajas)):
            for j in range(i + 1, len(cajas)):
                if _cerca(cajas[i], cajas[j], distancia_rel):
                    a, b = cajas[i], cajas[j]
                    envolvente = (
                        min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    cajas = [c for k, c in enumerate(cajas) if k not in (i, j)] + [envolvente]
                    fusiono = True
                    break
            if fusiono:
                break
    return cajas


def promover_monogramas(marcas, otras, texto_por_caja, distancia_rel=DISTANCIA_FUSION_REL):
    """v4: el logo de fondo es un lockup de dos partes -el monograma
    LOGO_MONOGRAMA ("CV") pegado arriba de una caja de CAPVERSE-, así que el
    OCR a veces lo devuelve como dos cajas que se superponen: sin margen que
    las separe, la imagen entera caía en manual (`choca_con_texto`, hasta
    v7). Promueve a `marcas` una caja de `otras` sólo si su texto (vía `texto_por_caja`) es EXACTAMENTE
    LOGO_MONOGRAMA -nunca 'CVX', 'ACV', 'CV2'- y está pegada (mismo criterio
    que `fusionar_marcas`, ver `_cerca`) a alguna caja de `marcas`. Un "CV"
    lejos de cualquier CAPVERSE -p. ej. bordado en una gorra a la venta- no se
    toca nunca: se queda en `otras`.

    Una sola pasada contra las `marcas` originales alcanza: no hace falta
    repetir hasta converger (a diferencia de `fusionar_marcas`, acá no hay
    cadenas -el monograma no se pega a otro monograma).

    Devuelve (marcas_ampliadas, otras_sin_las_promovidas)."""
    promovidas, resto = [], []
    for caja in otras:
        texto = texto_por_caja.get(caja, '')
        si_promueve = (
            texto == deteccion.LOGO_MONOGRAMA
            and any(_cerca(caja, marca, distancia_rel) for marca in marcas))
        (promovidas if si_promueve else resto).append(caja)
    return list(marcas) + promovidas, resto
