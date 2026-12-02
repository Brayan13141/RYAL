import io
import shutil
import tempfile
from decimal import Decimal

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from catalog.models import TipoArticulo
from inventario.models import Color, FotoColor
from inventario.services.fotos import (
    modelos_inventario, poner_foto, quitar_foto, reducir_foto, resumen_fotos)
from inventario.tests.test_venta_bot import VentaBotBase


def _foto():
    buf = io.BytesIO()
    Image.new('RGB', (1200, 900), 'red').save(buf, 'PNG')
    return reducir_foto(SimpleUploadedFile('f.png', buf.getvalue(), content_type='image/png'))


class ServicioFotosTests(VentaBotBase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cm = override_settings(MEDIA_ROOT=tmp)
        cm.enable()
        self.addCleanup(cm.disable)

    def test_poner_foto_modelo(self):
        with self.captureOnCommitCallbacks(execute=True):
            campo = poner_foto(self.base, None, _foto())
        self.base.refresh_from_db()
        self.assertTrue(self.base.foto)
        self.assertEqual(campo.name, self.base.foto.name)
        self.assertTrue(default_storage.exists(self.base.foto.name))

    def test_poner_foto_color_y_reemplazo_borra_viejo(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
        viejo = FotoColor.objects.get().imagen.name
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
        self.assertEqual(FotoColor.objects.count(), 1)
        nuevo = FotoColor.objects.get().imagen.name
        self.assertNotEqual(nuevo, viejo)
        self.assertFalse(default_storage.exists(viejo))
        self.assertTrue(default_storage.exists(nuevo))

    def test_reemplazo_foto_modelo_borra_viejo(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, None, _foto())
        self.base.refresh_from_db()
        viejo = self.base.foto.name
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, None, _foto())
        self.base.refresh_from_db()
        self.assertNotEqual(self.base.foto.name, viejo)
        self.assertFalse(default_storage.exists(viejo))

    def test_quitar_foto_modelo_borra_archivo(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, None, _foto())
        self.base.refresh_from_db()
        nombre = self.base.foto.name
        with self.captureOnCommitCallbacks(execute=True):
            quitar_foto(self.base, None)
        self.base.refresh_from_db()
        self.assertFalse(self.base.foto)
        self.assertFalse(default_storage.exists(nombre))

    def test_quitar_foto_color_borra_fila_y_archivo(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
        nombre = FotoColor.objects.get().imagen.name
        with self.captureOnCommitCallbacks(execute=True):
            quitar_foto(self.base, self.negro)
        self.assertFalse(FotoColor.objects.exists())
        self.assertFalse(default_storage.exists(nombre))

    def test_quitar_sin_foto_no_falla(self):
        quitar_foto(self.base, None)
        quitar_foto(self.base, self.negro)
        self.assertFalse(FotoColor.objects.exists())

    def test_variante_lanza(self):
        with self.assertRaises(ValueError):
            poner_foto(self.aereo, None, _foto())
        with self.assertRaises(ValueError):
            quitar_foto(self.aereo, None)

    def test_color_no_asignado_lanza(self):
        rojo = Color.objects.create(nombre='rojo')
        with self.assertRaises(ValueError):
            poner_foto(self.base, rojo, _foto())
        self.assertFalse(FotoColor.objects.exists())

    def test_modelos_inventario(self):
        vieja = TipoArticulo.objects.create(
            nombre='Sudadera G5', keywords='sudadera g5', costo=Decimal('1'))
        gorra = TipoArticulo.objects.create(
            nombre='Gorra NY', keywords='gorra ny', costo=Decimal('1'),
            stock_por_cantidad=True)
        nuevo = TipoArticulo.objects.create(
            nombre='Dunk Low', keywords='dunk low', costo=Decimal('1'))
        nuevo.colores.add(self.negro, self.marino)
        modelos = list(modelos_inventario())
        self.assertIn(self.base, modelos)
        self.assertIn(gorra, modelos)
        self.assertIn(nuevo, modelos)
        self.assertNotIn(self.aereo, modelos)
        self.assertNotIn(self.maritimo, modelos)
        self.assertNotIn(vieja, modelos)
        self.assertEqual(len(modelos), len(set(modelos)))

    def test_resumen_cuenta_solo_colores_asignados(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
        self.base.colores.remove(self.negro)
        tipo = modelos_inventario().get(pk=self.base.pk)
        r = resumen_fotos(tipo)
        self.assertEqual(r['colores_total'], 1)
        self.assertEqual(r['colores_con_foto'], 0)
        self.assertIs(r['faltan_colores'], True)
        self.assertIs(r['tiene_foto'], False)

    def test_resumen_clase(self):
        gorra = TipoArticulo.objects.create(
            nombre='Gorra NY', keywords='gorra ny', costo=Decimal('1'),
            stock_por_cantidad=True)
        self.assertEqual(resumen_fotos(self.base)['clase'], 'tenis')
        self.assertEqual(resumen_fotos(gorra)['clase'], 'gorras')

    def test_resumen_sin_colores_no_faltan(self):
        gorra = TipoArticulo.objects.create(
            nombre='Gorra NY', keywords='gorra ny', costo=Decimal('1'),
            stock_por_cantidad=True)
        r = resumen_fotos(gorra)
        self.assertEqual((r['colores_total'], r['colores_con_foto']), (0, 0))
        self.assertIs(r['faltan_colores'], False)

    def test_resumen_sin_consultas_extra(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
        modelos = list(modelos_inventario())
        with self.assertNumQueries(0):
            for t in modelos:
                resumen_fotos(t)

    def test_resumen_con_solo_foto_de_color_cuenta_como_con_foto(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, self.negro, _foto())
            poner_foto(self.base, self.marino, _foto())
        r = resumen_fotos(modelos_inventario().get(pk=self.base.pk))
        self.assertIs(r['tiene_foto'], True)
        self.assertIs(r['foto_propia'], False)
        self.assertEqual(r['portada_color'], 'marino')  # alfabético: marino < negro
        self.assertTrue(r['portada_url'].endswith('.jpg'))

    def test_resumen_foto_propia_no_trae_color(self):
        with self.captureOnCommitCallbacks(execute=True):
            poner_foto(self.base, None, _foto())
            poner_foto(self.base, self.negro, _foto())
        r = resumen_fotos(modelos_inventario().get(pk=self.base.pk))
        self.assertIs(r['foto_propia'], True)
        self.assertIsNone(r['portada_color'])
        self.base.refresh_from_db()
        self.assertEqual(r['portada_url'], self.base.foto.url)

    def test_resumen_sin_nada(self):
        r = resumen_fotos(modelos_inventario().get(pk=self.base.pk))
        self.assertEqual((r['tiene_foto'], r['foto_propia'], r['portada_url'], r['portada_color']),
                         (False, False, None, None))
