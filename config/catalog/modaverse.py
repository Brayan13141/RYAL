# -*- coding: utf-8 -*-
"""Utilidades compartidas para URLs de modaverse.

El catálogo guarda el supplier_url en dos formatos según cuándo se cargó:
  - nuevo:  https://www.modaverse.vip/#/proinfo/{pid}
  - viejo:  https://www.modaverse.vip/#/product/{categoryId}?pid={pid}
El productId (pid) es el identificador estable; comparar por pid (no por el
string completo de la URL) reconcilia ambos formatos y evita duplicados.
"""
import json as _json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

_PID_RE = re.compile(r'/proinfo/(\w+)|[?&]pid=(\w+)')

# Elimina desde el primer carácter CJK/ideográfico/fullwidth en adelante.
# Cubre: CJK Unified (4E00-9FFF), Extension A (3400-4DBF),
# CJK Symbols & Punctuation (3000-303F), Fullwidth/Halfwidth (FF00-FFEF).
_CJK_SUFFIX_RE = re.compile(r'\s*[　-〿㐀-䶿一-鿿＀-￯].*$')


def clean_spec_value(s: str) -> str:
    """Quita sufijos de caracteres CJK/fullwidth y whitespace residual."""
    return _CJK_SUFFIX_RE.sub('', s).strip()


def pid_from_url(url: str | None) -> str | None:
    """Extrae el productId de cualquier formato de URL modaverse, o None."""
    m = _PID_RE.search(url or '')
    if not m:
        return None
    return m.group(1) or m.group(2)


def parse_specifications(spec_list):
    """Convierte productSpecificationsList de modaverse en {'sizes': [...], 'colors': [...]}.

    - Agrupa por foreignLanguageName1 (case-insensitive):
        'talla'/'size'/'尺寸'/'尺码' → sizes ; 'color'/'颜色' → colors.
      Otras dimensiones se ignoran.
    - Valor visible = foreignLanguageName2; si vacío, fallback a specificationsValue.
    - Dedup dentro de cada dimensión preservando orden de aparición.
      El dedup es exact-match / case-sensitive: 'M' y 'm' se consideran
      valores distintos.
    - Tolera None / lista vacía.
    """
    sizes, colors = [], []
    for entry in (spec_list or []):
        dim = (entry.get('foreignLanguageName1') or '').strip().lower()
        raw = (entry.get('foreignLanguageName2') or '').strip() \
            or (entry.get('specificationsValue') or '').strip()
        val = clean_spec_value(raw)
        if not val:
            continue
        if 'talla' in dim or 'size' in dim or '尺寸' in dim or '尺码' in dim:
            if val not in sizes:
                sizes.append(val)
        elif 'color' in dim or '颜色' in dim:
            if val not in colors:
                colors.append(val)
        # otras dimensiones → ignorar silenciosamente
    return {'sizes': sizes, 'colors': colors}


def read_modaverse_json(json_path=None):
    """Lee scraped_modaverse.json del root del repo. Devuelve el dict o None.
    Parámetro json_path opcional para tests (inyección de fixture)."""
    if json_path is None:
        json_path = Path(__file__).resolve().parents[2] / 'scraped_modaverse.json'
    path = Path(json_path)
    if not path.exists():
        return None
    with open(path, encoding='utf-8') as f:
        return _json.load(f)


def category_filter_ids(categories_tree, keywords) -> set:
    """IDs de categoría (padre + subs) que coinciden con alguna keyword.
    Match en el padre incluye todas sus subs; match en una sub incluye su padre.
    Sin distinción de mayúsculas. Mismo criterio que el scraper --category."""
    kws = [k.lower() for k in keywords]
    ids = set()
    for cat in categories_tree:
        name = (cat.get('name_es') or cat.get('name_zh') or '').lower()
        if any(kw in name for kw in kws):
            ids.add(cat['id'])
            for sub in cat.get('subcategories', []):
                ids.add(sub['id'])
        else:
            for sub in cat.get('subcategories', []):
                sname = (sub.get('name_es') or sub.get('name_zh') or '').lower()
                if any(kw in sname for kw in kws):
                    ids.add(sub['id'])
                    ids.add(cat['id'])
    return ids


