"""Graba el corto de la ventana «Cómo comprar» con la tienda real.

    venv/Scripts/python.exe herramientas/grabar_como_comprar.py --producto 28976

Corre solo en local, sobre una COPIA temporal de db.sqlite3: el pedido de
demostración no queda en ninguna base real, no sale ningún WhatsApp (el puerto
del bot apunta a la nada) y el pixel de Meta va apagado. Las fotos que no estén
en disco se leen de la tienda pública (solo GET).

Genera static/video/como-comprar.mp4 y static/img/como-comprar.jpg, e imprime el
segundo en que empieza cada paso: van en los `data-inicio` de
templates/catalog/_como_comprar.html, donde también hay que subir el `?v=`.

Necesita ffmpeg en el PATH y un producto con tallas, disponible y con foto.
"""
import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = RAIZ / 'config'
BD_REAL = CONFIG / 'db.sqlite3'
VIDEO = CONFIG / 'static' / 'video' / 'como-comprar.mp4'
PORTADA = CONFIG / 'static' / 'img' / 'como-comprar.jpg'

TIENDA = 'https://ryalsneackers.com'
CDN = {'cdn.jsdelivr.net', 'fonts.googleapis.com', 'fonts.gstatic.com'}
ANCHO, ALTO = 390, 700
MIN_SEG, MAX_SEG, MAX_BYTES = 20, 25, 2 * 1024 * 1024
FOTOS_EN_LISTA = 8


def contar_pedidos(bd):
    con = sqlite3.connect(f'file:{bd.as_posix()}?mode=ro', uri=True)
    try:
        return con.execute('SELECT COUNT(*) FROM orders_order').fetchone()[0]
    finally:
        con.close()


def preparar_copia(copia, producto_pk):
    """Migra la copia y deja en la subcategoría solo productos cuya foto carga."""
    import django
    import httpx
    sys.path.insert(0, str(CONFIG))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    django.setup()
    from django.core.management import call_command
    from django.db import connections, connection

    if Path(connection.settings_dict['NAME']).resolve() != copia.resolve():
        sys.exit('ABORTADO: la base activa no es la copia temporal.')
    call_command('migrate', verbosity=0)

    from catalog.models import Product
    producto = Product.objects.select_related('category__parent').get(pk=producto_pk)
    raiz = producto.category.parent or producto.category
    if raiz == producto.category:
        sys.exit('El producto debe estar en una subcategoría.')

    vecinos = [producto] + list(
        Product.objects.filter(category=producto.category, is_active=True, status='available')
        .exclude(pk=producto.pk).order_by('-pk')[:12])
    fotos = {}      # ruta /media/… → bytes, para servirlas desde memoria al grabar
    with httpx.Client(timeout=40) as cliente:
        def carga(p):
            foto = p.images.first()
            if not foto:
                return False
            if foto.image.storage.exists(foto.image.name):
                return True
            try:
                res = cliente.get(TIENDA + foto.image.url)
            except httpx.HTTPError:
                return False
            if res.status_code != 200:
                return False
            fotos[urlparse(foto.image.url).path] = (res.content, res.headers['content-type'])
            return True
        with ThreadPoolExecutor(6) as hilos:
            sirven = [p.pk for p, ok in zip(vecinos, hilos.map(carga, vecinos)) if ok]
    if producto.pk not in sirven:
        sys.exit('La foto del producto no carga: elige otro.')
    (Product.objects.filter(category=producto.category)
     .exclude(pk__in=sirven[:FOTOS_EN_LISTA]).update(is_active=False))

    datos = {
        'lista': f'/catalogo/{raiz.slug}/{producto.category.slug}/',
        'fotos': fotos,
        'piezas': max(2, raiz.min_order_qty or 0, producto.effective_min_qty or 0),
    }
    connections.close_all()
    return datos


