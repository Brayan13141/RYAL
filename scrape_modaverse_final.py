"""
Scraper para modaverse.vip — usa DynamicFetcher para capturar el árbol de categorías
y httpx POST para obtener todos los productos con su subcategoryId correcto.

Estrategia de scraping:
  1. Scrape plano (sin categoryId) — captura lo que devuelve la paginación global
  2. Scrape por cada categoría/subcategoría del árbol — garantiza cobertura completa
  Los resultados se deducan por productId.

Uso:
  python scrape_modaverse_final.py                          # scrape completo
  python scrape_modaverse_final.py --list                   # ver categorías disponibles
  python scrape_modaverse_final.py --category gorras        # solo gorras (fusiona con JSON)
  python scrape_modaverse_final.py --category gorras camisetas  # varias categorías
  python scrape_modaverse_final.py --category gorras --no-merge # sobreescribe JSON
  python scrape_modaverse_final.py --category gorras --dry-run  # reporta sin escribir
"""

import argparse
import json
import os
import re
import io
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import httpx

try:
    from scrapling.fetchers import DynamicFetcher
    _HAS_SCRAPLING = True
except ImportError:
    _HAS_SCRAPLING = False

sys.path.insert(0, str(Path(__file__).resolve().parent / 'config'))
from catalog.modaverse import (  # noqa: E402
    parse_specifications, merge_scraped_products, status_proveedor, nombre_categoria, fusionar_arbol,
    modaverse_login, ModaverseLoginError, cobertura_precios, precios_suficientes,
)

# ─── Argumentos ───────────────────────────────────────────────────────────────
_ap = argparse.ArgumentParser(description='Scraper modaverse.vip')
_ap.add_argument(
    '--category', nargs='+', metavar='KEYWORD',
    help='Filtrar por nombre de categoría (parcial, sin distinción de mayúsculas). '
         'Usa --list para ver los nombres disponibles.',
)
_ap.add_argument(
    '--list', action='store_true',
    help='Mostrar categorías disponibles y salir.',
)
_ap.add_argument(
    '--no-merge', action='store_true',
    help='Sobreescribir el JSON completo en lugar de fusionar con el existente '
         '(solo relevante con --category).',
)
_ap.add_argument(
    '--no-browser', action='store_true',
    help='Forzar modo httpx puro (sin scrapling/Playwright). Útil en servidores sin Chromium.',
)
_ap.add_argument(
    '--dry-run', action='store_true',
    help='No escribir el JSON: solo reportar qué cambiaría (altas, reemplazos y '
         'productos que se repararían de categoría). El JSON es la fuente del '
         'catálogo de producción — mirar antes de escribir.',
)
_args = _ap.parse_args()

# --no-browser fuerza el modo httpx aunque scrapling esté instalado
if _HAS_SCRAPLING and _args.no_browser:
    _HAS_SCRAPLING = False


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _normalize_image_url(raw: str) -> str:
    """Convierte filename parcial a URL completa usando el timestamp de 13 dígitos."""
    if not raw:
        return raw
    if raw.startswith('http'):
        return raw
    match = re.search(r'(\d{13})', raw)
    if not match:
        return raw
    ts_ms    = int(match.group(1))
    date_str = datetime.utcfromtimestamp(ts_ms / 1000).strftime('%Y%m%d')
    return f"https://api.modaverse.vip/kkd_boot/file/static/{date_str}/{raw}"


def parse_float(val):
    if val is None:
        return 0.0
    try:
        return float(val)
    except Exception:
        cleaned = re.sub(r"[^\d.]", "", str(val))
        try:
            return float(cleaned) if cleaned else 0.0
        except Exception:
            return 0.0


# ─── Constantes ───────────────────────────────────────────────────────────────

OUTPUT_PATH = str(Path(__file__).resolve().parent / 'scraped_modaverse.json')
INDEX_URL   = "https://www.modaverse.vip/#/index/US20260121113948017529"
API_BASE    = "https://api.modaverse.vip/kkd_boot"
PAGE_SIZE   = 100
MAX_RETRIES = 3

HEADERS = {
    'Content-Type':    'application/json',
    'Referer':         'https://www.modaverse.vip/',
    'Origin':          'https://www.modaverse.vip',
    'Accept':          'application/json, text/plain, */*',
    'Accept-Language': 'es-MX,es;q=0.9',
    'User-Agent':      ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/124.0.0.0 Safari/537.36'),
}

# Sin sesión la API esconde los precios (unitPrice=None): iniciar sesión es
# obligatorio, y si falla se aborta en vez de bajar un catálogo sin precios.
# El cron hereda el .env por Django; a mano se carga aquí.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / '.env')
except ImportError:
    pass