def precio_proveedor(p):
    """Precio del proveedor para una entrada del JSON, como Decimal, o None.

    El JSON trae `price_mxn` en 0 para una parte del catálogo; eso no es un
    precio de $0, es un hueco (al crearlos, load_productos cae a un default por
    categoría). Sincronizar contra ese 0 destruiría el precio bueno.
    """
    raw = p.get('price_mxn') or p.get('price_usd') or 0
    try:
        val = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return val if val > 0 else None


def sincronizar_precio(prod, precio):
    """Aplica el precio del proveedor a un Product respetando ediciones manuales.

    `modaverse_price` es el último precio visto del proveedor:
      - si `base_price == modaverse_price`, nadie lo tocó desde la última
        sincronización y el precio se actualiza;
      - si difieren, alguien lo editó en el panel y `base_price` no se toca —
        solo avanza la marca, para seguir al proveedor sin pisar la decisión;
      - si la marca es None (producto anterior a este campo), se adopta sin
        cambiar el precio: no hay forma de saber si fue editado.

    Devuelve la lista de campos que cambiaron, lista para `update_fields`.
    """
    if precio is None:
        return []
    campos = []
    marca = prod.modaverse_price
    if marca is not None and prod.base_price == marca and prod.base_price != precio:
        prod.base_price = precio
        campos.append('base_price')
    if marca != precio:
        prod.modaverse_price = precio
        campos.append('modaverse_price')
    return campos


def merge_scraped_products(existing_products, scraped_products, filter_ids):
    """Fusiona el resultado de una corrida `--category` con el JSON previo.

    Lo recién bajado manda: si la API acaba de devolver un producto para una
    categoría del filtro, esa versión reemplaza a la guardada, esté archivada
    donde esté.

    Preservar solo por `category_id` no alcanza. Una entrada que quedó con
    `category_id` nulo (respuesta degradada de la API → cae en 'General' con
    precio 0 y sin imágenes) no coincide con ningún id del filtro, así que se
    cuela en la lista de preservados y se vuelve **inmune** al mecanismo que
    debería repararla: el scraper la baja completa y la descarta por duplicada.
    Comparar también por sku rompe ese círculo, y de paso evita el sku duplicado
    cuando el proveedor mueve un producto a una categoría del filtro.

    Sin `filter_ids` (corrida completa) no hay nada que preservar: lo scrapeado
    es el JSON entero.
    """
    scraped = list(scraped_products)
    if not filter_ids:
        return scraped

    scraped_skus = {p.get('sku') for p in scraped if p.get('sku')}
    preservados = [
        p for p in existing_products
        if p.get('category_id') not in filter_ids and p.get('sku') not in scraped_skus
    ]
    return preservados + scraped


def esta_agotado(stock, yn_stock_for_zero, cantidad=1):
    """Regla única de falta de stock de Modaverse: la usan el scraper, el sync de
    stock de la tienda y el carrito del proveedor (`orders.cart_builder`).

    Falta stock cuando hay menos piezas que las pedidas, salvo que el producto se
    venda sin stock (`ynStockForZero` "1", "散货" en su sitio). Si ese campo no
    viene se asume "0": un agotado de más cuesta menos que vender algo que no llega.
    Sin dato de stock no se puede afirmar que falte.
    """
    if stock is None or isinstance(stock, bool):
        return False
    try:
        stock = float(stock)
    except (TypeError, ValueError):
        return False
    if stock >= cantidad:
        return False
    return str(yn_stock_for_zero or '0') != '1'


