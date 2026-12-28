"""La confirmación del pedido lleva un botón que manda el código por WhatsApp."""
import re
from html import unescape
from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from django.urls import reverse

from catalog.models import SiteConfig
from orders.models import Order


class ConfirmacionWhatsappTests(TestCase):
    def setUp(self):
        self.order = Order.objects.create(customer_name='Ana', customer_phone='5512345678')
        self.url = reverse('orders:confirmation', args=[self.order.tracking_token])

    def _numero(self, numero):
        config = SiteConfig.get()
        config.whatsapp = numero
        config.save()

    def test_boton_lleva_numero_y_codigo(self):
        self._numero('524451129186')
        html = self.client.get(self.url).content.decode()
        enlace = re.search(r'<a[^>]*id="waOrderBtn"[^>]*>', html).group(0)
        href = unescape(re.search(r'href="([^"]+)"', enlace).group(1))
        self.assertTrue(href.startswith('https://wa.me/524451129186?text='), href)
        self.assertEqual(
            parse_qs(urlparse(href).query)['text'],
            [f'Hola, acabo de hacer mi pedido en la página. Mi código es {self.order.order_code}'],
        )

    def test_sin_numero_valido_no_hay_boton(self):
        self._numero('521XXXXXXXXXX')
        res = self.client.get(self.url)
        self.assertNotContains(res, 'waOrderBtn')
        self.assertContains(res, self.order.order_code)

    def test_numero_escrito_con_formato_o_sin_lada(self):
        for escrito in ('+52 445 112 9186', '4451129186', '52-445-112-9186'):
            with self.subTest(escrito=escrito):
                self._numero(escrito)
                self.assertContains(self.client.get(self.url), 'https://wa.me/524451129186?text=')

    def test_numero_incompleto_no_hay_boton(self):
        for escrito in ('', '445112', '52445112918600'):
            with self.subTest(escrito=escrito):
                self._numero(escrito)
                self.assertNotContains(self.client.get(self.url), 'waOrderBtn')

    def test_pedido_ya_confirmado_no_pide_mandar_el_codigo(self):
        # El bot manda este mismo enlace al avisar «confirmado» o «en preparación».
        self._numero('524451129186')
        self.order.status = 'confirmed'
        self.order.save()
        res = self.client.get(self.url)
        self.assertNotContains(res, 'waOrderBtn')
        self.assertNotContains(res, 'La página no te cobró nada')
        self.assertContains(res, 'Comparte este código con tu asesor para dar seguimiento a tu pedido.')
