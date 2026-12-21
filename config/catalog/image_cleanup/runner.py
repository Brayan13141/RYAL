"""Orquestación: manifiesto → original → detección → relleno → revisión.

El manifiesto sale de la BD de producción (la local no lo es) y los originales se
bajan siempre de la tienda: config/media/ local está parado en junio y el
servidor es la fuente de verdad. Nada acá escribe en la BD ni en products/.
"""
import importlib.metadata
import json
import os
import tempfile
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image, ImageOps

from . import contact_sheet, deteccion, producto, relleno, triage

BASE_URL = 'https://ryalsneackers.com/media/'
TIPOS = frozenset({'inactivo', 'pendiente', 'activo'})
CARPETAS = frozenset({'products', 'pending'})

# v8: pedazos de la marca o de la línea del proveedor que el OCR lee cuando
# el tapado dejó restos ("CAPVE E" -> "CAPVEE", "RSE", "Factory Direct"). Dentro
# de una zona tapada cuentan como la marca que persiste (ver `procesar`).
PEDAZOS_DE_MARCA = ('CAPV', 'VERSE', 'RSE', 'DIRECT', 'SUPPLIER', 'CHINAS')


class ManifiestoInvalido(ValueError):
    pass


class IntegridadEnDiscoRota(Exception):
    """El archivo ya codificado, re-decodificado, no coincide con el original
    re-leído desde _original/ (con la misma normalización)."""


@dataclass(frozen=True)
class Entrada:
    tipo: str
    nombre: str
    ruta: str


_CARACTERES_PROHIBIDOS = frozenset('\\:')


def _validar_ruta(ruta, n):
    """Se parsea como PurePosixPath, así que sin este chequeo un '\\' o ':' de
    Windows (separador de unidad, alternate data stream) no se detecta: ver I1."""
    if any(c in _CARACTERES_PROHIBIDOS or ord(c) < 32 for c in ruta):
        raise ManifiestoInvalido(f'línea {n}: ruta con caracteres inválidos: {ruta!r}')
    p = PurePosixPath(ruta)
    if p.is_absolute() or '..' in p.parts or len(p.parts) != 2 or p.parts[0] not in CARPETAS:
        raise ManifiestoInvalido(f'línea {n}: ruta fuera de products/ o pending/: {ruta!r}')
    nombre_archivo = p.parts[-1]
    if nombre_archivo != nombre_archivo.strip(' .'):
        raise ManifiestoInvalido(
            f'línea {n}: nombre de archivo con espacio o punto al borde: {ruta!r}')


def leer_manifiesto(path):
    entradas, vistas, vistas_casefold = [], set(), {}
    for n, linea in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        if not linea.strip():
            continue
        partes = linea.split('|')
        if len(partes) != 3:
            raise ManifiestoInvalido(f'línea {n}: se esperaban 3 campos tipo|nombre|ruta')
        tipo, nombre, ruta = (x.strip() for x in partes)
        if tipo not in TIPOS:
            raise ManifiestoInvalido(f'línea {n}: tipo desconocido {tipo!r}')
        _validar_ruta(ruta, n)
        if ruta in vistas:
            continue
        clave = ruta.casefold()
        if clave in vistas_casefold:
            raise ManifiestoInvalido(
                f'línea {n}: rutas que sólo difieren en mayúsculas (Windows las '
                f'trata como una): {vistas_casefold[clave]!r} y {ruta!r}')
        vistas_casefold[clave] = ruta
        vistas.add(ruta)
        entradas.append(Entrada(tipo, nombre, ruta))
    return entradas


