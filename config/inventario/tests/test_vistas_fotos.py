"""Catálogos → Colores ya no sube fotos: enlaza a la sección Fotos.

La subida y el borrado se prueban en test_fotos_servicio y test_fotos_endpoints.
"""
from django.contrib.auth.models import User
from django.urls import reverse

from inventario.tests.test_venta_bot import VentaBotBase


class CatalogosEnlazaFotosTests(VentaBotBase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user('st', password='x', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('inventario:catalogos') + '?tab=colores'

    def test_catalogos_enlaza_a_fotos_del_modelo(self):
        r = self.client.get(self.url + f'&modelo={self.base.pk}')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'name="accion" value="fotos_modelo"')
        self.assertNotContains(r, 'multipart/form-data')
        self.assertContains(r, 'href="%s?q=Jordan%%204"' % reverse('inventario:fotos'))
        self.assertContains(r, 'Fotos de este modelo')

    def test_sin_modelo_no_hay_enlace(self):
        r = self.client.get(self.url)
        self.assertNotContains(r, 'Fotos de este modelo')

    def test_post_fotos_modelo_ya_no_existe(self):
        r = self.client.post(self.url, {'accion': 'fotos_modelo', 'tipo': self.base.pk},
                             follow=True)
        self.assertContains(r, 'Acción desconocida.')
        self.base.refresh_from_db()
        self.assertFalse(self.base.foto)
