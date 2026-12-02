import io
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from inventario.models import Color, FotoColor
from inventario.tests.test_venta_bot import VentaBotBase


def _png():
    buf = io.BytesIO()
    Image.new('RGB', (1600, 1200), 'red').save(buf, 'PNG')
    return SimpleUploadedFile('f.png', buf.getvalue(), content_type='image/png')


class FotosEndpointsTests(VentaBotBase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cm = override_settings(MEDIA_ROOT=tmp)
        cm.enable()
        self.addCleanup(cm.disable)
        self.staff = User.objects.create_user('st', password='x', is_staff=True)
        self.client.force_login(self.staff)

    def subir(self, pk=None, **data):
        return self.client.post(
            reverse('inventario:foto_subir', args=[pk or self.base.pk]), data)

    def quitar(self, pk=None, **data):
        return self.client.post(
            reverse('inventario:foto_quitar', args=[pk or self.base.pk]), data)

    def test_subir_foto_modelo(self):
        r = self.subir(archivo=_png())
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertTrue(j['ok'])
        self.assertIs(j['tiene_foto'], True)
        self.assertTrue(j['url'].endswith('.jpg'))
        self.base.refresh_from_db()
        self.assertTrue(self.base.foto)

    def test_subir_foto_color_actualiza_conteo(self):
        j = self.subir(archivo=_png(), color=self.negro.pk).json()
        self.assertEqual(j['colores_con_foto'], 1)
        self.assertEqual(j['colores_total'], 2)
        self.assertIs(j['faltan_colores'], True)
        self.assertIs(j['tiene_foto'], True)  # la foto del color hace de portada
        self.assertIs(j['foto_propia'], False)
        self.assertTrue(FotoColor.objects.filter(tipo=self.base, color=self.negro).exists())

    def test_subir_no_imagen_400_y_no_guarda(self):
        r = self.subir(archivo=SimpleUploadedFile('x.png', b'no', content_type='image/png'))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {'ok': False, 'error': 'Sube una foto JPG, PNG o WEBP'})
        self.base.refresh_from_db()
        self.assertFalse(self.base.foto)
        self.assertFalse(FotoColor.objects.exists())

    def test_subir_sin_archivo_400(self):
        r = self.subir()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error'], 'Sube una foto JPG, PNG o WEBP')

    def test_variante_404(self):
        self.assertEqual(self.subir(pk=self.aereo.pk, archivo=_png()).status_code, 404)
        self.assertEqual(self.quitar(pk=self.aereo.pk).status_code, 404)

    def test_color_no_asignado_400(self):
        rojo = Color.objects.create(nombre='rojo')
        r = self.subir(archivo=_png(), color=rojo.pk)
        self.assertEqual(r.status_code, 400)
        self.assertIn('rojo', r.json()['error'])
        self.assertFalse(FotoColor.objects.exists())

    def test_color_basura_400(self):
        r = self.subir(archivo=_png(), color='abc')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error'], 'Color inválido')
        r = self.quitar(color='99999')
        self.assertEqual(r.status_code, 400)

    def test_quitar_foto_color(self):
        self.subir(archivo=_png(), color=self.negro.pk)
        r = self.quitar(color=self.negro.pk)
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertIsNone(j['url'])
        self.assertEqual(j['colores_con_foto'], 0)
        self.assertFalse(FotoColor.objects.exists())

    def test_quitar_foto_modelo(self):
        self.subir(archivo=_png())
        j = self.quitar().json()
        self.assertIs(j['tiene_foto'], False)
        self.base.refresh_from_db()
        self.assertFalse(self.base.foto)

    def test_get_405(self):
        for nombre in ('inventario:foto_subir', 'inventario:foto_quitar'):
            r = self.client.get(reverse(nombre, args=[self.base.pk]))
            self.assertEqual(r.status_code, 405)

    def test_no_staff_no_cambia(self):
        self.client.force_login(User.objects.create_user('cli', password='x'))
        r = self.subir(archivo=_png())
        self.assertEqual(r.status_code, 302)
        self.base.refresh_from_db()
        self.assertFalse(self.base.foto)

    def test_respuesta_trae_portada(self):
        j = self.subir(archivo=_png(), color=self.negro.pk).json()
        self.assertIs(j['tiene_foto'], True)
        self.assertIs(j['foto_propia'], False)
        self.assertEqual(j['portada_color'], 'negro')
        self.assertEqual(j['portada_url'], j['url'])
        j = self.quitar(color=self.negro.pk).json()
        self.assertEqual((j['tiene_foto'], j['portada_url'], j['portada_color']), (False, None, None))

    def test_stock_usa_foto_de_color_y_explica_por_que(self):
        self.par()
        self.subir(archivo=_png(), color=self.negro.pk)
        r = self.client.get(reverse('inventario:stock'))
        url = FotoColor.objects.get().imagen.url
        self.assertContains(r, 'src="%s"' % url)
        self.assertContains(r, 'title="Foto de negro: el modelo no tiene foto propia"')