class Rodaje:
    """Junta cuadros con su duración: el video no depende de qué tan rápido sea el equipo."""

    def __init__(self, page, carpeta):
        self.page, self.carpeta = page, carpeta
        self.cuadros, self.inicios, self.t = [], [], 0.0

    def cuadro(self, segundos):
        ruta = self.carpeta / f'{len(self.cuadros):04d}.jpg'
        self.page.screenshot(path=str(ruta), type='jpeg', quality=95)
        self.cuadros.append((ruta, segundos))
        self.t += segundos

    def paso(self):
        self.inicios.append(round(self.t, 1))

    def centrar(self, loc):
        """Desplaza con suavidad hasta dejar el elemento a media pantalla."""
        loc.wait_for(state='visible', timeout=20000)
        caja = loc.bounding_box()
        origen = self.page.evaluate('scrollY')
        tope = self.page.evaluate('document.documentElement.scrollHeight - innerHeight')
        destino = max(0, min(tope, origen + caja['y'] + caja['height'] / 2 - ALTO / 2))
        if abs(destino - origen) < 40:
            return
        n = 10
        for i in range(1, n + 1):
            avance = 1 - (1 - i / n) ** 3
            self.page.evaluate(
                'y => window.scrollTo({top: y, behavior: "instant"})',
                origen + (destino - origen) * avance)
            self.cuadro(0.05)

    def tocar(self, loc, antes=0.5, clic=True):
        """Marca el toque con un círculo dorado y hace clic."""
        loc.wait_for(state='visible', timeout=20000)
        caja = loc.bounding_box()
        y = caja['y'] + caja['height'] / 2
        # Si algo tapa el centro (el flotante de WhatsApp), se toca más a la izquierda y se avisa.
        for fraccion in (0.5, 0.25, 0.1):
            x = caja['x'] + caja['width'] * fraccion
            if loc.evaluate('''(el, [x, y]) => {
                const t = document.elementFromPoint(x, y);
                return !!t && (el.contains(t) || t.contains(el) && t.closest('a,button') === el);
            }''', [x, y]):
                break
            print(f'AVISO: algo tapa {loc} al {fraccion:.0%} de su ancho', flush=True)
        else:
            sys.exit(f'No hay dónde tocar {loc}.')
        self.cuadro(antes)
        for escala in (1.5, 1.15, 0.85):
            self.page.evaluate('''([x, y, s]) => {
                let d = document.getElementById('demoToque');
                if (!d) {
                    d = document.createElement('div');
                    d.id = 'demoToque';
                    d.style.cssText = 'position:fixed;width:48px;height:48px;margin:-24px 0 0 -24px;' +
                        'border-radius:50%;background:rgba(232,200,106,.45);border:3px solid #E8C86A;' +
                        'z-index:2147483647;pointer-events:none';
                    document.documentElement.appendChild(d);
                }
                d.style.left = x + 'px'; d.style.top = y + 'px';
                d.style.transform = `scale(${s})`;
            }''', [x, y, escala])
            self.cuadro(0.1)
        self.page.evaluate("document.getElementById('demoToque').remove()")
        if clic:
            self.page.mouse.click(x, y)


def lista(page):
    """Espera letras y fotos visibles; `networkidle` costaba medio segundo extra por pantalla."""
    page.wait_for_load_state('load')
    page.evaluate('() => document.fonts.ready.then(() => true)')
    page.wait_for_function('''() => [...document.images].every(i => {
        const c = i.getBoundingClientRect();
        return i.complete || !c.width || c.top > innerHeight * 2 || c.bottom < 0;
    })''', timeout=60000)
    page.wait_for_timeout(350)


def rodar(page, base, datos, producto_pk, r):
    page.goto(base + datos['lista'])
    lista(page)

    # 1. Elegir producto
    r.paso()
    r.cuadro(1.0)
    tarjeta = page.locator(f'a.card-media[href="/catalogo/{producto_pk}/"]').first
    r.centrar(tarjeta)
    r.tocar(tarjeta, antes=0.9)
    page.wait_for_url(f'**/catalogo/{producto_pk}/')
    lista(page)

    # 2. Talla y cantidad
    r.paso()
    r.cuadro(1.1)
    tarjetas = page.locator('#sizeRows .size-card')
    if tarjetas.count() < 2:
        sys.exit('El producto necesita al menos dos tallas.')
    r.centrar(tarjetas.nth(1))
    primera = datos['piezas'] // 2
    for indice, piezas in ((1, primera), (2 if tarjetas.count() > 2 else 0, datos['piezas'] - primera)):
        mas = tarjetas.nth(indice).get_by_role('button', name='Aumentar')
        r.tocar(mas, antes=0.25)
        for _ in range(piezas - 1):
            mas.click()
            r.cuadro(0.06)
    agregar = page.locator('#addSizesBtn')
    r.centrar(agregar)
    r.tocar(agregar, antes=0.8)

    # 3. Carrito
    # La tienda abre el carrito sola al agregar. En celular su botón va dentro del menú ☰.
    r.paso()
    page.locator('#cartOffcanvas.show:not(.showing)').wait_for(timeout=20000)
    page.locator('#cartItems li').first.wait_for(timeout=20000)
    page.locator('#toast:not(.show)').wait_for(state='attached', timeout=20000)   # tapa el producto
    lista(page)
    r.cuadro(1.9)
    r.tocar(page.locator('#ocCheckoutBtn'), antes=0.4)
    page.wait_for_url('**/checkout/')
    lista(page)

    # 4. Datos
    r.paso()
    r.cuadro(0.7)
    for campo, texto in (('nombre', 'Cliente Demo'), ('telefono', '4450000000')):
        entrada = page.locator(f'input[name="{campo}"]')
        r.centrar(entrada)
        entrada.focus()
        for i in range(2, len(texto) + 1, 2):
            entrada.fill(texto[:i])
            r.cuadro(0.1)
    confirmar = page.get_by_role('button', name='Confirmar pedido')
    r.centrar(confirmar)
    r.tocar(confirmar, antes=1.0)
    page.wait_for_url('**/pedido/**')
    lista(page)

    # 5. Mandar el código (WhatsApp no se abre)
    page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
    r.paso()
    r.cuadro(1.8)
    boton = page.locator('#waOrderBtn')
    r.centrar(boton)
    r.tocar(boton, antes=1.2, clic=False)
    r.cuadro(1.8)