if not _args.list:
    try:
        HEADERS['X-Access-Token'] = modaverse_login(
            httpx, API_BASE,
            os.environ.get('MODAVERSE_USER'), os.environ.get('MODAVERSE_PASSWORD'),
        )
        print("Sesión de Modaverse iniciada: el scrape trae precios.", flush=True)
    except (ModaverseLoginError, httpx.HTTPError, ValueError) as e:
        print(f"ERROR: {e}", flush=True)
        sys.exit(1)

results = {
    "source":    "modaverse.vip",
    "currency":  "MXN",
    "categories": [],
    "products":  [],
    "debug":     [],
}


def log(msg):
    try:
        print(f"[scraper] {msg}", flush=True)
    except Exception:
        pass
    results["debug"].append(str(msg))


# ─── PASO 1: Árbol de categorías ──────────────────────────────────────────────
categories_raw = []

if _HAS_SCRAPLING:
    log("Fetching category tree from DynamicFetcher XHR...")
    page = DynamicFetcher.fetch(
        INDEX_URL,
        network_idle=True,
        wait=6000,
        timeout=90000,
        capture_xhr=r".*getAllCategoryList.*",
        headless=True,
    )
    log(f"Status={page.status}, XHR captured={len(page.captured_xhr)}")

    for xhr in page.captured_xhr:
        url  = getattr(xhr, 'url', '') or ''
        body = getattr(xhr, 'body', b'') or b''
        if 'getAllCategoryList' not in url or not body:
            continue
        try:
            data = json.loads(body.decode('utf-8'))
            categories_raw = data.get('data', [])
            log(f"  Categorías cargadas via XHR: {len(categories_raw)}")
        except Exception as e:
            log(f"  Error parseando XHR: {e}")
else:
    log("scrapling no disponible — usando GET directo para árbol de categorías...")

if not categories_raw:
    log("  GET directo a getAllCategoryList...")
    try:
        r = httpx.get(f"{API_BASE}/category/getAllCategoryList", headers=HEADERS, timeout=30)
        categories_raw = r.json().get('data', [])
        log(f"  {len(categories_raw)} categorías obtenidas")
    except Exception as e:
        log(f"  Error: {e}")


# ─── PASO 2: Parsear árbol ────────────────────────────────────────────────────
# El proveedor a veces mete el precio de referencia dentro del nombre traducido
# de la categoría/subcategoría (ej. "réplica top 380MXN"). El precio real de
# Ryal lo define Category.profit_margin en Django, nunca debe venir del nombre.
_PRICE_IN_NAME = re.compile(r'\s*\$?\s*\d+(?:\.\d+)?\s*(?:MXN|mxn|pesos?)\.?\s*$', re.IGNORECASE)


def _clean_category_name(name):
    if not name:
        return name
    return _PRICE_IN_NAME.sub('', name).strip()


def _nombre_es(nodo):
    # Desde 2026-12-01 algunas llegan con foreignLanguageName nulo: se traducen
    # con lo conocido en vez de dejar el chino (ver catalog.modaverse).
    return _clean_category_name(
        nombre_categoria(nodo.get('foreignLanguageName'), nodo.get('categoryName')) or '')


arbol_vivo = []
for cat in categories_raw:
    arbol_vivo.append({
        'id':            cat.get('categoryId', ''),
        'name_zh':       cat.get('categoryName', ''),
        'name_es':       _nombre_es(cat),
        'subcategories': [
            {'id': sub.get('categoryId', ''), 'name_zh': sub.get('categoryName', ''),
             'name_es': _nombre_es(sub)}
            for sub in (cat.get('categoryList') or [])
        ],
    })

# Subcategorías que el proveedor sacó del menú pero su API sigue sirviendo: se
# recuerdan desde el JSON anterior para que entren al filtro y a la Fase 2.
_arbol_previo = None
if Path(OUTPUT_PATH).exists():
    try:
        with open(OUTPUT_PATH, encoding='utf-8') as _f:
            _arbol_previo = json.load(_f).get('categories')
    except Exception as _e:
        log(f"⚠ No se pudo leer el árbol previo: {_e}")
results['categories'] = fusionar_arbol(arbol_vivo, _arbol_previo)

cat_id_to_name   = {}
cat_id_to_parent = {}
for cat in results['categories']:
    cat_id_to_name[cat['id']] = cat['name_es']
    for sub in cat['subcategories']:
        cat_id_to_name[sub['id']]   = sub['name_es']
        cat_id_to_parent[sub['id']] = cat['id']

