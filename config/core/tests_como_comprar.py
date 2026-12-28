"""Ventana «Cómo comprar»: dónde sale sola, enlaces, textos y carga diferida."""
import os
import re
from decimal import Decimal

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from catalog.models import Category, Product
from orders.models import Order


class ComoComprarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.raiz = Category.objects.create(name='Gorras', slug='gorras')
        cls.sub = Category.objects.create(name='Dandy', slug='dandy', parent=cls.raiz)
        cls.producto = Product.objects.create(
            sku='RYL-CAP-1', name='Gorra NY', category=cls.sub, base_price=Decimal('100'))
        cls.pedido = Order.objects.create(customer_name='Ana', customer_phone='5512345678')

    def _html(self, url):
        res = self.client.get(url, follow=True)
        self.assertEqual(res.status_code, 200, url)
        return res.content.decode()

    def test_sale_sola_en_tienda(self):
        for url in (
            reverse('catalog:home'), reverse('catalog:hub'), reverse('catalog:search'),
            reverse('catalog:category', args=['gorras']),
            reverse('catalog:product_list', args=['gorras', 'dandy']),
            reverse('catalog:detail', args=[self.producto.pk]),
        ):
            with self.subTest(url=url):
                self.assertIn('data-auto="1"', self._html(url))

    def test_no_sale_sola_fuera_de_la_tienda(self):
        for url in (
            reverse('catalog:nosotros'), reverse('catalog:terminos'),
            reverse('catalog:privacidad'), reverse('orders:checkout'),
            reverse('orders:confirmation', args=[self.pedido.tracking_token]),
            reverse('orders:order_track'), reverse('account_login'),
        ):
            with self.subTest(url=url):
                html = self._html(url)
                self.assertIn('data-auto="0"', html)
                self.assertNotIn('data-auto="1"', html)

    def test_enlace_en_menu_y_pie(self):
        res = self.client.get(reverse('catalog:hub'))
        self.assertContains(res, 'data-como-comprar', count=2)

    def test_boton_en_la_franja_de_dudas_de_la_portada(self):
        html = self._html(reverse('catalog:home'))
        franja = html[html.index('¿Tienes dudas? Escríbenos.'):]
        franja = franja[:franja.index('</section>')]
        self.assertRegex(franja, r'<button[^>]*data-como-comprar[^>]*>[^<]*<i[^>]*></i> Ver cómo comprar')
        self.assertIn('Abrir WhatsApp', franja)

    def test_textos(self):
        html = self._html(reverse('catalog:home'))
        for texto in (
            'Elige tu producto', 'Escoge color, talla y cantidad', 'Abre tu carrito',
            'Pon tu nombre y teléfono (sin cuenta)',
            'Manda tu código por WhatsApp y cierra el pago con tu asesor',
            'La página no te cobra nada', 'Algunas categorías piden un mínimo de piezas',
            'No mostrar otra vez',
        ):
            with self.subTest(texto=texto):
                self.assertIn(texto, html)
        self.assertEqual(len(re.findall(r'data-paso="\d" data-inicio="[\d.]+"', html)), 5)

    def test_video_no_se_descarga_al_cargar(self):
        html = self._html(reverse('catalog:home'))
        video = re.search(r'<video[^>]*id="comoComprarVideo"[^>]*>', html).group(0)
        self.assertIn('preload="none"', video)
        self.assertRegex(video, r'data-src="[^"]+\.mp4\?v=\d+"')
        self.assertNotRegex(video, r'\ssrc=')
        # La portada tampoco: el navegador baja `poster` aunque el video esté oculto.
        self.assertIn('data-poster=', video)
        self.assertNotRegex(video, r'\sposter=')

    def test_archivos_existen(self):
        video = finders.find('video/como-comprar.mp4')
        self.assertIsNotNone(video)
        self.assertLess(os.path.getsize(video), 2 * 1024 * 1024)
        self.assertIsNotNone(finders.find('img/como-comprar.jpg'))