def montar(r, carpeta):
    lista = carpeta / 'cuadros.txt'
    lineas = [f"file '{ruta.as_posix()}'\nduration {seg}" for ruta, seg in r.cuadros]
    lineas.append(f"file '{r.cuadros[-1][0].as_posix()}'")   # concat ignora la última duración
    lista.write_text('\n'.join(lineas), encoding='utf-8')
    for destino in (VIDEO, PORTADA):
        destino.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = ['ffmpeg', '-y', '-loglevel', 'error']
    subprocess.run(ffmpeg + [
        '-f', 'concat', '-safe', '0', '-i', str(lista), '-t', f'{r.t:.2f}',
        '-vf', 'fps=30,scale=540:-2:flags=lanczos', '-c:v', 'libx264', '-preset', 'slow',
        '-crf', '24', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', str(VIDEO)], check=True)
    subprocess.run(ffmpeg + [
        '-i', str(r.cuadros[0][0]), '-vf', 'scale=540:-2', '-q:v', '4', str(PORTADA)], check=True)


def verificar():
    info = json.loads(subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(VIDEO)],
        check=True, capture_output=True, text=True).stdout)
    seg, peso = float(info['format']['duration']), VIDEO.stat().st_size
    print(f'video: {seg:.1f} s, {peso / 1024:.0f} KB, '
          f'{info["streams"][0]["width"]}x{info["streams"][0]["height"]}')
    if any(s['codec_type'] == 'audio' for s in info['streams']):
        sys.exit('El video trae audio.')
    if not MIN_SEG <= seg <= MAX_SEG or peso >= MAX_BYTES:
        sys.exit(f'Fuera de meta: {MIN_SEG}-{MAX_SEG} s y menos de 2 MB.')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--producto', type=int, required=True)
    args = ap.parse_args()
    if not shutil.which('ffmpeg'):
        sys.exit('Falta ffmpeg en el PATH.')

    pedidos_antes = contar_pedidos(BD_REAL)
    carpeta = Path(tempfile.mkdtemp(prefix='como_comprar_'))
    servidor = None
    try:
        copia = carpeta / 'copia.sqlite3'
        shutil.copy2(BD_REAL, copia)
        os.environ.update({
            'DATABASE_URL': f'sqlite:///{copia.as_posix()}', 'BOT_NOTIFY_URL': 'http://127.0.0.1:9',
            'META_PIXEL_ID': '', 'DEBUG': 'True', 'PYTHONUTF8': '1',
        })
        inicio = time.monotonic()

        def aviso(texto):
            print(f'[{time.monotonic() - inicio:5.1f} s] {texto}', flush=True)

        datos = preparar_copia(copia, args.producto)
        aviso('copia lista')

        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            puerto = s.getsockname()[1]
        base = f'http://127.0.0.1:{puerto}'
        with open(carpeta / 'servidor.log', 'wb') as log:
            servidor = subprocess.Popen(
                [sys.executable, 'manage.py', 'runserver', '--noreload', f'127.0.0.1:{puerto}'],
                cwd=CONFIG, stdout=log, stderr=log)
        for _ in range(60):
            try:
                socket.create_connection(('127.0.0.1', puerto), 0.5).close()
                break
            except OSError:
                time.sleep(0.25)
        else:
            sys.exit('El servidor de grabación no arrancó.')

        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            navegador = p.chromium.launch()
            ctx = navegador.new_context(
                viewport={'width': ANCHO, 'height': ALTO}, device_scale_factor=2,
                is_mobile=True, has_touch=True, locale='es-MX')
            ctx.add_init_script("localStorage.setItem('ryal_como_comprar_oculto', '1')")

            def filtrar(route):
                url = urlparse(route.request.url)
                if url.netloc == f'127.0.0.1:{puerto}':
                    foto = datos['fotos'].get(url.path)
                    if foto:
                        return route.fulfill(body=foto[0], content_type=foto[1])
                    return route.continue_()
                return route.continue_() if url.netloc in CDN else route.abort()

            ctx.route('**/*', filtrar)
            page = ctx.new_page()
            page.set_default_timeout(60000)
            r = Rodaje(page, carpeta)
            rodar(page, base, datos, args.producto, r)
            navegador.close()
        aviso(f'grabado: {len(r.cuadros)} cuadros')
        montar(r, carpeta)
        aviso('montado')
    finally:
        if servidor:
            # El python del venv lanza un hijo: hay que cerrar el árbol completo.
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(servidor.pid)], capture_output=True)
            else:
                servidor.terminate()
            servidor.wait()
        shutil.rmtree(carpeta, ignore_errors=True)

    if contar_pedidos(BD_REAL) != pedidos_antes:
        sys.exit('ALERTA: cambió el número de pedidos en db.sqlite3.')
    verificar()
    print('data-inicio:', ' '.join(map(str, r.inicios)))


if __name__ == '__main__':
    main()