_ocultas = sum(1 for c in results['categories'] for s in c['subcategories'] if s.get('oculta'))
log(f"Total categorías mapeadas: {len(cat_id_to_name)} ({_ocultas} subcategorías ocultas recordadas)")

# ─── --list: mostrar árbol y salir ────────────────────────────────────────────
if _args.list:
    print("\nCategorías disponibles en modaverse.vip:")
    for c in results['categories']:
        nsubs = len(c['subcategories'])
        print(f"  {c['name_es']}  ({nsubs} subcategorías)")
        for sub in c['subcategories']:
            print(f"      - {sub['name_es']}" + ("  (oculta en el menú)" if sub.get('oculta') else ""))
    print(f"\nTotal: {len(results['categories'])} categorías padre, "
          f"{sum(len(c['subcategories']) for c in results['categories'])} subcategorías")
    print("\nEjemplo de uso:")
    print("  python scrape_modaverse_final.py --category gorras")
    sys.exit(0)

# ─── Filtro --category ────────────────────────────────────────────────────────
filter_ids = None
if _args.category:
    keywords = [k.lower() for k in _args.category]
    filter_ids = set()
    for cat in results['categories']:
        parent_matches = any(kw in cat['name_es'].lower() for kw in keywords)
        if parent_matches:
            filter_ids.add(cat['id'])
            for sub in cat['subcategories']:
                filter_ids.add(sub['id'])
        else:
            for sub in cat['subcategories']:
                if any(kw in sub['name_es'].lower() for kw in keywords):
                    filter_ids.add(sub['id'])
                    filter_ids.add(cat['id'])

    if not filter_ids:
        log(f"⚠ Ninguna categoría coincide con: {_args.category}")
        log("  Usa --list para ver los nombres disponibles.")
        sys.exit(1)

    matched = [cat_id_to_name[cid] for cid in filter_ids if cid in cat_id_to_name]
    log(f"Filtrando {len(filter_ids)} IDs de categoría: {', '.join(matched[:8])}"
        + ("…" if len(matched) > 8 else ""))


# ─── PASO 3: Scraping de productos ───────────────────────────────────────────

def _fetch_page_range(client, extra_payload=None, label="global", verbose=True):
    """
    Pagina el endpoint getUserPage. Acepta payload extra (e.g. {"categoryId": cid}).
    Reintentos con backoff exponencial. Retorna lista de records.
    """
    out = []
    pn  = 1
    while True:
        payload = {"page": pn, "size": PAGE_SIZE}
        if extra_payload:
            payload.update(extra_payload)

        data = None
        for attempt in range(MAX_RETRIES):
            try:
                r    = client.post(f"{API_BASE}/product/getUserPage", json=payload, timeout=30)
                data = r.json()
                break
            except Exception as e:
                wait = 2 ** attempt
                if attempt < MAX_RETRIES - 1:
                    log(f"  [{label}] p{pn} intento {attempt+1} falló ({e}) — reintentando en {wait}s")
                    time.sleep(wait)
                else:
                    log(f"  [{label}] p{pn}: error permanente — {e}")
                    return out

        if data is None or not data.get('success'):
            msg = data.get('message', '') if data else 'sin respuesta'
            log(f"  [{label}] p{pn}: API error — {msg}")
            break

        records     = data.get('data', {}).get('records', []) or []
        total_pages = data.get('data', {}).get('pages', 1)
        out.extend(records)

        if verbose:
            log(f"  [{label}] p{pn}/{total_pages}: {len(records)} prods")

        if pn >= total_pages or not records:
            break
        pn += 1
        time.sleep(0.3)

    return out


all_products_raw = []
seen_ids         = set()

# ── Pre-cargar JSON existente para fusionar ───────────────────────────────────
existing_products = []
if filter_ids and not _args.no_merge and Path(OUTPUT_PATH).exists():
    try:
        with open(OUTPUT_PATH, encoding='utf-8') as _f:
            _existing = json.load(_f)
        existing_products = _existing.get('products', [])
        # Nada del JSON previo entra a seen_ids: lo que la Fase 2 devuelva para una
        # categoría del filtro es la versión buena y debe reemplazar a la guardada.
        # Sembrar seen_ids con los skus de afuera del filtro hacía que un producto
        # con category_id nulo (archivado en 'General') se descartara por duplicado
        # en cada corrida, quedando inmune a su propia reparación. La fusión final
        # (merge_scraped_products) es la que evita duplicar.
        _in_filter = sum(1 for _p in existing_products
                         if _p.get('category_id') in filter_ids)
        log(f"JSON existente cargado: {len(existing_products)} productos previos "
            f"({_in_filter} en categoría filtrada) — la Fase 2 los re-scrapea con specs")
    except Exception as _e:
        log(f"⚠ No se pudo cargar JSON existente: {_e} — se creará uno nuevo")