def status_proveedor(yn_launch, stock, yn_stock_for_zero):
    """`status` de un producto en scraped_modaverse.json.

    `ynLaunch` manda: si no está publicado, el stock no importa.
    """
    if str(yn_launch or '') != '1':
        return 'unlaunched'
    if esta_agotado(stock, yn_stock_for_zero):
        return 'out_of_stock'
    return 'available'


def registro_sano(p):
    """True si la entrada del JSON no es una carcasa.

    Las respuestas degradadas de la API dejan registros sin categoría, precio ni
    imagen y con stock 0 (778 de los 787 `out_of_stock` del JSON del 2026-09-15).
    Tomarlos por agotados marcaría cientos de productos que sí se venden.
    """
    try:
        precio = Decimal(str(p.get('price_mxn') or 0))
    except (InvalidOperation, TypeError, ValueError):
        return False
    return bool(p.get('sku') and p.get('category_id') and precio > 0)


# ── Nombres de subcategoría sin traducción ───────────────────────────────────
# Desde 2026-12-01 el proveedor manda subcategorías con `foreignLanguageName`
# nulo: el scraper cae a `categoryName` (chino) y ese nombre llegaba a la tienda.
# Las marcas de reloj recuperan el nombre que ya tenían, para que el slug caiga
# en la categoría existente y los relojes no se muden a una copia en chino.
_CJK_RE = re.compile(r'[　-〿㐀-䶿一-鿿＀-￯]')

_TRADUCCION_EXACTA = {
    '儿童尺码帽': 'Gorra infantil con talla',
    '百年灵': 'Breitling',
    '宝玑': 'Breguet',
    '宝珀': 'Blancpain',
    '伯爵': 'Piaget',
    '帝舵': 'TUDOR',
    '法兰克穆勒': 'Franck Muller',
    '沛纳海': 'Panerai',
    '潘多拉戒指': 'Anillos Pandora',
    '大牌牛仔裤': 'Jeans de marca',
    # Vistas en producción el 2026-12-28 (高奢 = de lujo).
    '热门运动服': 'Ropa deportiva',
    '蒂芙尼首饰': 'Joyería Tiffany',
    '蒂芙尼项链': 'Collares Tiffany',
    'APM首饰': 'Joyería APM',
    'APM戒指': 'Anillos APM',
    '潘多拉项链': 'Collares Pandora',
    '主题帽子': 'Gorra temática',
    '高奢T恤': 'Playeras de lujo',
    '高奢POLO': 'Polos de lujo',
    '高奢卫衣系列': 'Sudaderas de lujo',
    '高奢牛仔裤': 'Jeans de lujo',
    'Adidas Boston 13代（带碳柱）': 'Adidas Boston 13 (varillas de carbono)',
    'Adidas Evo SL (带碳板)': 'Adidas Evo SL (placa de carbono)',
    'Adidas Evo SL 2代 (带碳板)': 'Adidas Evo SL 2 (placa de carbono)',
    'Adidas Evo SL ATR(带防水，尼龙扭转片)': 'Adidas Evo SL ATR (impermeable)',
    'Adidas Por4 (带全掌碳柱)': 'Adidas Por4 (varillas de carbono)',
    'Adidas por5 (环形碳板 后跟电镀倒影)': 'Adidas Por5 (placa de carbono)',
    'Adios Pro Evo 1(带全掌碳柱)': 'Adios Pro Evo 1 (varillas de carbono)',
    'ASICS（亚瑟士）GEL-NYC': 'ASICS GEL-NYC',
    'Nike Air Max 720 系列': 'Nike Air Max 720',
    'Nike Shox TL 系列': 'Nike Shox TL',
    'Skechers（斯凯奇）Go Walk': 'Skechers Go Walk',
    'The North Face（北面）Glenclyffe Urban / Base Camp Voyager':
        'The North Face Glenclyffe Urban / Base Camp Voyager',
}

