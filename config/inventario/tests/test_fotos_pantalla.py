from decimal import Decimal

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from catalog.models import TipoArticulo
from inventario.models import FotoColor
from inventario.tests.test_venta_bot import VentaBotBase


class PantallaFotosTests(VentaBotBase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user('st', password='x', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('inventario:fotos')

    def _con_foto(self, tipo):
        tipo.foto.name = 'inventario/fotos/x.jpg'
        tipo.save(update_fields=['foto'])

    def _nuevo(self, nombre, **kw):
        return TipoArticulo.objects.create(
            nombre=nombre, keywords=nombre.lower(), costo=Decimal('1'), **kw)

    def test_solo_staff(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_lista_modelos_inventario(self):
        self._nuevo('Sudadera G5')
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'data-nombre="Jordan 4"')
        self.assertNotContains(r, 'data-nombre="Jordan 4 A"')
        self.assertNotContains(r, 'Sudadera G5')

    def test_atributos_de_fila(self):
        self._con_foto(self.base)
        FotoColor.objects.create(tipo=self.base, color=self.negro,
                                 imagen='inventario/fotos/n.jpg')
        r = self.client.get(self.url)
        self.assertContains(r, 'data-tiene-foto="1"')
        self.assertContains(r, 'data-faltan="1"')
        self.assertContains(r, 'data-clase="tenis"')
        self.assertContains(r, '1/2 colores')
        self.assertContains(r, 'data-subir="%s"' % reverse('inventario:foto_subir', args=[self.base.pk]))
        self.assertContains(r, 'data-quitar="%s"' % reverse('inventario:foto_quitar', args=[self.base.pk]))
        self.assertContains(r, 'data-color="%s"' % self.negro.pk)

    def test_gorra_es_clase_gorras(self):
        self._nuevo('Gorra NY', stock_por_cantidad=True)
        r = self.client.get(self.url)
        self.assertContains(r, 'data-clase="gorras"')

    def test_modelo_sin_colores_enlaza_catalogos(self):
        nuevo = self._nuevo('Dunk Low', usa_tallas=True)
        r = self.client.get(self.url)
        self.assertContains(r, 'Sin colores')
        href = '%s?tab=colores&amp;modelo=%s#colores-modelo' % (
            reverse('inventario:catalogos'), nuevo.pk)
        self.assertContains(r, 'href="%s"' % href)

    def test_contador(self):
        self._con_foto(self.base)
        self._nuevo('Dunk Low', usa_tallas=True)
        r = self.client.get(self.url)
        self.assertContains(r, '1 de 2 modelos con foto')

    def test_menu_tiene_fotos(self):
        r = self.client.get(reverse('inventario:stock'))
        self.assertContains(r, 'href="%s"' % self.url)

    def test_script_con_version(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'js/inventario_fotos.js?v=20261203')

    def _consultas(self):
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(self.url).status_code, 200)
        return len(ctx.captured_queries)

    def test_consultas_acotadas(self):
        self._consultas()  # la primera petición crea SiteConfig: no cuenta
        for i in range(5):
            t = self._nuevo(f'Modelo {i}', usa_tallas=True)
            t.colores.add(self.negro)
        n5 = self._consultas()
        for i in range(5, 10):
            t = self._nuevo(f'Modelo {i}', usa_tallas=True)
            t.colores.add(self.negro, self.marino)
            FotoColor.objects.create(tipo=t, color=self.negro, imagen='inventario/fotos/n.jpg')
        self.assertEqual(self._consultas(), n5)

    def test_modelo_con_solo_foto_de_color(self):
        FotoColor.objects.create(tipo=self.base, color=self.negro, imagen='inventario/fotos/n.jpg')
        r = self.client.get(self.url)
        self.assertContains(r, 'data-tiene-foto="1"')
        self.assertContains(r, 'Usa la foto de negro')
        self.assertContains(r, 'src="/media/inventario/fotos/n.jpg"')
        self.assertContains(r, '1 de 1 modelos con foto')
        self.assertContains(r, 'Subir foto del modelo')

    def test_leyenda_explica_que_foto_se_muestra(self):
        r = self.client.get(self.url)
        self.assertContains(r, '¿Qué foto se muestra y por qué?')
        self.assertContains(r, 'primer color con foto')
        self.assertContains(r, 'nunca toma la de otro color')