log("\n── Fase 1: Scrape plano (sin filtro de categoría) ──")
if filter_ids:
    log("  Omitida — usando --category (la Fase 2 cubre las categorías seleccionadas)")
    flat = []
else:
    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        flat = _fetch_page_range(client, label="global")
        for p in flat:
            pid = p.get('productId')
            if pid and pid not in seen_ids:
                seen_ids.add(pid)
                all_products_raw.append(p)
    log(f"Fase 1 completa: {len(all_products_raw)} productos únicos")

# ── Fase 2: Scrape por categoría ──────────────────────────────────────────────
all_cat_ids = list(filter_ids) if filter_ids else list(cat_id_to_name.keys())
log(f"\n── Fase 2: Scrape por {len(all_cat_ids)} categorías/subcategorías ──")

new_from_cat = 0

with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
    for i, cid in enumerate(all_cat_ids, 1):
        cname    = cat_id_to_name.get(cid, cid)
        cat_prods = _fetch_page_range(
            client,
            extra_payload={"categoryId": cid},
            label=f"{i}/{len(all_cat_ids)} {cname[:18]}",
            verbose=False,
        )

        added = 0
        for p in cat_prods:
            pid = p.get('productId')
            if pid and pid not in seen_ids:
                seen_ids.add(pid)
                all_products_raw.append(p)
                added += 1

        if cat_prods or added:
            log(f"  [{i}/{len(all_cat_ids)}] {cname}: {len(cat_prods)} prods, {added} nuevos")
        new_from_cat += added

log(f"\nFase 2 completa: {new_from_cat} productos nuevos encontrados por categoría")
log(f"Total después de ambas fases: {len(all_products_raw)}")


# ─── PASO 4: Fallback XHR si ambas fases devuelven 0 ─────────────────────────
if not all_products_raw and _HAS_SCRAPLING:
    log("\nAmbas fases vacías — fallback DynamicFetcher XHR...")
    prod_page = DynamicFetcher.fetch(
        "https://www.modaverse.vip/#/product/CA20260107160742000002",
        network_idle=True, wait=6000, timeout=90000,
        capture_xhr=r".*getUserPage.*", headless=True,
    )
    for xhr in prod_page.captured_xhr:
        url  = getattr(xhr, 'url', '') or ''
        body = getattr(xhr, 'body', b'') or b''
        if 'getUserPage' not in url or not body:
            continue
        try:
            d    = json.loads(body.decode('utf-8'))
            recs = d.get('data', {}).get('records', []) if d.get('data') else []
            for p in recs:
                pid = p.get('productId')
                if pid and pid not in seen_ids:
                    seen_ids.add(pid)
                    all_products_raw.append(p)
            log(f"  XHR fallback: {len(recs)} prods")
        except Exception as e:
            log(f"  XHR parse error: {e}")
elif not all_products_raw:
    log("\n⚠ Ambas fases vacías. Instala scrapling para habilitar el fallback XHR.")


# ─── PASO 5: Mapear al esquema de salida ─────────────────────────────────────
log(f"\nMapeando {len(all_products_raw)} productos...")

all_mapped = []
for item in all_products_raw:
    pid      = item.get('productId', '')
    cat_id   = item.get('categoryId', '')
    cat_name = cat_id_to_name.get(cat_id, 'General')

    # Imágenes
    img_raw = item.get('imageList', '') or ''
    if isinstance(img_raw, list):
        images = [_normalize_image_url(u.strip()) for u in img_raw if u and u.strip()]
    elif isinstance(img_raw, str) and img_raw:
        images = [_normalize_image_url(u.strip()) for u in re.split(r'[,\r\n]+', img_raw) if u.strip()]
    else:
        images = []
    images = [u for u in images if u and u.startswith('http')]

    price_mxn = parse_float(item.get('unitPrice'))
    stock_num = item.get('stockNum', 0)
    yn_launch = '1' if item.get('ynLaunch') == '1' else '0'
    yn_stock_for_zero = '1' if str(item.get('ynStockForZero') or '') == '1' else '0'
    status = status_proveedor(yn_launch, stock_num, yn_stock_for_zero)

    specs = parse_specifications(item.get('productSpecificationsList'))
    all_mapped.append({
        "name":         item.get('productName', ''),
        "sku":          pid,
        "product_code": item.get('productCode', ''),
        "price_mxn":    price_mxn,
        "price_usd":    parse_float(item.get('dollarUnitPrice')),
        "currency":     "MXN",
        "images":       images,
        "variants":     {},
        "sizes":        specs['sizes'],
        "colors":       specs['colors'],
        "description":  "",
        "status":       status,
        "yn_launch":    yn_launch,
        "yn_stock_for_zero": yn_stock_for_zero,
        "stock":        stock_num,
        "tags":         [],
        "category_id":  cat_id,
        "category":     cat_name,
        "url":          (
            f"https://www.modaverse.vip/#/product/{cat_id}?pid={pid}"
            if cat_id else
            f"https://www.modaverse.vip/#/product/{pid}"
        ),
    })