_TRADUCCION_PATRON = [
    (re.compile(r'^AA\s*尺码帽\s*(\d+)$'), 'Gorra con talla AA{}'),
    (re.compile(r'^AA\s*可调节帽子\s*(\d+)$'), 'Gorra ajustable AA{}'),
    (re.compile(r'^阿迪达斯\s*(\d+)$'), 'Adidas{}'),
]


def tiene_cjk(nombre) -> bool:
    return bool(_CJK_RE.search(nombre or ''))


def nombre_categoria(name_es, name_zh) -> str:
    """Nombre en español de una categoría del proveedor.

    `name_es` manda si ya está en español. Si viene vacío o en chino, se traduce
    desde `name_zh` con lo conocido; si no hay traducción, se devuelve el
    original (quien crea la categoría decide ocultarla, ver `tiene_cjk`).
    """
    es = (name_es or '').strip()
    if es and not tiene_cjk(es):
        return es
    zh = (name_zh or '').strip() or es
    if zh in _TRADUCCION_EXACTA:
        return _TRADUCCION_EXACTA[zh]
    for patron, plantilla in _TRADUCCION_PATRON:
        m = patron.match(zh)
        if m:
            return plantilla.format(m.group(1))
    return zh


def fusionar_arbol(vivo, previo):
    """Árbol de categorías vivo + las subcategorías que salieron del menú.

    El proveedor quita subcategorías de su menú pero su API las sigue sirviendo.
    Si el scraper solo recorre el árbol vivo, esos productos quedan fuera del
    sync de stock y de reconcile. Las que faltan en el vivo se conservan con
    `oculta: True` bajo el mismo padre; si vuelven al menú, manda la versión viva.
    Los padres que desaparecieron no se arrastran.
    """
    if not previo:
        return vivo
    previas = {c.get('id'): c.get('subcategories') or [] for c in previo}
    fusion = []
    for cat in vivo:
        subs = list(cat.get('subcategories') or [])
        vivas = {s.get('id') for s in subs}
        for s in previas.get(cat.get('id'), []):
            if s.get('id') not in vivas:
                subs.append({**s, 'oculta': True})
        fusion.append({**cat, 'subcategories': subs})
    return fusion


class ModaverseLoginError(RuntimeError):
    """El scraper no pudo iniciar sesión en Modaverse."""


def modaverse_login(client, api_base, user, password):
    """Inicia sesión y devuelve el accessToken para el header X-Access-Token.

    Desde ~2026-12-09 la API esconde `unitPrice` a quien no tiene sesión: sin
    token el scraper baja el catálogo con todos los precios vacíos y ningún
    precio se vuelve a sincronizar. Por eso un fallo aquí debe detener el scrape.
    `client` es cualquier objeto con `.post()` estilo httpx. El mensaje de error
    nunca incluye la contraseña.
    """
    if not user or not password:
        raise ModaverseLoginError(
            'Faltan MODAVERSE_USER / MODAVERSE_PASSWORD en el .env: sin sesión '
            'Modaverse no manda precios.'
        )
    data = client.post(
        f'{api_base}/user/login',
        json={'userAccount': user, 'password': password},
        timeout=30,
    ).json() or {}
    token = (data.get('data') or {}).get('accessToken') if data.get('success') else None
    if not token:
        raise ModaverseLoginError(
            f'Modaverse rechazó el login de {user}: {data.get("message") or "sin token"}'
        )
    return token


def cobertura_precios(products):
    """(con precio, total) de una lista de productos del JSON del scraper."""
    con = sum(1 for p in products if (p.get('price_mxn') or 0) > 0)
    return con, len(products)


def precios_suficientes(products, minimo=0.5):
    """False si menos de `minimo` de los productos trae precio: señal de que la
    sesión no sirvió y el scrape no debe pisar el JSON con precios vacíos."""
    con, total = cobertura_precios(products)
    return total == 0 or con / total >= minimo
