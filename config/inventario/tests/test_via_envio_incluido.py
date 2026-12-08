"""Productos con el envío incluido en el costo (gorras, Van Cleef…) no llevan vía:
el alta manual y el formulario de tipos lo avisan junto al campo Vía."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from negocio.forms import TipoArticuloForm

AVISO_ALTA = ('¿El costo ya incluye el envío? (gorras, Van Cleef…) No lleva vía: no lo '
              'captures aquí. Usa el tipo base con stock por cantidad, sin talla ni color.')
AYUDA_VIA = ('Solo para variantes de tenis: aéreo, marítimo o nacional. Si el costo ya '
             'incluye el envío (gorras, Van Cleef…), déjalo vacío y usa stock por cantidad.')


class AvisoEnvioIncluidoTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('adm', password='x')
        self.client.force_login(self.admin)

    def test_alta_manual_muestra_aviso_envio_incluido(self):
        r = self.client.get(reverse('inventario:alta_manual'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('id="f-via-ayuda"', html)
        inicio = html.index('id="f-via-ayuda"')
        self.assertIn(AVISO_ALTA, html[inicio:inicio + 600])

    def test_importar_muestra_aviso_envio_incluido(self):
        r = self.client.get(reverse('inventario:importar'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('id="f-via-ayuda"', html)
        inicio = html.index('id="f-via-ayuda"')
        self.assertIn(AVISO_ALTA, html[inicio:inicio + 600])

    def test_help_text_de_via_menciona_envio_incluido(self):
        self.assertEqual(TipoArticuloForm().fields['via'].help_text, AYUDA_VIA)

    def test_form_de_tipo_muestra_ayuda_de_via(self):
        r = self.client.get(reverse('negocio:tipo_create'))
        self.assertContains(r, 'déjalo vacío y usa stock por cantidad')
