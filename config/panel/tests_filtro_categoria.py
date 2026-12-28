"""El filtro de categoría de Productos, Pendientes y Etiquetas."""
import shutil
import subprocess
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase

from catalog.models import Category

PANTALLAS = ('/panel/productos/', '/panel/pendientes/', '/panel/negocio/etiquetas/')


class FiltroCategoriaTests(TestCase):
    def setUp(self):
        User.objects.create_user(username='staff_cat', password='pass', is_staff=True)
        self.client.login(username='staff_cat', password='pass')
        self.gorra = Category.objects.create(name='Gorra', slug='gorra')
        Category.objects.create(name='New Era', slug='new-era', parent=self.gorra)
        Category.objects.create(name='Temática', slug='tematica', parent=self.gorra, is_active=False)
        Category.objects.create(name='Bolsos', slug='bolsos')

    def test_las_tres_pantallas_agrupan_y_cargan_el_buscador(self):
        for url in PANTALLAS:
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertEqual(res.status_code, 200)
                self.assertContains(res, '<details class="catf-grupo" data-nombre="Gorra">')
                self.assertContains(res, 'data-slug="new-era"')
                self.assertContains(res, 'js/panel_filtro_categoria')
                self.assertContains(res, 'js/ryal_texto')
                self.assertNotContains(res, '<select name="cat"')

    def test_marca_la_categoria_elegida_y_la_conserva_en_el_formulario(self):
        for url in PANTALLAS:
            with self.subTest(url=url):
                res = self.client.get(url, {'cat': 'new-era'})
                self.assertContains(res, '<input type="hidden" name="cat" value="new-era">', html=True)
                self.assertContains(res, 'class="catf-op on" data-slug="new-era"')

    def test_avisa_cuales_estan_ocultas_en_la_tienda(self):
        self.assertContains(self.client.get('/panel/productos/'), '<span class="catf-n">oculta</span>', count=1)

    def test_la_logica_en_node(self):
        node = shutil.which('node')
        if node is None:
            self.skipTest('node no está instalado')
        archivo = Path(__file__).resolve().parent / 'tests_js' / 'filtro_categoria.test.js'
        r = subprocess.run([node, '--test', str(archivo)], capture_output=True, text=True,
                           encoding='utf-8', timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