log(f"Productos mapeados: {len(all_mapped)}")

unknown_cat_ids = set(
    p['category_id'] for p in all_mapped
    if p['category_id'] and p['category_id'] not in cat_id_to_name
)
if unknown_cat_ids:
    log(f"Categorías no encontradas en árbol: {len(unknown_cat_ids)} IDs")
    results['unknown_category_ids'] = list(unknown_cat_ids)


# ─── PASO 6: Guardar JSON ─────────────────────────────────────────────────────
if filter_ids and not _args.no_merge:
    # Preservar productos fuera del filtro; los de la categoría filtrada vienen
    # recién scrapeados en all_mapped (con sizes/colors de parse_specifications)
    final_products = merge_scraped_products(existing_products, all_mapped, filter_ids)
    _preservados = len(final_products) - len(all_mapped)
    log(f"\nFusión: {_preservados} preservados + {len(all_mapped)} re-scrapeados = {len(final_products)} total")
else:
    final_products = all_mapped

results["products"]       = final_products
results["total_products"] = len(final_products)

# ── Qué cambia respecto al JSON en disco ──────────────────────────────────────
_prev_by_sku = {p.get('sku'): p for p in existing_products if p.get('sku')}
_altas       = [p for p in all_mapped if p.get('sku') not in _prev_by_sku]
_reparados   = [p for p in all_mapped
                if p.get('sku') in _prev_by_sku
                and _prev_by_sku[p['sku']].get('category_id') != p.get('category_id')]
log(f"Cambios: {len(_altas)} altas, {len(_reparados)} con la categoría corregida")
if _reparados:
    for _p in _reparados[:10]:
        _antes = _prev_by_sku[_p['sku']]
        log(f"  {_p['sku']}: {_antes.get('category')!r} → {_p.get('category')!r}")
    if len(_reparados) > 10:
        log(f"  … y {len(_reparados) - 10} más")

_con_precio, _bajados = cobertura_precios(all_mapped)
log(f"\nPrecios: {_con_precio}/{_bajados} productos bajados en esta corrida traen precio")
if not precios_suficientes(all_mapped):
    log("ERROR: menos de la mitad trae precio (¿la sesión de Modaverse no sirvió?). "
        "NO se escribe el JSON para no perder precios.")
    sys.exit(1)

if _args.dry_run:
    log(f"\n--dry-run: NO se escribió {OUTPUT_PATH} (quedaría en {len(final_products)} productos)")
else:
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    log(f"\nJSON escrito: {OUTPUT_PATH}")


# ─── RESUMEN ──────────────────────────────────────────────────────────────────
print("\n" + "=" * 65)
print("RESULTADO FINAL — modaverse.vip")
print("=" * 65)
print(f"  Categorías padre: {len(results['categories'])}")
for c in results['categories']:
    nsubs = len(c['subcategories'])
    print(f"    - {c['name_es']} ({nsubs} subcats)")

print(f"\n  Fase 1 (plano): {len(flat)} productos")
print(f"  Fase 2 (por cat): {new_from_cat} productos nuevos")
print(f"  Nuevos en esta ejecución: {len(all_mapped)}")
if filter_ids and not _args.no_merge:
    print(f"  Fusionados con existentes: {len(existing_products)}")
print(f"  Total en JSON:  {len(final_products)}")

dist = Counter()
for p in all_mapped:
    cid        = p['category_id']
    parent_id  = cat_id_to_parent.get(cid, cid)
    parent_name = cat_id_to_name.get(parent_id, cat_id_to_name.get(cid, '?'))
    dist[parent_name] += 1

print("\n  Distribución por categoría padre:")
for name, count in dist.most_common():
    print(f"    {name}: {count}")

bad = sum(1 for p in all_mapped for img in p['images'] if not img.startswith('http'))
print(f"\n  URLs de imagen inválidas restantes: {bad}")
if unknown_cat_ids:
    print(f"  Categorías sin mapear: {len(unknown_cat_ids)}")
print(f"\n  JSON: {OUTPUT_PATH}")
print("=" * 65)