def bajar_http(url, timeout=60):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 ryal-limpieza'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def escribir_atomico(destino, datos):
    """Nunca deja un archivo a medias: un Ctrl-C deja el anterior o ninguno.

    El temporal empieza con punto (M11): un scp de la carpeta no lo levanta y un
    listado normal no lo confunde con un resultado."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=f'.{destino.name}.', suffix='.part')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(datos)
        os.replace(tmp, destino)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _dentro_de(destino, base):
    """Segunda barrera además de _validar_ruta (I1): la ruta ya resuelta tiene
    que caer dentro de `base`, o se rechaza."""
    if not destino.resolve().is_relative_to(base.resolve()):
        raise ValueError(f'ruta fuera de {base.name}/: {destino!r}')


def obtener_original(entrada, media_root, bajar=None, intentos=2):
    bajar = bajar or bajar_http
    base = Path(media_root) / '_original'
    destino = base / entrada.ruta
    _dentro_de(destino, base)
    if destino.exists():
        return destino
    url = BASE_URL + urllib.parse.quote(entrada.ruta)
    ultimo = None
    for _ in range(intentos):
        try:
            datos = bajar(url)
            Image.open(BytesIO(datos)).verify()
            break
        except Exception as exc:
            ultimo = exc
    else:
        raise RuntimeError(f'no se pudo bajar {url}: {ultimo}')
    escribir_atomico(destino, datos)
    return destino


EXTENSIONES_SOPORTADAS = frozenset({'.jpg', '.jpeg', '.png', '.webp'})


def codificar_imagen(pixeles, ext, icc_profile=None):
    """Codifica `pixeles` a bytes según la extensión. No escribe a disco: quien
    llama decide si los bytes se escriben (permite verificar antes de grabar)."""
    img = Image.fromarray(pixeles)
    buf = BytesIO()
    extra = {'icc_profile': icc_profile} if icc_profile else {}
    if ext in ('.jpg', '.jpeg'):
        img.save(buf, 'JPEG', quality=95, subsampling=0, **extra)
    elif ext == '.png':
        img.save(buf, 'PNG', **extra)
    elif ext == '.webp':
        img.save(buf, 'WEBP', quality=95, **extra)
    else:
        raise ValueError(f'extensión no soportada: {ext}')
    return buf.getvalue()


def guardar_imagen(pixeles, destino, icc_profile=None):
    destino = Path(destino)
    datos = codificar_imagen(pixeles, destino.suffix.lower(), icc_profile)
    escribir_atomico(destino, datos)


TERMINALES = frozenset({'ok', 'sin_marca', 'manual', 'descartada'})

MODOS_DIRECTOS = frozenset({'RGB', 'L'})
MODOS_CON_ALPHA = frozenset({'RGBA', 'LA', 'P'})

# Tolerancia de la verificación post-codificado (I4): calibrada sobre las 5
# imágenes de prueba. Para .png la comparación es exacta (Δ = 0), sin tolerancia.
TOL_MEDIA = 2
TOL_P99 = 12


def _se_tocan(a, b):
    """True si las cajas `a` y `b` se superponen o se tocan."""
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def _verificar_integridad_en_disco(ruta_original, datos_codificados, fuera_de_mascara, ext):
    """Decodifica lo que se va a escribir y lo compara, fuera de la unión de
    máscaras, contra el original re-leído desde disco (misma normalización que
    en `procesar`). Ve lo que el assert en memoria no puede: máscara mal
    proyectada al pegar, modo mal convertido, o un encoder roto."""
    with Image.open(ruta_original) as im:
        referencia = ImageOps.exif_transpose(im).convert('RGB')
    referencia = np.asarray(referencia, dtype=np.int16)
    with Image.open(BytesIO(datos_codificados)) as im:
        decodificada = np.asarray(im.convert('RGB'), dtype=np.int16)
    if not fuera_de_mascara.any():
        return
    delta = np.abs(referencia[fuera_de_mascara] - decodificada[fuera_de_mascara])
    if ext == '.png':
        if (delta != 0).any():
            raise IntegridadEnDiscoRota(
                'integridad_en_disco: píxeles fuera de la máscara cambiaron al codificar (PNG)')
        return
    media = float(delta.mean())
    p99 = float(np.percentile(delta, 99))
    if media > TOL_MEDIA or p99 > TOL_P99:
        raise IntegridadEnDiscoRota(
            f'integridad_en_disco: media={media:.2f} (tol {TOL_MEDIA}) '
            f'p99={p99:.2f} (tol {TOL_P99})')


def procesar(entrada, *, media_root, detectar, overrides=None, bajar=None,
             silueta=None, tapar=relleno.tapar_con_pared):
    clase = triage.clase_de(entrada.nombre, overrides, ruta=entrada.ruta)
    # Se baja siempre, incluso lo que termina en manual: las hojas de revisión
    # muestran el original (_original/), así que tiene que existir en disco.
    ruta_original = obtener_original(entrada, media_root, bajar)
    if clase == triage.MANUAL:
        return {'resultado': 'manual', 'motivo': 'override', 'clase': clase}

    ext = Path(entrada.ruta).suffix.lower()
    if ext not in EXTENSIONES_SOPORTADAS:
        return {'resultado': 'manual', 'motivo': 'formato', 'clase': clase}

    with Image.open(ruta_original) as im:
        icc = im.info.get('icc_profile')
        original = ImageOps.exif_transpose(im)
        modo = original.mode
        if modo not in MODOS_DIRECTOS:
            opaco = False
            if modo in MODOS_CON_ALPHA:
                canal_alpha = np.asarray(original.convert('RGBA').getchannel('A'))
                opaco = bool((canal_alpha == 255).all())
            if not opaco:
                return {'resultado': 'manual', 'motivo': 'modo', 'clase': clase}
        original = original.convert('RGB')
    original.info.pop('exif', None)  # que detectar() no reciba nada que el OCR pueda re-rotar

    ancho, alto = original.size
    marcas, otras, mixtas, texto_otras = detectar(original)
    # v4: promueve a marca el/los "CV" pegados a un CAPVERSE (el logo de
    # fondo es un lockup de dos partes) antes de fusionar y de calcular
    # ninguna zona: así las promovidas salen de `otras` y ya no limitan la
    # zona como si fueran texto vecino.
    marcas, otras = relleno.promover_monogramas(marcas, otras, texto_otras)
    if mixtas:
        # I3a: CAPVERSE pegado a otro texto en la misma línea (p. ej.
        # "CAPVERSE HATS"). No se procesa a medias, aunque haya otras marcas
        # limpias en la misma imagen.
        return {'resultado': 'manual', 'motivo': 'texto_extra', 'clase': clase}
    if not marcas:
        return {'resultado': 'sin_marca', 'motivo': '', 'clase': clase}
    for x0, y0, x1, y1 in marcas:
        if x1 <= x0 or y1 <= y0:
            # M5: caja degenerada (0 o negativo de ancho/alto).
            return {'resultado': 'manual', 'motivo': 'caja_invalida', 'clase': clase}

    # El alto de palabra sale de las cajas sueltas, antes de fusionar: una
    # caja fusionada (CAPVERSE + la línea del proveedor) no es una palabra.
    alto_palabra = max(y1 - y0 for _, y0, _, y1 in marcas)
    # v3: el letrero es un bloque -CAPVERSE y la línea del proveedor pegada
    # debajo, cuando aparece- así que se fusionan antes de calcular ninguna zona.
    marcas = relleno.fusionar_marcas(marcas)

    # La silueta del producto (u2net) se calcula una sola vez por imagen, y
    # sólo si hace falta -nunca en una imagen sin marca (ver el `return
    # sin_marca` de arriba). v8: se filtra antes de usarla (ver
    # relleno.filtrar_escudo): u2net a veces toma las letras del letrero como
    # producto, y el escudo las protegía del tapado (ZA-341, ZA-331).
    if silueta is None:
        silueta = producto.Silueta()
    mascara_producto = relleno.filtrar_escudo(silueta.mascara(original), marcas, alto_palabra)

    # v8: todo el letrero de neón -palabra, dibujo o corona, eslogan y
    # marco- se tapa con el color de la pared, restando la silueta del
    # producto para que nunca se toque. También un logo chico de fondo: ya no
    # hay camino LaMa (Bryan aprobó el resultado el 2026-09-28).
    array_original = np.asarray(original)
    resultado_img = original
    mascaras_tapado = []  # [(zona, mascara_efectiva), ...]
    for caja in marcas:
        zona = relleno.zona_neon(array_original, caja, otras, mascara_producto, alto_palabra)
        resultado_img, mascara_efectiva = tapar(resultado_img, zona, mascara_producto)
        mascaras_tapado.append((zona, mascara_efectiva))
    zonas = [z for z, _ in mascaras_tapado]

    # I3b: la marca no puede sobrevivir. Se vuelve a detectar sobre el
    # resultado; si dentro de una zona tapada el OCR sigue viendo la marca
    # (entera o mixta) o un pedazo de ella ("CAPVE E", "RSE": v8, los falsos
    # ok de ZA-341/ZA-331), no se escribe nada. Fuera de las zonas no cuenta:
    # un logo chico de fondo que el OCR no vio al principio se queda (Bryan,
    # 2026-09-28).
    marcas_post, _, mixtas_post, texto_post = detectar(resultado_img)
    sospechosas = list(marcas_post) + list(mixtas_post) + [
        caja for caja, texto in texto_post.items()
        if any(pedazo in texto for pedazo in PEDAZOS_DE_MARCA)]
    if any(_se_tocan(caja, zona) for caja in sospechosas for zona in zonas):
        return {'resultado': 'manual', 'motivo': 'marca_persiste', 'clase': clase}

    mascara_union = np.zeros((alto, ancho), dtype=bool)
    for _, mascara_efectiva in mascaras_tapado:
        mascara_union |= np.asarray(mascara_efectiva) > 0
    fuera = ~mascara_union
    array_resultado = np.asarray(resultado_img)

    # v5: garantía aparte de la unión de máscaras de arriba -donde la máscara
    # de producto (ya filtrada) es sólida (255), el resultado tiene que ser
    # idéntico al original SIN IMPORTAR qué diga la máscara efectiva del
    # tapado. Si la resta del producto (relleno.tapar_con_pared) tuviera un
    # bug, o un `tapar` roto la ignorara, este assert lo agarra igual.
    producto_solido = mascara_producto == 255
    if producto_solido.any() and not np.array_equal(
            array_original[producto_solido], array_resultado[producto_solido]):
        return {'resultado': 'descartada', 'motivo': 'producto_tocado', 'clase': clase}

    if not np.array_equal(array_original[fuera], array_resultado[fuera]):
        return {'resultado': 'descartada', 'motivo': 'integridad', 'clase': clase}

    datos = codificar_imagen(array_resultado, ext, icc_profile=icc)
    try:
        _verificar_integridad_en_disco(ruta_original, datos, fuera, ext)
    except IntegridadEnDiscoRota as exc:
        return {'resultado': 'descartada', 'motivo': str(exc), 'clase': clase}

    destino_review = Path(media_root) / '_review' / entrada.ruta
    _dentro_de(destino_review, Path(media_root) / '_review')
    escribir_atomico(destino_review, datos)
    return {
        'resultado': 'ok', 'motivo': '', 'clase': clase,
        'marcas': len(zonas),
        'mascaras': [list(z) for z in zonas],
        'cambiado': round(float(mascara_union.mean()), 6),
    }


def cargar_estado(path):
    p = Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}


def guardar_estado(path, estado):
    datos = json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True)
    escribir_atomico(path, datos.encode('utf-8'))


VERSION_ALGORITMO = 8  # M6: subir a mano cuando cambie la lógica sin que cambie
# ninguna constante de arriba (p. ej. el orden de los chequeos en `procesar`).
# v3: LINEAS_PROVEEDOR (deteccion.py) + fusionar_marcas antes de la máscara
# (relleno.py) -el estado de la corrida anterior queda con huella vieja y se
# reprocesa solo.
# v4: promover_monogramas (relleno.py) -el "CV" pegado a un CAPVERSE de fondo
# se promueve a marca antes de fusionar; el estado de la corrida anterior
# queda con huella vieja y se reprocesa solo.
# v5: zona_letrero + tapar_con_pared (relleno.py) + producto.py (silueta
# u2net, escudo del producto) -un letrero grande (>= AREA_LETRERO_MIN) se tapa
# con la pared en vez de LaMa; el estado de la corrida anterior queda con
# huella vieja y se reprocesa solo.
# v6: AREA_LETRERO_MIN sube de 0.03 a 0.10 para descartar carteles de neón
# pequeños que dejaban fantasma de la palabra; el estado anterior queda con
# huella vieja y se reprocesa solo.
# v7: la silueta del producto se calcula (y protege) para CUALQUIER marca, no
# sólo el letrero grande -relleno.proteger_producto restaura el producto
# después de cada relleno de LaMa; el estado anterior queda con huella vieja y
# se reprocesa solo.
# v8: la zona es el neón completo (relleno.zona_neon), todas las marcas se
# tapan con la pared (sin LaMa), el escudo se filtra (relleno.filtrar_escudo)
# y marca_persiste sólo mira dentro de las zonas tapadas.


def _version_rapidocr():
    try:
        return importlib.metadata.version('rapidocr_onnxruntime')
    except importlib.metadata.PackageNotFoundError:
        return 'desconocida'


def _version_onnxruntime():
    try:
        return importlib.metadata.version('onnxruntime')
    except importlib.metadata.PackageNotFoundError:
        return 'desconocida'


def _version_rembg():
    try:
        return importlib.metadata.version('rembg')
    except importlib.metadata.PackageNotFoundError:
        return 'desconocida'


def _huella_parametros():
    """Parámetros que afectan el resultado (M2): si alguno cambia entre corridas,
    una entrada terminal se reprocesa aunque su clase no haya cambiado. Valores
    JSON-planos (listas, no tuplas): así la huella recién calculada compara igual
    a la que vuelve de estado.json tras un round-trip por JSON."""
    return {
        'version_algoritmo': VERSION_ALGORITMO,
        'marca': deteccion.MARCA,
        'confianza_min': deteccion.CONFIANZA_MIN,
        'difuminado_pared': relleno.DIFUMINADO_PARED,
        'neon_delta': relleno.NEON_DELTA,
        'neon_unir': relleno.NEON_UNIR,
        'neon_pad': relleno.NEON_PAD,
        'ventana_lateral_rel': relleno.VENTANA_LATERAL_REL,
        'ventana_arriba_rel': relleno.VENTANA_ARRIBA_REL,
        'escudo_min_rel': relleno.ESCUDO_MIN_REL,
        'escudo_corte_min': relleno.ESCUDO_CORTE_MIN,
        'escudo_corte_ancho_min': relleno.ESCUDO_CORTE_ANCHO_MIN,
        'pedazos_de_marca': list(PEDAZOS_DE_MARCA),
        'producto_modelo': producto.MODELO,
        'producto_umbral_bajo': producto.UMBRAL_BAJO,
        'producto_umbral_alto': producto.UMBRAL_ALTO,
        'version_ocr': _version_rapidocr(),
        'version_onnxruntime': _version_onnxruntime(),
        'version_rembg': _version_rembg(),
        'tol_media': TOL_MEDIA,
        'tol_p99': TOL_P99,
    }


class _SiluetaPerezosa:
    """Una sola producto.Silueta para toda la corrida, construida recién en la
    primera imagen que la necesita. Cada Silueta abre una sesión nueva de u2net
    (~170 MB más la arena de onnxruntime): construir una por imagen agotaba la
    RAM de la laptop a las ~35 imágenes."""

    def __init__(self):
        self._silueta = None

    def mascara(self, imagen):
        if self._silueta is None:
            self._silueta = producto.Silueta()
        return self._silueta.mascara(imagen)


def correr(entradas, *, media_root, detectar, estado_path, overrides=None, bajar=None,
           log=print):
    for carpeta in ('_original', '_review'):
        for huerfano in (Path(media_root) / carpeta).glob('**/*.part'):
            huerfano.unlink(missing_ok=True)

    estado = cargar_estado(estado_path)
    huella_actual = _huella_parametros()
    silueta = _SiluetaPerezosa()
    total = len(entradas)
    for i, e in enumerate(entradas, 1):
        previo = estado.get(e.ruta)
        clase = triage.clase_de(e.nombre, overrides, ruta=e.ruta)
        if (previo and previo['resultado'] in TERMINALES
                and previo.get('clase') == clase
                and previo.get('huella') == huella_actual):
            continue
        try:
            r = procesar(e, media_root=media_root, detectar=detectar,
                         overrides=overrides, bajar=bajar, silueta=silueta)
        except Exception as exc:
            r = {'resultado': 'error', 'motivo': f'{type(exc).__name__}: {exc}', 'clase': clase}
        if r['resultado'] != 'ok':
            # M1: no dejar un _review viejo de una corrida anterior (ok → cualquier otra cosa).
            (Path(media_root) / '_review' / e.ruta).unlink(missing_ok=True)
        r.update(nombre=e.nombre, tipo=e.tipo, huella=huella_actual)
        estado[e.ruta] = r
        guardar_estado(estado_path, estado)
        log(f'[{i}/{total}] {e.nombre:10} {e.ruta} → {r["resultado"]} {r["motivo"]}'.rstrip())
    return resumen(entradas, estado)


def resumen(entradas, estado):
    res = Counter()
    motivos = Counter()
    for e in entradas:
        r = estado.get(e.ruta)
        if r is None:
            res['sin_procesar'] += 1
            continue
        res[r['resultado']] += 1
        if r['resultado'] == 'manual':
            motivos[r['motivo']] += 1
    salida = {k: res.get(k, 0)
              for k in ('ok', 'sin_marca', 'manual', 'descartada', 'error', 'sin_procesar')}
    salida['motivos'] = dict(motivos)
    return salida


def rutas_para_subir(estado, entradas):
    """I1b: de `estado`, las rutas listas para que Task 9 las suba a producción.

    Sólo entran las que son `ok`, con la huella de parámetros de HOY
    (`_huella_parametros()`, no la que quedó grabada cuando se procesaron) y
    cuya ruta sigue en `entradas` (el manifiesto de hoy). Sin este filtro, un
    `ok` de una corrida vieja -otro algoritmo, o una ruta que salió del
    manifiesto- llegaría a `subir.txt` sin haber pasado por la corrida actual.
    Devuelve (rutas ordenadas, conteo de exclusiones por razón: `huella_vieja`,
    `fuera_del_manifiesto`)."""
    rutas_manifiesto = {e.ruta for e in entradas}
    huella_actual = _huella_parametros()
    rutas, excluidas = [], {'huella_vieja': 0, 'fuera_del_manifiesto': 0}
    for ruta, r in estado.items():
        if r.get('resultado') != 'ok':
            continue
        if ruta not in rutas_manifiesto:
            excluidas['fuera_del_manifiesto'] += 1
            continue
        if r.get('huella') != huella_actual:
            excluidas['huella_vieja'] += 1
            continue
        rutas.append(ruta)
    return sorted(rutas), excluidas


CONTEXTO_HOJA = 0.6  # margen alrededor de la zona borrada en las hojas ok_NN, relativo a su lado mayor
MAX_ASPECTO_HOJA = 2.0  # I2: relación de aspecto máxima del recorte con zoom (ancho:alto o alto:ancho)


def _expandir_al_menos(lo, hi, minimo, limite):
    """Agranda el rango [lo, hi) hasta que mida al menos `minimo`, repartido a
    ambos lados y acotado a [0, limite]. Si un lado se topa con el borde antes
    de llegar a la mitad que le tocaba, el resto se lo lleva el otro lado -así
    se usa contexto real de la foto en vez de dejar el recorte corto."""
    falta = minimo - (hi - lo)
    if falta <= 0:
        return lo, hi
    lo2 = max(0, lo - falta / 2)
    hi2 = min(limite, hi + falta / 2)
    usado = (lo - lo2) + (hi2 - hi)
    restante = falta - usado
    if restante > 0:
        if lo2 <= 0:
            hi2 = min(limite, hi2 + restante)
        elif hi2 >= limite:
            lo2 = max(0, lo2 - restante)
    return lo2, hi2


def _recorte_con_contexto(imagen, mascaras, contexto=CONTEXTO_HOJA, max_aspecto=MAX_ASPECTO_HOJA):
    """Recorte con zoom a la unión de `mascaras`, con `contexto` de margen
    alrededor. I2: se acota la relación de aspecto a `max_aspecto` -una máscara
    de banner (ancha y baja) da un recorte ilegible en la hoja de contacto- así
    que si hace falta se agranda el alto con contexto real de la foto, hasta
    los bordes de la imagen."""
    ancho, alto = imagen.size
    x0 = min(m[0] for m in mascaras)
    y0 = min(m[1] for m in mascaras)
    x1 = max(m[2] for m in mascaras)
    y1 = max(m[3] for m in mascaras)
    mx = (x1 - x0) * contexto
    my = (y1 - y0) * contexto
    x0 = max(0, x0 - mx)
    y0 = max(0, y0 - my)
    x1 = min(ancho, x1 + mx)
    y1 = min(alto, y1 + my)
    ancho_recorte = x1 - x0
    if ancho_recorte > 0:
        alto_minimo = ancho_recorte / max_aspecto
        if (y1 - y0) < alto_minimo:
            y0, y1 = _expandir_al_menos(y0, y1, alto_minimo, alto)
    return imagen.crop((int(x0), int(y0), int(x1), int(y1)))


def _celda_antes_despues(ruta_original, ruta_review, mascaras):
    """Antes | después, recortado con zoom a la unión de `mascaras`. Vertical
    (antes arriba, después abajo) cuando la zona es más ancha que alta -es el
    caso normal de un banner CAPVERSE- para no aplastar el collage a una tira
    ilegible; lado a lado en el resto de los casos. M3: el original se lee sin
    normalizar EXIF (a diferencia de `_review`, que ya está normalizado), así
    que hay que transponerlo acá también -si no, el recorte "antes" no cae en
    la misma zona que el "después"."""
    with Image.open(ruta_original) as im:
        recorte_antes = _recorte_con_contexto(ImageOps.exif_transpose(im).convert('RGB'), mascaras)
    with Image.open(ruta_review) as im:
        recorte_despues = _recorte_con_contexto(im.convert('RGB'), mascaras)
    ancho_zona, alto_zona = recorte_antes.size
    if ancho_zona > alto_zona:
        tamano = (max(recorte_antes.size[0], recorte_despues.size[0]),
                  recorte_antes.size[1] + recorte_despues.size[1])
        pos_despues = (0, recorte_antes.size[1])
    else:
        tamano = (recorte_antes.size[0] + recorte_despues.size[0],
                  max(recorte_antes.size[1], recorte_despues.size[1]))
        pos_despues = (recorte_antes.size[0], 0)
    combinada = Image.new('RGB', tamano, (20, 20, 20))
    combinada.paste(recorte_antes, (0, 0))
    combinada.paste(recorte_despues, pos_despues)
    return combinada


def generar_hojas(entradas, estado, media_root):
    root = Path(media_root)
    destino = root / '_review' / '_hojas'
    destino.mkdir(parents=True, exist_ok=True)
    for vieja in destino.glob('*.jpg'):
        vieja.unlink()

    ok, revisar, sin_marca = [], [], []
    for e in entradas:
        r = estado.get(e.ruta)
        if r is None:
            continue
        nombre_archivo = Path(e.ruta).name  # M4: distingue cuál de varias fotos del producto es
        resultado = r['resultado']
        if resultado == 'ok':
            marcas = r.get('marcas', 0)
            etiqueta = f'{e.nombre} {nombre_archivo} {marcas} marca(s)'
            mascaras = [tuple(m) for m in r.get('mascaras', [])]
            try:
                if not mascaras:
                    raise ValueError('sin máscaras')
                celda = _celda_antes_despues(
                    root / '_original' / e.ruta, root / '_review' / e.ruta, mascaras)
            except Exception:
                celda = root / '_review' / e.ruta  # hojas_de_contacto marca "(sin imagen)" si tampoco abre
            ok.append((r.get('cambiado', 0.0), etiqueta, celda))
        elif resultado == 'sin_marca':
            sin_marca.append((f'{e.nombre} {nombre_archivo} sin_marca', root / '_original' / e.ruta))
        else:
            revisar.append((f'{e.nombre} {nombre_archivo} {resultado} {r["motivo"]}',
                            root / '_original' / e.ruta))
    ok.sort(key=lambda t: -t[0])  # las de mayor cambio primero

    escritas = []
    familias = (
        # I2: celdas más grandes y menos columnas para 'ok' -es la única hoja
        # que tiene que mostrar detalle (qué quedó dentro de la máscara).
        ('ok', [(etq, celda) for _, etq, celda in ok], {'celda': 600, 'columnas': 3}),
        ('revisar', revisar, {}),
        ('sin_marca', sin_marca, {}),
    )
    for prefijo, items, kw in familias:
        for n, hoja in enumerate(contact_sheet.hojas_de_contacto(items, **kw), 1):
            ruta = destino / f'{prefijo}_{n:02d}.jpg'
            hoja.save(ruta, quality=88)
            escritas.append(ruta)
    return escritas
