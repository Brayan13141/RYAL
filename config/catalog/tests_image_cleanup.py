"""Tests de catalog/image_cleanup (clean_supplier_scene).

Los que necesitan numpy se saltan si no está instalado requirements-imgtools.txt.
Ninguno carga el OCR real (RapidOCR) ni u2net real: se inyectan `detectar` y
`silueta` falsos.
"""
import json
import shutil
import tempfile
from pathlib import Path
from unittest import skipIf

from django.test import SimpleTestCase

from catalog.image_cleanup import deteccion, triage

try:
    import numpy as np
except ImportError:  # entorno sin requirements-imgtools.txt
    np = None

SIN_NUMPY = np is None
MOTIVO_SKIP = 'requiere requirements-imgtools.txt (numpy)'


class TriageTests(SimpleTestCase):

    def test_sin_overrides_va_a_auto(self):
        self.assertEqual(triage.clase_de('ZA-486'), triage.AUTO)
        self.assertEqual(triage.clase_de('cualquier cosa'), triage.AUTO)
        self.assertEqual(triage.clase_de(''), triage.AUTO)

    def test_override_por_nombre(self):
        overrides = {'ZA-486': triage.MANUAL}
        self.assertEqual(triage.clase_de('ZA-486', overrides), triage.MANUAL)
        self.assertEqual(triage.clase_de('ZA-047', overrides), triage.AUTO)

    def test_override_por_ruta_le_gana_al_de_nombre(self):
        overrides = {'ZA-486': triage.MANUAL, 'pending/11222.jpg': triage.AUTO}
        self.assertEqual(
            triage.clase_de('ZA-486', overrides, ruta='pending/11222.jpg'), triage.AUTO)
        self.assertEqual(
            triage.clase_de('ZA-486', overrides, ruta='pending/99999.jpg'), triage.MANUAL)
        self.assertEqual(triage.clase_de('ZA-486', overrides), triage.MANUAL)


class CargarOverridesTests(SimpleTestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _escribir(self, contenido):
        p = self.tmp / 'overrides.json'
        p.write_text(json.dumps(contenido), encoding='utf-8')
        return p

    def test_carga_un_objeto_valido(self):
        p = self._escribir({'ZA-486': 'manual', 'ZA-047': 'auto'})
        self.assertEqual(triage.cargar_overrides(p), {'ZA-486': 'manual', 'ZA-047': 'auto'})

    def test_rechaza_clase_invalida(self):
        p = self._escribir({'ZA-486': 'A'})
        with self.assertRaises(ValueError):
            triage.cargar_overrides(p)

    def test_rechaza_algo_que_no_es_objeto(self):
        p = self._escribir(['ZA-486'])
        with self.assertRaises(ValueError):
            triage.cargar_overrides(p)


class ClasificarTests(SimpleTestCase):
    """clasificar() es pura: nunca carga RapidOCR real."""

    def _resultado(self, texto, confianza=0.9, poligono=None):
        poligono = poligono or [[10, 10], [50, 10], [50, 20], [10, 20]]
        return (poligono, texto, confianza)

    def test_detecta_variaciones_de_capverse(self):
        for texto in ('CAPVERSE', 'capverse', 'CAP VERSE', 'CAPVERSE™', 'Capverse'):
            marcas, otras, mixtas, texto_otras = deteccion.clasificar([self._resultado(texto)])
            self.assertEqual(len(marcas), 1, texto)
            self.assertEqual(otras, [], texto)
            self.assertEqual(mixtas, [], texto)

    def test_ignora_confianza_baja(self):
        marcas, otras, mixtas, texto_otras = deteccion.clasificar(
            [self._resultado('CAPVERSE', confianza=0.79)])
        self.assertEqual(marcas, [])
        self.assertEqual(len(otras), 1)
        self.assertEqual(mixtas, [])

    def test_confianza_en_el_limite_cuenta(self):
        marcas, _, _, _ = deteccion.clasificar([self._resultado('CAPVERSE', confianza=0.8)])
        self.assertEqual(len(marcas), 1)

    def test_separa_otras(self):
        resultados = [
            self._resultado('CAPVERSE'),
            self._resultado('HATS · CULTURE · LIFESTYLE'),
            self._resultado('MÉXICO'),
        ]
        marcas, otras, mixtas, texto_otras = deteccion.clasificar(resultados)
        self.assertEqual(len(marcas), 1)
        self.assertEqual(len(otras), 2)
        self.assertEqual(mixtas, [])

    def test_tolera_none(self):
        self.assertEqual(deteccion.clasificar(None), ([], [], [], {}))

    def test_caja_es_el_rectangulo_que_envuelve_el_poligono(self):
        poligono = [[15, 100], [80, 95], [82, 120], [17, 125]]
        marcas, _, _, _ = deteccion.clasificar([self._resultado('CAPVERSE', poligono=poligono)])
        self.assertEqual(marcas, [(15, 95, 82, 125)])


class ClasificarMixtasTests(SimpleTestCase):
    """I3a: CAPVERSE pegado a otro texto en la misma línea del OCR."""

    def _resultado(self, texto, confianza=0.9, poligono=None):
        poligono = poligono or [[10, 10], [50, 10], [50, 20], [10, 20]]
        return (poligono, texto, confianza)

    def test_texto_extra_en_la_misma_linea_va_a_mixtas(self):
        for texto in ('CAPVERSE HATS', 'CAPVERSEMEXICO', 'CAPVERSE—HATS·CULTURE·LIFESTYLE'):
            marcas, otras, mixtas, texto_otras = deteccion.clasificar([self._resultado(texto)])
            self.assertEqual(marcas, [], texto)
            self.assertEqual(otras, [], texto)
            self.assertEqual(len(mixtas), 1, texto)

    def test_tm_y_simbolos_se_toleran_y_van_a_marcas(self):
        for texto in ('CAPVERSE™', 'CAPVERSE TM', 'CAP VERSE'):
            marcas, otras, mixtas, texto_otras = deteccion.clasificar([self._resultado(texto)])
            self.assertEqual(len(marcas), 1, texto)
            self.assertEqual(mixtas, [], texto)


class ClasificarLineaProveedorTests(SimpleTestCase):
    """v3: el letrero es un bloque -CAPVERSE y la línea del proveedor van
    juntas a `marcas`- pero la regla es por TEXTO, nunca por posición."""

    def _resultado(self, texto, confianza=0.9, poligono=None):
        poligono = poligono or [[10, 10], [50, 10], [50, 20], [10, 20]]
        return (poligono, texto, confianza)

    def test_linea_del_proveedor_es_marca(self):
        for texto in (
            'Chinas Trend Hat Supplier,Factory Direct',
            'Chinas Trend Hat Supplier, Factory Direct',
            'CHINAS TREND HAT SUPPLIER',
            'Factory Direct',
        ):
            marcas, otras, mixtas, texto_otras = deteccion.clasificar([self._resultado(texto)])
            self.assertEqual(len(marcas), 1, texto)
            self.assertEqual(otras, [], texto)
            self.assertEqual(mixtas, [], texto)

    def test_linea_del_proveedor_no_pasa_por_mixtas(self):
        """I3a (mixtas) es sólo para CAPVERSE: la línea completa se borra
        entera, no hay 'texto extra' que proteger dentro de ella."""
        marcas, otras, mixtas, texto_otras = deteccion.clasificar(
            [self._resultado('Chinas Trend Hat Supplier, Factory Direct')])
        self.assertEqual(len(marcas), 1)
        self.assertEqual(mixtas, [])

    def test_eslogan_del_otro_letrero_nunca_es_marca(self):
        for texto in ('HATS · CULTURE · LIFESTYLE', 'HATS·CULTURE·LIFESTYLE',
                      'GOOD HATS BETTER PEOPLE', 'CAP YOUR STYLE', 'MÉXICO'):
            marcas, otras, mixtas, texto_otras = deteccion.clasificar([self._resultado(texto)])
            self.assertEqual(marcas, [], texto)
            self.assertEqual(len(otras), 1, texto)
            self.assertEqual(mixtas, [], texto)

    def test_eslogan_debajo_de_capverse_no_se_borra_por_texto_no_por_posicion(self):
        """El caso crítico (decisión del dueño): "HATS · CULTURE · LIFESTYLE"
        se conserva. Acá se lo coloca a propósito EN LA MISMA POSICIÓN donde
        iría la línea del proveedor -justo debajo de CAPVERSE, pegado- para que
        una implementación que clasificara por posición (cualquier caja debajo
        de CAPVERSE) en vez de por texto haga fallar este test."""
        capverse = self._resultado('CAPVERSE', poligono=[[10, 10], [90, 10], [90, 30], [10, 30]])
        eslogan_pegado_debajo = self._resultado(
            'HATS · CULTURE · LIFESTYLE', poligono=[[10, 36], [90, 36], [90, 50], [10, 50]])
        marcas, otras, mixtas, texto_otras = deteccion.clasificar([capverse, eslogan_pegado_debajo])
        self.assertEqual(len(marcas), 1)  # sólo CAPVERSE
        self.assertEqual(len(otras), 1)  # el eslogan, conservado
        self.assertEqual(mixtas, [])


class ModuloCargaTests(SimpleTestCase):
    """El servidor no tiene estas dependencias: importar los módulos no puede
    exigirlas (sólo se cargan de forma perezosa, dentro de Detector/Silueta o de la función que las usa)."""

    def test_deteccion_no_importa_rapidocr(self):
        import sys
        import catalog.image_cleanup.deteccion  # noqa: F401
        self.assertIn('catalog.image_cleanup.deteccion', sys.modules)
        self.assertNotIn('rapidocr_onnxruntime', sys.modules)

    @skipIf(SIN_NUMPY, MOTIVO_SKIP)
    def test_relleno_no_importa_scipy(self):
        """v8: scipy (zona_neon, filtrar_escudo) sólo se importa dentro de las
        funciones que lo usan."""
        import subprocess
        import sys
        codigo = ('import sys; import catalog.image_cleanup.relleno; '
                  'print("scipy" in sys.modules)')
        salida = subprocess.run([sys.executable, '-c', codigo], capture_output=True, text=True,
                                cwd=str(Path(__file__).resolve().parent.parent), check=True)
        self.assertEqual(salida.stdout.strip(), 'False')

    @skipIf(SIN_NUMPY, MOTIVO_SKIP)
    def test_producto_no_importa_rembg(self):
        """v5: rembg (que carga u2net) es pesado
        -sólo se importa dentro de producto.Silueta.__init__."""
        import sys
        import catalog.image_cleanup.producto  # noqa: F401
        self.assertIn('catalog.image_cleanup.producto', sys.modules)
        self.assertNotIn('rembg', sys.modules)


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class FusionarMarcasTests(SimpleTestCase):
    """v3: el letrero es un bloque -CAPVERSE y la línea del proveedor se
    fusionan en una sola caja antes de calcular la máscara-."""

    def setUp(self):
        from catalog.image_cleanup import relleno
        self.relleno = relleno

    def test_dos_cajas_pegadas_se_fusionan_en_una(self):
        """Caso real: CAPVERSE arriba, la línea del proveedor 6px debajo,
        mismo ancho aproximado."""
        capverse = (100, 100, 300, 130)  # alto 30
        linea_proveedor = (100, 136, 300, 150)  # arranca 6px debajo de y1=130
        fusionadas = self.relleno.fusionar_marcas([capverse, linea_proveedor])
        self.assertEqual(fusionadas, [(100, 100, 300, 150)])

    def test_dos_cajas_lejanas_siguen_separadas(self):
        """Dos letreros distintos en la misma foto: no se tocan."""
        letrero_1 = (100, 100, 300, 130)
        letrero_2 = (100, 500, 300, 530)
        fusionadas = self.relleno.fusionar_marcas([letrero_1, letrero_2])
        self.assertEqual(sorted(fusionadas), sorted([letrero_1, letrero_2]))

    def test_tres_en_cadena_se_fusionan_en_una_sola(self):
        """Las uniones en cadena tienen que converger: a se pega a b, b se
        pega a c, pero a y c no están directamente cerca."""
        a = (100, 100, 300, 130)
        b = (100, 136, 300, 150)
        c = (100, 156, 300, 180)
        fusionadas = self.relleno.fusionar_marcas([a, b, c])
        self.assertEqual(fusionadas, [(100, 100, 300, 180)])

    def test_sin_cajas_devuelve_lista_vacia(self):
        self.assertEqual(self.relleno.fusionar_marcas([]), [])

    def test_una_sola_caja_no_cambia(self):
        caja = (10, 10, 50, 30)
        self.assertEqual(self.relleno.fusionar_marcas([caja]), [caja])


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class PromoverMonogramasTests(SimpleTestCase):
    """v4: el logo de fondo es un lockup de dos partes -el monograma "CV"
    pegado arriba de CAPVERSE-. Sólo un "CV" pegado a un CAPVERSE cuenta como
    marca; un "CV" suelto (p. ej. bordado en una gorra a la venta) no se toca
    nunca."""

    def setUp(self):
        from catalog.image_cleanup import relleno
        self.relleno = relleno

    def test_cv_pegado_arriba_de_capverse_se_promueve_y_el_par_fusiona(self):
        capverse = (100, 100, 300, 130)
        cv = (140, 60, 260, 94)
        marcas, otras = self.relleno.promover_monogramas([capverse], [cv], {cv: 'CV'})
        self.assertEqual(sorted(marcas), sorted([capverse, cv]))
        self.assertEqual(otras, [])
        fusionadas = self.relleno.fusionar_marcas(marcas)
        self.assertEqual(fusionadas, [(100, 60, 300, 130)])

    def test_cv_lejos_de_cualquier_capverse_no_se_promueve(self):
        """Caso crítico (protege el producto): un "CV" bordado en una gorra
        que se está vendiendo, lejos de cualquier CAPVERSE, nunca se debe
        promover ni terminar borrado. Si alguien promoviera todo "CV" sin
        mirar la geometría, este test falla."""
        capverse = (100, 100, 300, 130)
        cv_bordado_en_la_gorra = (900, 800, 950, 840)
        marcas, otras = self.relleno.promover_monogramas(
            [capverse], [cv_bordado_en_la_gorra], {cv_bordado_en_la_gorra: 'CV'})
        self.assertEqual(marcas, [capverse])
        self.assertEqual(otras, [cv_bordado_en_la_gorra])

    def test_variantes_de_cv_pegadas_a_capverse_no_se_promueven(self):
        """Sólo el texto EXACTO 'CV' promueve: 'CVX', 'ACV', 'CV2' no, aunque
        estén pegadas a la marca."""
        capverse = (100, 100, 300, 130)
        for texto in ('CVX', 'ACV', 'CV2'):
            caja = (140, 60, 260, 94)  # misma posición pegada que sí promovería un 'CV' exacto
            marcas, otras = self.relleno.promover_monogramas(
                [capverse], [caja], {caja: texto})
            self.assertEqual(marcas, [capverse], texto)
            self.assertEqual(otras, [caja], texto)

    def test_caso_real_medido_promovida_fusionada_y_sin_choque(self):
        """Coordenadas medidas sobre RYL-CAP-9582.jpg/RYL-CAP-9561.jpg (ver
        v4-brief.md): antes de este cambio estas dos cajas se superponían y
        la imagen entera caía en manual por `choca_con_texto`. Promovida y
        fusionada, queda una sola marca y nada en `otras` que limite la zona."""
        marca = (2, 612, 102, 654)
        cv = (8, 515, 106, 625)
        marcas, otras = self.relleno.promover_monogramas([marca], [cv], {cv: 'CV'})
        self.assertEqual(otras, [])
        fusionadas = self.relleno.fusionar_marcas(marcas)
        self.assertEqual(fusionadas, [(2, 515, 106, 654)])


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class TaparConParedTests(SimpleTestCase):
    """v5: tapa la zona con el color de la pared, restando la silueta del
    producto. Escena sintética: pared oscura uniforme + un "letrero" brillante
    + un "producto" claro que se superpone parcialmente con el letrero."""

    def setUp(self):
        from catalog.image_cleanup import relleno
        self.relleno = relleno

    def _escena(self):
        from PIL import Image, ImageDraw
        img = Image.new('RGB', (200, 200), (20, 20, 20))  # pared oscura uniforme
        dibujo = ImageDraw.Draw(img)
        dibujo.rectangle([40, 40, 159, 159], fill=(250, 250, 250))  # "letrero" brillante
        dibujo.rectangle([70, 100, 129, 169], fill=(100, 150, 200))  # "producto"
        producto = np.zeros((200, 200), dtype=np.uint8)
        producto[100:170, 70:130] = 255  # 255 = producto sólido
        return img, producto

    def test_producto_solido_no_cambia_ni_un_pixel(self):
        img, producto = self._escena()
        zona = (40, 40, 160, 160)
        resultado, _ = self.relleno.tapar_con_pared(img, zona, producto, difuminado=2)
        antes = np.asarray(img)
        despues = np.asarray(resultado)
        solido = producto == 255
        np.testing.assert_array_equal(despues[solido], antes[solido])

    def test_dentro_de_la_zona_y_fuera_del_producto_cambia(self):
        img, producto = self._escena()
        zona = (40, 40, 160, 160)
        resultado, _ = self.relleno.tapar_con_pared(img, zona, producto, difuminado=2)
        antes = np.asarray(img)
        despues = np.asarray(resultado)
        # (50, 50): dentro de la zona, bien afuera del producto (filas 100-170)
        self.assertFalse(np.array_equal(despues[50, 50], antes[50, 50]))

    def test_el_color_usado_es_el_de_la_pared(self):
        img, producto = self._escena()
        zona = (40, 40, 160, 160)
        resultado, _ = self.relleno.tapar_con_pared(img, zona, producto, difuminado=2)
        despues = np.asarray(resultado)
        # bien adentro de la zona, lejos del borde difuminado y del producto
        muestra = despues[50:55, 50:55].astype(float)
        self.assertLess(abs(muestra.mean() - 20), 5)  # tolerancia por el ruido gaussiano σ=2

    def test_mascara_efectiva_resta_el_producto(self):
        img, producto = self._escena()
        zona = (40, 40, 160, 160)
        _, mascara = self.relleno.tapar_con_pared(img, zona, producto, difuminado=2)
        self.assertEqual(mascara.shape, (200, 200))
        # dentro del producto sólido, la máscara efectiva es 0 -de ahí que no
        # se toque ni un píxel (ver test_producto_solido_no_cambia_ni_un_pixel)
        self.assertTrue((mascara[producto == 255] == 0).all())
        self.assertGreater(mascara[50, 50], 0.9)  # bien adentro de la zona, sin producto

    def test_v8_el_interior_queda_tapado_entero_hasta_el_borde(self):
        """v8, causa del fantasma de ZA-316: con el difuminado centrado en el
        borde de la zona, la franja interior pegada al borde quedaba tapada a
        medias. Ahora el interior va entero (1.0) y el difuminado se extiende
        hacia afuera."""
        img, _ = self._escena()
        sin_producto = np.zeros((200, 200), dtype=np.uint8)
        zona = (40, 40, 160, 160)
        _, mascara = self.relleno.tapar_con_pared(img, zona, sin_producto, difuminado=18)
        self.assertEqual(mascara[41, 100], 1.0)  # 1 px adentro del borde de arriba
        self.assertEqual(mascara[100, 159], 1.0)  # 1 px adentro del borde derecho
        self.assertGreater(mascara[35, 100], 0)  # 5 px afuera: el difuminado sigue
        self.assertLess(mascara[5, 5], 0.05)  # lejos de la zona, casi nada


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class FiltrarEscudoTests(SimpleTestCase):
    """v8: u2net a veces toma letras brillantes del letrero como producto, y el
    escudo las protegía del tapado (ZA-341, ZA-331). `filtrar_escudo` quita del
    escudo lo que no puede ser una gorra."""

    def setUp(self):
        from catalog.image_cleanup import relleno
        self.relleno = relleno

    def test_componente_chico_respecto_del_mayor_se_descarta(self):
        escudo = np.zeros((400, 400), dtype=np.uint8)
        escudo[200:360, 50:250] = 255  # la gorra: 32000 px
        escudo[20:30, 350:360] = 255  # 100 px, < 5% del mayor
        filtrado = self.relleno.filtrar_escudo(escudo, [], alto_palabra=20)
        self.assertTrue((filtrado[200:360, 50:250] == 255).all())
        self.assertTrue((filtrado[20:30, 350:360] == 0).all())

    def test_componente_con_el_centro_en_el_letrero_se_descarta(self):
        escudo = np.zeros((400, 400), dtype=np.uint8)
        escudo[250:390, 20:380] = 255  # la gorra
        escudo[100:130, 105:195] = 255  # letras "CAPVE" tomadas como producto (>5%)
        marca = (100, 100, 200, 130)
        filtrado = self.relleno.filtrar_escudo(escudo, [marca], alto_palabra=30)
        self.assertTrue((filtrado[100:130, 105:195] == 0).all())
        self.assertTrue((filtrado[250:390, 20:380] == 255).all())

    def test_escudo_que_cubre_el_letrero_ancho_se_corta_bajo_la_palabra(self):
        """ZA-358: u2net tomó el letrero entero pegado a las gorras como un
        solo objeto. Si cubre más de ESCUDO_CORTE_MIN de una palabra ancha, se
        corta por encima de media palabra bajo su borde inferior."""
        escudo = np.zeros((600, 600), dtype=np.uint8)
        escudo[50:550, 50:550] = 255  # un solo objeto: letrero + gorras
        marca = (100, 100, 400, 140)  # 300 px de ancho, cubierta al 100%
        filtrado = self.relleno.filtrar_escudo(escudo, [marca], alto_palabra=40)
        self.assertTrue((filtrado[:160] == 0).all())  # 140 + 0.5 * 40
        self.assertTrue((filtrado[160:550, 50:550] == 255).all())

    def test_palabra_angosta_no_corta_el_escudo(self):
        escudo = np.zeros((600, 600), dtype=np.uint8)
        escudo[50:550, 50:550] = 255
        marca = (100, 100, 180, 140)  # 80 px: un logo chico, no el letrero
        filtrado = self.relleno.filtrar_escudo(escudo, [marca], alto_palabra=40)
        self.assertTrue((filtrado[50:550, 50:550] == 255).all())


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class ZonaNeonTests(SimpleTestCase):
    """v8: la zona a tapar es el neón completo -palabra, dibujo o corona,
    eslogan y marco-, no la caja de la palabra con márgenes fijos."""

    def setUp(self):
        from catalog.image_cleanup import relleno
        self.relleno = relleno

    def _escena(self):
        arr = np.full((600, 800, 3), 30, dtype=np.uint8)  # pared oscura
        arr[200:240, 300:500] = 240  # la palabra
        arr[120:195, 360:440] = 240  # la corona, pegada arriba (a 5 px)
        arr[500:540, 50:150] = 240  # otro objeto brillante, fuera de la ventana
        return arr

    def test_toma_la_corona_pegada_arriba_de_la_palabra(self):
        arr = self._escena()
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [], escudo, alto_palabra=40)
        pad = self.relleno.NEON_PAD
        self.assertEqual(z, (300 - pad, 120 - pad, 499 + pad, 239 + pad))

    def test_no_toma_brillos_fuera_de_la_ventana(self):
        arr = self._escena()
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [], escudo, alto_palabra=40)
        self.assertGreater(z[0], 150)
        self.assertLess(z[3], 500)

    def test_suma_el_eslogan_pegado_debajo(self):
        arr = self._escena()
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        eslogan = (330, 262, 470, 280)  # "HATS · CULTURE · LIFESTYLE", 22 px abajo
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [eslogan], escudo, alto_palabra=40)
        self.assertEqual(z[3], 280 + self.relleno.NEON_PAD)

    def test_respeta_un_texto_lateral(self):
        arr = self._escena()
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        lateral = (230, 150, 285, 170)  # "YOUR", a la izquierda de la palabra
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [lateral], escudo, alto_palabra=40)
        self.assertEqual(z[0], 285 + self.relleno.NEON_SEPARACION)

    def test_sin_neon_devuelve_la_caja_de_la_palabra(self):
        arr = np.full((600, 800, 3), 30, dtype=np.uint8)
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [], escudo, alto_palabra=40)
        self.assertEqual(z, (300, 200, 500, 240))

    def test_no_toma_el_producto_brillante(self):
        arr = self._escena()
        escudo = np.zeros(arr.shape[:2], dtype=np.uint8)
        escudo[120:195, 360:440] = 255  # lo "brillante" de arriba es una gorra
        z = self.relleno.zona_neon(arr, (300, 200, 500, 240), [], escudo, alto_palabra=40)
        self.assertEqual(z[1], 200 - self.relleno.NEON_PAD)


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class EndurecerTests(SimpleTestCase):
    """producto.endurecer: lleva la máscara suave de u2net a 0/255 duro."""

    def setUp(self):
        from catalog.image_cleanup import producto
        self.producto = producto

    def test_por_encima_del_umbral_alto_da_255(self):
        self.assertEqual(self.producto.endurecer(90, bajo=40, alto=90), 255)

    def test_por_debajo_del_umbral_bajo_da_0(self):
        self.assertEqual(self.producto.endurecer(40, bajo=40, alto=90), 0)

    def test_a_mitad_de_camino_da_128(self):
        self.assertEqual(self.producto.endurecer(65, bajo=40, alto=90), 128)

    def test_umbrales_invalidos_lanza(self):
        with self.assertRaises(ValueError):
            self.producto.endurecer(65, bajo=90, alto=40)
        with self.assertRaises(ValueError):
            self.producto.endurecer(65, bajo=50, alto=50)

    def test_funciona_sobre_un_array(self):
        entrada = np.array([0, 40, 65, 90, 255], dtype=np.uint8)
        salida = self.producto.endurecer(entrada, bajo=40, alto=90)
        np.testing.assert_array_equal(salida, [0, 0, 128, 255, 255])


def _jpeg(ancho=60, alto=40, color=(10, 120, 200)):
    """Bytes de un JPEG real, para simular la descarga."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (ancho, alto), color)
    ImageDraw.Draw(im).rectangle([15, 10, 44, 29], fill=(230, 40, 10))
    buf = BytesIO()
    im.save(buf, 'JPEG', quality=95)
    return buf.getvalue()


def _bytes_modo(modo, tam=(60, 40), color=None, formato='PNG'):
    """Bytes de una imagen en un modo de color dado (RGBA, CMYK, ...)."""
    from io import BytesIO
    from PIL import Image
    im = Image.new(modo, tam, color) if color is not None else Image.new(modo, tam)
    buf = BytesIO()
    im.save(buf, formato)
    return buf.getvalue()


def _detectar_una_marca(caja=(15, 10, 30, 20), otras=()):
    """Encuentra `caja` la primera vez que se llama (la detección inicial) y ya
    no la encuentra después (I3b: el chequeo posterior al tapado, que en la
    vida real ya no vería la marca porque quedó tapada)."""
    llamadas = []
    def detectar(imagen):
        llamadas.append(1)
        if len(llamadas) == 1:
            return [caja], list(otras), [], {}
        return [], list(otras), [], {}
    return detectar


def _detectar_sin_marca(imagen):
    return [], [], [], {}


def _detectar_secuencia(resultados):
    it = iter(resultados)
    def detectar(imagen):
        return next(it)
    return detectar


def _pintar_un_pixel_fuera(imagen):
    """Para simular un tapado roto: toca un píxel bien afuera de toda zona."""
    from PIL import Image
    arr = np.array(imagen)
    arr[0, 0] = (arr[0, 0].astype(int) + 50) % 256
    return Image.fromarray(arr)


class _SiluetaFalsa:
    """Doble de producto.Silueta para tests: nunca carga rembg/u2net real -en
    una escena sintética no hay ningún producto real que proteger, así que una
    máscara toda en cero (equivale a "no se detectó producto") es un doble
    seguro por defecto. Se usa en cualquier test que llegue al camino del
    letrero grande (`runner.procesar` con `silueta=None` construiría
    `producto.Silueta()` real -justo lo que la regla dura prohíbe)."""

    def mascara(self, imagen):
        ancho, alto = imagen.size
        return np.zeros((alto, ancho), dtype=np.uint8)


class _MediaTemporal:
    """MEDIA_ROOT temporal: nada de este plan escribe en config/media/ real."""

    def _media(self):
        tmp = Path(tempfile.mkdtemp(prefix='limpieza-test-'))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        return tmp


@skipIf(SIN_NUMPY, MOTIVO_SKIP)  # runner importa numpy
class LeerManifiestoTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.dir = self._media()

    def _manifiesto(self, texto):
        p = self.dir / 'manifiesto.txt'
        p.write_text(texto, encoding='utf-8')
        return p

    def test_lee_entradas_salta_vacias_y_deduplica(self):
        p = self._manifiesto(
            'inactivo|ZA-047|products/RYL-CAP-002_0.jpg\n'
            '\n'
            'pendiente|ZA-486|pending/11222.jpg\n'
            'inactivo|ZA-047|products/RYL-CAP-002_0.jpg\n'
        )
        e = self.runner.leer_manifiesto(p)
        self.assertEqual([x.ruta for x in e], ['products/RYL-CAP-002_0.jpg', 'pending/11222.jpg'])
        self.assertEqual(e[1], self.runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg'))

    def test_rechaza_campos_de_mas_o_de_menos(self):
        for linea in ('inactivo|ZA-047', 'inactivo|ZA-047|products/a.jpg|extra'):
            with self.assertRaises(self.runner.ManifiestoInvalido, msg=linea):
                self.runner.leer_manifiesto(self._manifiesto(linea + '\n'))

    def test_rechaza_tipo_desconocido(self):
        with self.assertRaises(self.runner.ManifiestoInvalido):
            self.runner.leer_manifiesto(self._manifiesto('borrado|ZA-1|products/a.jpg\n'))

    def test_acepta_productos_activos(self):
        """2026-09-29: también se limpian las gorras activas, que están a la
        vista en la tienda (122 ZA en virales, más urbanas y lujo)."""
        e = self.runner.leer_manifiesto(self._manifiesto('activo|ZA-104|products/a.jpg\n'))
        self.assertEqual(e, [self.runner.Entrada('activo', 'ZA-104', 'products/a.jpg')])

    def test_rechaza_rutas_fuera_de_products_y_pending(self):
        for ruta in ('../settings.py', 'products/../../x.jpg', 'static/a.jpg',
                     '/root/app/a.jpg', 'products/sub/a.jpg', 'products',
                     'products/..\\..\\x.jpg', 'products/C:x.jpg', 'products/a.jpg:ads',
                     'products/ a.jpg', 'products/a.jpg.'):
            with self.assertRaises(self.runner.ManifiestoInvalido, msg=ruta):
                self.runner.leer_manifiesto(self._manifiesto(f'inactivo|ZA-1|{ruta}\n'))

    def test_rechaza_colision_de_mayusculas(self):
        texto = (
            'inactivo|ZA-1|products/a.jpg\n'
            'inactivo|ZA-1|products/A.JPG\n'
        )
        with self.assertRaises(self.runner.ManifiestoInvalido):
            self.runner.leer_manifiesto(self._manifiesto(texto))


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class ObtenerOriginalTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()
        self.entrada = runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg')

    def test_baja_una_vez_y_despues_reusa(self):
        llamadas = []
        def bajar(url):
            llamadas.append(url)
            return _jpeg()
        p1 = self.runner.obtener_original(self.entrada, self.media, bajar)
        p2 = self.runner.obtener_original(self.entrada, self.media, bajar)
        self.assertEqual(p1, self.media / '_original' / 'pending' / '11222.jpg')
        self.assertEqual(p1, p2)
        self.assertTrue(p1.exists())
        self.assertEqual(llamadas, ['https://ryalsneackers.com/media/pending/11222.jpg'])

    def test_reintenta_una_vez(self):
        respuestas = [OSError('timeout'), _jpeg()]
        def bajar(url):
            r = respuestas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        p = self.runner.obtener_original(self.entrada, self.media, bajar)
        self.assertTrue(p.exists())

    def test_bytes_que_no_son_imagen_no_se_escriben(self):
        with self.assertRaises(RuntimeError):
            self.runner.obtener_original(self.entrada, self.media, lambda url: b'<html>404</html>')
        self.assertFalse((self.media / '_original' / 'pending' / '11222.jpg').exists())
        self.assertEqual(list((self.media / '_original').rglob('*.part')), [])

    def test_barrera_rechaza_una_ruta_que_escapa_de_original(self):
        """Segunda barrera (además de _validar_ruta, que no corre acá: Entrada no
        pasa por leer_manifiesto): si la ruta resuelve fuera de _original/, se
        rechaza antes de intentar descargar o escribir nada."""
        entrada_maliciosa = self.runner.Entrada('pendiente', 'ZA-1', 'products/../../../fuera.jpg')

        def no_llamar(url):
            raise AssertionError('la barrera tiene que rechazar antes de bajar nada')

        with self.assertRaises(ValueError):
            self.runner.obtener_original(entrada_maliciosa, self.media, no_llamar)


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class GuardarImagenTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()

    def test_jpg_se_guarda_decodificable_y_del_mismo_tamano(self):
        from PIL import Image
        px = np.full((40, 60, 3), 128, dtype=np.uint8)
        destino = self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg'
        self.runner.guardar_imagen(px, destino)
        with Image.open(destino) as im:
            self.assertEqual(im.format, 'JPEG')
            self.assertEqual(im.size, (60, 40))

    def test_extension_no_soportada(self):
        px = np.zeros((4, 4, 3), dtype=np.uint8)
        with self.assertRaises(ValueError):
            self.runner.guardar_imagen(px, self.media / 'x.gif')

    def test_icc_profile_se_conserva_byte_a_byte(self):
        from PIL import Image
        px = np.full((10, 10, 3), 128, dtype=np.uint8)
        blob = b'perfil-icc-de-prueba'
        destino = self.media / '_review' / 'products' / 'icc.jpg'
        self.runner.guardar_imagen(px, destino, icc_profile=blob)
        with Image.open(destino) as im:
            self.assertEqual(im.info.get('icc_profile'), blob)

    def test_sin_icc_profile_no_hay_icc_en_el_archivo(self):
        from PIL import Image
        px = np.full((10, 10, 3), 128, dtype=np.uint8)
        destino = self.media / '_review' / 'products' / 'sin_icc.jpg'
        self.runner.guardar_imagen(px, destino)
        with Image.open(destino) as im:
            self.assertIsNone(im.info.get('icc_profile'))


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class ProcesarTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()
        self.bajar = lambda url: _jpeg()

    def _procesar(self, entrada, detectar=None, overrides=None, **kw):
        detectar = detectar if detectar is not None else _detectar_una_marca()
        # Toda imagen con marca calcula la silueta del producto: sin este
        # doble, `procesar` instanciaría producto.Silueta() REAL (regla dura:
        # nunca cargar rembg/u2net en un test).
        kw.setdefault('silueta', _SiluetaFalsa())
        kw.setdefault('bajar', self.bajar)
        return self.runner.procesar(entrada, media_root=self.media, detectar=detectar,
                                    overrides=overrides, **kw)

    def test_ok_escribe_en_review_con_la_misma_ruta(self):
        from PIL import Image
        e = self.runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg')
        r = self._procesar(e)
        self.assertEqual(r['resultado'], 'ok')
        self.assertEqual(r['clase'], 'auto')
        self.assertEqual(r['marcas'], 1)
        self.assertEqual(len(r['mascaras']), 1)
        self.assertIn('cambiado', r)
        salida = self.media / '_review' / 'pending' / '11222.jpg'
        with Image.open(salida) as im:
            self.assertEqual(im.size, (60, 40))
        self.assertTrue((self.media / '_original' / 'pending' / '11222.jpg').exists())

    def test_sin_marca_no_escribe(self):
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=_detectar_sin_marca)
        self.assertEqual((r['resultado'], r['motivo']), ('sin_marca', ''))
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())
        self.assertTrue((self.media / '_original' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_no_escribe_nunca_en_products_ni_pending_reales(self):
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        self._procesar(e)
        self.assertFalse((self.media / 'products').exists())
        self.assertFalse((self.media / 'pending').exists())

    def test_override_manda_a_manual_sin_llamar_detectar(self):
        def no_llamar(imagen):
            raise AssertionError('una manual no pasa por detectar')
        e = self.runner.Entrada('inactivo', 'LA-037', 'products/RYL-CAP-067_0.jpg')
        r = self._procesar(e, detectar=no_llamar, overrides={'LA-037': triage.MANUAL})
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'override'))
        self.assertTrue((self.media / '_original' / 'products' / 'RYL-CAP-067_0.jpg').exists())
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-067_0.jpg').exists())

    def test_v8_toda_marca_se_tapa_una_vez_incluso_un_logo_chico(self):
        """v8: ya no hay camino LaMa. El letrero y un logo chico de fondo,
        lejos entre sí (no se fusionan), se tapan con la pared: un `tapar`
        por marca."""
        from catalog.image_cleanup import relleno
        llamadas_tapar = []
        def tapar_espia(imagen, zona, producto, difuminado=relleno.DIFUMINADO_PARED):
            llamadas_tapar.append(zona)
            return relleno.tapar_con_pared(imagen, zona, producto, difuminado=difuminado)
        letrero = (100, 300, 900, 380)
        logo_chico = (50, 700, 90, 720)
        detectar = _detectar_secuencia([([letrero, logo_chico], [], [], {}), ([], [], [], {})])
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar, tapar=tapar_espia,
                           bajar=lambda url: _jpeg(ancho=1000, alto=800))
        self.assertEqual(r['resultado'], 'ok')
        self.assertEqual(r['marcas'], 2)
        self.assertEqual(len(llamadas_tapar), 2)

    def test_dos_marcas_pegadas_se_fusionan_en_un_solo_tapado(self):
        """v3: CAPVERSE y la línea del proveedor, pegadas, se fusionan en una
        sola caja antes de calcular ninguna zona: un solo llamado a `tapar`."""
        from catalog.image_cleanup import relleno
        llamadas_tapar = []
        def tapar_espia(imagen, zona, producto, difuminado=relleno.DIFUMINADO_PARED):
            llamadas_tapar.append(zona)
            return relleno.tapar_con_pared(imagen, zona, producto, difuminado=difuminado)
        capverse = (50, 50, 250, 90)  # alto 40
        linea_proveedor = (50, 96, 250, 110)  # 6px debajo de y1=90
        detectar = _detectar_secuencia([([capverse, linea_proveedor], [], [], {}),
                                        ([], [], [], {})])
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar, tapar=tapar_espia,
                           bajar=lambda url: _jpeg(ancho=400, alto=300))
        self.assertEqual(r['resultado'], 'ok')
        self.assertEqual(r['marcas'], 1)
        self.assertEqual(len(llamadas_tapar), 1)

    def test_v8_la_zona_es_el_neon_completo(self):
        """v8: `procesar` tapa la zona de `relleno.zona_neon` -el letrero
        brillante entero alrededor de la palabra-, no la caja de la palabra."""
        from io import BytesIO
        from PIL import Image, ImageDraw
        from catalog.image_cleanup import relleno
        im = Image.new('RGB', (800, 600), (30, 30, 30))
        dibujo = ImageDraw.Draw(im)
        dibujo.rectangle([300, 200, 499, 239], fill=(240, 240, 240))  # la palabra
        dibujo.rectangle([360, 120, 439, 194], fill=(240, 240, 240))  # la corona
        buf = BytesIO()
        im.save(buf, 'PNG')
        zonas = []
        def tapar_espia(imagen, zona, producto, difuminado=relleno.DIFUMINADO_PARED):
            zonas.append(zona)
            return relleno.tapar_con_pared(imagen, zona, producto, difuminado=difuminado)
        detectar = _detectar_secuencia([([(300, 200, 500, 240)], [], [], {}), ([], [], [], {})])
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.png')
        r = self._procesar(e, detectar=detectar, tapar=tapar_espia,
                           bajar=lambda url: buf.getvalue())
        self.assertEqual(r['resultado'], 'ok')
        pad = relleno.NEON_PAD
        self.assertEqual(zonas, [(300 - pad, 120 - pad, 499 + pad, 239 + pad)])

    def test_tapar_roto_que_pinta_fuera_de_su_mascara_da_integridad(self):
        from catalog.image_cleanup import relleno
        def tapar_que_pinta_fuera(imagen, zona, producto, difuminado=relleno.DIFUMINADO_PARED):
            resultado, mascara = relleno.tapar_con_pared(imagen, zona, producto, difuminado)
            return _pintar_un_pixel_fuera(resultado), mascara
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=_detectar_una_marca(caja=(200, 150, 260, 170)),
                           tapar=tapar_que_pinta_fuera,
                           bajar=lambda url: _jpeg(ancho=400, alto=300))
        self.assertEqual((r['resultado'], r['motivo']), ('descartada', 'integridad'))
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_extension_no_soportada_va_a_manual_sin_detectar(self):
        def no_llamar(imagen):
            raise AssertionError('.gif no debería llegar a detectar')
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.gif')
        r = self._procesar(e, detectar=no_llamar)
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'formato'))

    def test_rgba_con_transparencia_va_a_manual_modo(self):
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.png')
        r = self._procesar(e, bajar=lambda url: _bytes_modo('RGBA', color=(10, 20, 30, 200)))
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'modo'))

    def test_rgba_opaco_se_procesa_normal(self):
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.png')
        r = self._procesar(e, bajar=lambda url: _bytes_modo('RGBA', color=(10, 20, 30, 255)))
        self.assertEqual(r['resultado'], 'ok')

    def test_cmyk_va_a_manual_modo(self):
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(
            e, bajar=lambda url: _bytes_modo('CMYK', color=(10, 10, 10, 0), formato='TIFF'))
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'modo'))

    def test_conserva_el_perfil_icc_del_original(self):
        from PIL import Image
        blob = b'perfil-icc-original'

        def bajar_con_icc(url):
            from io import BytesIO
            buf = BytesIO()
            Image.new('RGB', (60, 40), (10, 120, 200)).save(
                buf, 'JPEG', quality=95, icc_profile=blob)
            return buf.getvalue()

        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, bajar=bajar_con_icc)
        self.assertEqual(r['resultado'], 'ok')
        with Image.open(self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg') as im:
            self.assertEqual(im.info.get('icc_profile'), blob)

    def test_encoder_roto_se_descarta_por_integridad_en_disco(self):
        from unittest.mock import patch
        from catalog.image_cleanup import runner as runner_mod
        real_codificar = runner_mod.codificar_imagen

        def codificar_roto(pixeles, ext, icc_profile=None):
            rotos = pixeles.copy()
            rotos[:] = 0  # "pinta" todo de negro: fuera de la máscara ya no coincide
            return real_codificar(rotos, ext, icc_profile)

        # Imagen bien grande respecto de la marca: con el difuminado ancho de
        # `tapar_con_pared` (DIFUMINADO_PARED=18), en la imagen chica por
        # defecto la máscara efectiva se desparrama sobre casi todo el lienzo
        # y no queda "fuera" suficiente para detectar la corrupción.
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        with patch.object(runner_mod, 'codificar_imagen', codificar_roto):
            r = self._procesar(e, bajar=lambda url: _jpeg(ancho=300, alto=200))
        self.assertEqual(r['resultado'], 'descartada')
        self.assertTrue(r['motivo'].startswith('integridad_en_disco'), r['motivo'])
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_texto_extra_en_la_misma_linea_va_a_manual_sin_tapar(self):
        def no_llamar(imagen, zona, producto, difuminado=None):
            raise AssertionError('texto_extra no debería llegar a tapar')
        def detectar_mixta(imagen):
            return [], [], [(15, 10, 60, 20)], {}  # p. ej. "CAPVERSE HATS" en una línea
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar_mixta, tapar=no_llamar)
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'texto_extra'))
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_marca_persiste_despues_de_tapar_va_a_manual(self):
        """I3b: un `detectar` falso que la sigue viendo, en el mismo lugar,
        incluso después de tapar -no la tapó del todo- no debe escribir nada."""
        def detectar_persistente(imagen):
            return [(15, 10, 30, 20)], [], [], {}
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar_persistente)
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'marca_persiste'))
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_v8_pedazo_de_la_marca_dentro_de_la_zona_va_a_manual(self):
        """v8, los falsos ok de ZA-341/ZA-331: el OCR ya no lee CAPVERSE sino
        un pedazo ("CAPVE E", "RSE") que cae en `otras`. Dentro de una zona
        tapada, eso también es la marca que persiste."""
        caja = (200, 150, 260, 170)
        detectar = _detectar_secuencia([
            ([caja], [], [], {}),
            ([], [(205, 152, 240, 168)], [], {(205, 152, 240, 168): 'CAPVEE'}),
        ])
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar, bajar=lambda url: _jpeg(ancho=400, alto=300))
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'marca_persiste'))

    def test_v8_logo_chico_fuera_de_las_zonas_no_frena_el_ok(self):
        """v8, decisión de Bryan (2026-09-28): los logos chicos de fondo que
        el OCR no vio al principio se quedan. Si después del tapado aparece
        la marca fuera de toda zona tapada, la imagen igual es `ok`."""
        caja = (200, 150, 260, 170)
        lejos = (10, 260, 60, 280)
        detectar = _detectar_secuencia([
            ([caja], [], [], {}),
            ([lejos], [(300, 10, 390, 30)], [], {(300, 10, 390, 30): 'CIPVERSE'}),
        ])
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar, bajar=lambda url: _jpeg(ancho=400, alto=300))
        self.assertEqual(r['resultado'], 'ok')

    def test_caja_degenerada_va_a_manual(self):
        def no_llamar(imagen, zona, producto, difuminado=None):
            raise AssertionError('caja_invalida no debería llegar a tapar')
        detectar = _detectar_una_marca(caja=(20, 20, 20, 30))  # x1 == x0
        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar, tapar=no_llamar)
        self.assertEqual((r['resultado'], r['motivo']), ('manual', 'caja_invalida'))

    def test_orientacion_exif_6_transpone_antes_de_todo(self):
        """M2: JPEG con orientación 6. `detectar` tiene que ver el tamaño ya
        transpuesto, y la salida sale transpuesta y sin tag de orientación."""
        from PIL import Image
        from io import BytesIO

        crudo = Image.new('RGB', (800, 400), (10, 20, 30))
        exif = crudo.getexif()
        exif[0x0112] = 6
        buf = BytesIO()
        crudo.save(buf, 'JPEG', exif=exif, quality=95)
        datos_crudos = buf.getvalue()

        tamanos_vistos = []

        def detectar_espia(imagen):
            tamanos_vistos.append(imagen.size)
            # transpuesta: 400x800. Caja cerca del borde inferior derecho.
            if len(tamanos_vistos) == 1:
                return [(360, 760, 389, 789)], [], [], {}
            return [], [], [], {}

        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=detectar_espia, bajar=lambda url: datos_crudos)

        self.assertEqual(tamanos_vistos[0], (400, 800))  # detectar recibió el tamaño transpuesto
        self.assertEqual(r['resultado'], 'ok')
        salida = self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg'
        with Image.open(salida) as im:
            self.assertEqual(im.size, (400, 800))
            self.assertIsNone(im.getexif().get(0x0112))

    def test_producto_tocado_si_el_tapado_pisa_el_producto(self):
        """v5, CRÍTICO: aunque un `tapar` roto devuelva una máscara efectiva
        que (mal) dice no haber tocado el producto, el assert de
        `producto_tocado` compara contra la máscara de producto directamente
        -lo agarra igual."""
        from PIL import Image
        from catalog.image_cleanup import relleno
        ancho, alto = 400, 300
        marca = (100, 100, 300, 140)

        class SiluetaConProducto:
            def mascara(self, imagen):
                m = np.zeros((alto, ancho), dtype=np.uint8)
                m[200:280, 150:250] = 255  # la gorra, debajo del letrero
                return m

        def tapar_roto(imagen, zona, producto, difuminado=relleno.DIFUMINADO_PARED):
            arr = np.array(imagen)
            arr[240, 200] = (arr[240, 200].astype(int) + 40) % 256  # pisa el producto
            mascara_efectiva = np.zeros((alto, ancho), dtype=np.float32)
            mascara_efectiva[100:300, 100:300] = 1.0  # bug: no resta el producto
            return Image.fromarray(arr), mascara_efectiva

        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        r = self._procesar(e, detectar=_detectar_una_marca(caja=marca), tapar=tapar_roto,
                           silueta=SiluetaConProducto(),
                           bajar=lambda url: _jpeg(ancho=ancho, alto=alto))
        self.assertEqual((r['resultado'], r['motivo']), ('descartada', 'producto_tocado'))
        self.assertFalse((self.media / '_review' / 'products' / 'RYL-CAP-002_0.jpg').exists())

    def test_v8_letras_tomadas_como_producto_se_tapan_igual(self):
        """v8, ZA-341: u2net toma letras del letrero como producto. El escudo
        se filtra (relleno.filtrar_escudo) antes de tapar, así que esas
        letras se tapan -y la gorra de verdad sigue intacta, píxel a píxel."""
        from io import BytesIO
        from PIL import Image
        ancho, alto = 400, 300
        marca = (100, 100, 200, 130)

        class SiluetaQueTomaLetras:
            def mascara(self, imagen):
                m = np.zeros((alto, ancho), dtype=np.uint8)
                m[180:290, 20:380] = 255  # la gorra
                m[100:130, 105:195] = 255  # letras del letrero tomadas como producto
                return m

        def bajar_png(url):
            buf = BytesIO()
            im = Image.new('RGB', (ancho, alto), (10, 20, 30))
            im.paste((250, 250, 250), (105, 100, 195, 130))  # las letras brillantes
            im.save(buf, 'PNG')
            return buf.getvalue()

        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.png')
        r = self._procesar(e, detectar=_detectar_una_marca(caja=marca),
                           silueta=SiluetaQueTomaLetras(), bajar=bajar_png)
        self.assertEqual(r['resultado'], 'ok')
        with Image.open(self.media / '_original' / 'products' / 'RYL-CAP-002_0.png') as im:
            original = np.asarray(im.convert('RGB'))
        with Image.open(self.media / '_review' / 'products' / 'RYL-CAP-002_0.png') as im:
            revisado = np.asarray(im.convert('RGB'))
        np.testing.assert_array_equal(revisado[180:290, 20:380], original[180:290, 20:380])
        self.assertFalse(np.array_equal(revisado[110:120, 140:160], original[110:120, 140:160]))

    def test_silueta_no_se_calcula_sin_ninguna_marca(self):
        """v7: producto.Silueta (u2net) sólo se instancia si la imagen tiene
        al menos una marca. Nunca se gasta en una imagen `sin_marca`."""
        from unittest.mock import patch
        from catalog.image_cleanup import producto

        def no_instanciar(*a, **kw):
            raise AssertionError('no debería instanciarse sin ninguna marca')

        e = self.runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg')
        with patch.object(producto, 'Silueta', no_instanciar):
            r = self.runner.procesar(e, media_root=self.media, detectar=_detectar_sin_marca,
                                      overrides=None,
                                      bajar=lambda url: _jpeg(ancho=300, alto=200))
        self.assertEqual(r['resultado'], 'sin_marca')


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class EscribirAtomicoTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()

    def test_el_temporal_empieza_con_punto(self):
        from unittest.mock import patch
        import tempfile as tempfile_mod
        capturado = {}
        real_mkstemp = tempfile_mod.mkstemp

        def mkstemp_espia(*a, **kw):
            fd, tmp = real_mkstemp(*a, **kw)
            capturado['tmp'] = tmp
            return fd, tmp

        with patch.object(self.runner.tempfile, 'mkstemp', mkstemp_espia):
            self.runner.escribir_atomico(self.media / 'x.txt', b'hola')
        self.assertTrue(Path(capturado['tmp']).name.startswith('.'), capturado['tmp'])


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class GenerarHojasTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()

    def test_etiqueta_incluye_el_basename_y_la_cantidad_de_marcas(self):
        from unittest.mock import patch
        entradas = [self.runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg')]
        estado = {'pending/11222.jpg': {
            'resultado': 'ok', 'marcas': 2, 'mascaras': [[5, 5, 15, 15], [20, 5, 30, 15]],
            'cambiado': 0.05, 'clase': 'auto',
        }}
        etiquetas = []

        def hojas_de_contacto_falsas(items, **kw):
            etiquetas.extend(etq for etq, _ in items)
            return []

        with patch.object(self.runner.contact_sheet, 'hojas_de_contacto', hojas_de_contacto_falsas):
            self.runner.generar_hojas(entradas, estado, self.media)
        self.assertEqual(etiquetas, ['ZA-486 11222.jpg 2 marca(s)'])

    def test_celda_ok_es_un_collage_antes_despues_de_la_zona_borrada(self):
        from PIL import Image
        original = Image.new('RGB', (100, 60), (10, 10, 10))
        despues = Image.new('RGB', (100, 60), (200, 200, 200))
        (self.media / '_original' / 'pending').mkdir(parents=True)
        (self.media / '_review' / 'pending').mkdir(parents=True)
        original.save(self.media / '_original' / 'pending' / '11222.jpg')
        despues.save(self.media / '_review' / 'pending' / '11222.jpg')
        entradas = [self.runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg')]
        estado = {'pending/11222.jpg': {
            'resultado': 'ok', 'marcas': 1, 'mascaras': [[40, 20, 60, 30]],
            'cambiado': 0.02, 'clase': 'auto',
        }}
        hojas = self.runner.generar_hojas(entradas, estado, self.media)
        ok_hojas = [h for h in hojas if h.name.startswith('ok_')]
        self.assertEqual(len(ok_hojas), 1)
        with Image.open(ok_hojas[0]) as im:
            self.assertGreater(im.size[0], 0)
            self.assertGreater(im.size[1], 0)

    def test_collage_de_mascara_10_a_1_supera_120px_de_alto_en_la_celda_ok(self):
        """I2: con celda=600 (lo que usan las hojas `ok`), el collage de una
        máscara 10:1 (banner típico) tiene que quedar legible, no una tira de
        35px como antes del fix."""
        from PIL import Image
        original = Image.new('RGB', (1200, 800), (10, 10, 10))
        despues = Image.new('RGB', (1200, 800), (200, 200, 200))
        (self.media / '_original' / 'pending').mkdir(parents=True)
        (self.media / '_review' / 'pending').mkdir(parents=True)
        original.save(self.media / '_original' / 'pending' / '11222.jpg')
        despues.save(self.media / '_review' / 'pending' / '11222.jpg')
        mascaras = [(100, 50, 1100, 150)]  # 1000x100 -> 10:1
        combinada = self.runner._celda_antes_despues(
            self.media / '_original' / 'pending' / '11222.jpg',
            self.media / '_review' / 'pending' / '11222.jpg', mascaras)
        miniatura = combinada.copy()
        miniatura.thumbnail((600, 600 - self.runner.contact_sheet.ALTO_ETIQUETA))
        self.assertGreaterEqual(miniatura.size[1], 120)

    def test_antes_corresponde_a_la_misma_zona_que_despues_con_exif_rotado(self):
        """M3: con un original que trae EXIF de orientación 6, el recorte
        "antes" tiene que caer en la misma zona que el "después" (que ya está
        en el marco normalizado). Sin `exif_transpose` en `_celda_antes_despues`
        el recorte "antes" sale de la zona equivocada."""
        from PIL import Image, ImageDraw
        from io import BytesIO

        objetivo = Image.new('RGB', (40, 80), (0, 0, 0))
        ImageDraw.Draw(objetivo).rectangle([10, 60, 29, 79], fill=(255, 255, 255))
        crudo = objetivo.transpose(Image.ROTATE_90)  # 80x40, sin transponer
        exif = crudo.getexif()
        exif[0x0112] = 6

        (self.media / '_original' / 'pending').mkdir(parents=True)
        (self.media / '_review' / 'pending').mkdir(parents=True)
        buf = BytesIO()
        crudo.save(buf, 'JPEG', exif=exif, quality=100)
        (self.media / '_original' / 'pending' / '11222.jpg').write_bytes(buf.getvalue())
        objetivo.save(self.media / '_review' / 'pending' / '11222.jpg', quality=100)

        mascaras = [(10, 60, 29, 79)]
        combinada = self.runner._celda_antes_despues(
            self.media / '_original' / 'pending' / '11222.jpg',
            self.media / '_review' / 'pending' / '11222.jpg', mascaras)

        # El recorte de cada mitad (40x32, con el contexto y el mínimo de
        # aspecto de I2) queda más ancho que alto -> collage vertical (antes
        # arriba, después abajo, apilados): se parte por la mitad de la
        # altura, no del ancho.
        self.assertEqual(combinada.size, (40, 64))
        mitad = combinada.size[1] // 2
        antes = np.asarray(combinada.crop((0, 0, combinada.size[0], mitad)))
        despues = np.asarray(combinada.crop((0, mitad, combinada.size[0], combinada.size[1])))
        blanco_antes = (antes > 200).all(axis=-1).mean()
        blanco_despues = (despues > 200).all(axis=-1).mean()
        self.assertGreater(blanco_antes, 0.05)
        self.assertAlmostEqual(blanco_antes, blanco_despues, delta=0.05)


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class CorrerTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.media = self._media()
        self.estado = self.media / '_review' / 'estado.json'
        self.entradas = [
            runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg'),       # -> ok
            runner.Entrada('inactivo', 'BF-017', 'products/RYL-CAP-086_0.jpg'),  # -> sin_marca
            runner.Entrada('inactivo', 'LA-037', 'products/RYL-CAP-067_0.jpg'),  # -> manual (override)
        ]
        self.overrides = {'LA-037': triage.MANUAL}

    _SIN_PASAR = object()  # sentinela: distingue "no pasado" (-> default) de overrides={}

    def _correr(self, detectar=None, bajar=None,
                overrides=_SIN_PASAR):
        if detectar is None:
            # ZA-486: detección inicial (encuentra la marca) + chequeo
            # posterior al relleno (I3b, ya no la ve -> 'ok'). BF-017:
            # detección inicial, sin marca -> 'sin_marca'. LA-037 es manual
            # por override: nunca llama a detectar.
            detectar = _detectar_secuencia([
                ([(10, 10, 30, 20)], [], [], {}),
                ([], [], [], {}),
                ([], [], [], {}),
            ])
        if overrides is self._SIN_PASAR:
            overrides = self.overrides
        # v5+v6: runner.correr() no expone un parámetro `silueta` (a diferencia
        # de runner.procesar) -sin este parche, la caja chica de ZA-486 en la
        # imagen de prueba (60x40) cae en el letrero grande por área relativa
        # e instanciaría producto.Silueta() REAL (regla dura: nunca cargar
        # rembg/u2net en un test).
        from unittest.mock import patch
        from catalog.image_cleanup import producto
        with patch.object(producto, 'Silueta', _SiluetaFalsa):
            return self.runner.correr(
                self.entradas, media_root=self.media, detectar=detectar,
                estado_path=self.estado, overrides=overrides,
                bajar=bajar or (lambda url: _jpeg()), log=lambda m: None)

    def test_resumen_cuenta_por_resultado_y_motivo(self):
        res = self._correr()
        self.assertEqual(
            (res['ok'], res['sin_marca'], res['manual'], res['descartada'],
             res['error'], res['sin_procesar']),
            (1, 1, 1, 0, 0, 0))
        self.assertEqual(res['motivos'], {'override': 1})

    def _correr_contando_siluetas(self, entradas, detectar):
        """Corre con un doble de producto.Silueta que cuenta cuántas veces se
        construye (cada construcción real carga u2net en una sesión nueva)."""
        from unittest.mock import patch
        from catalog.image_cleanup import producto
        construidas = []

        class _SiluetaContada(_SiluetaFalsa):
            def __init__(self):
                construidas.append(self)

        with patch.object(producto, 'Silueta', _SiluetaContada):
            res = self.runner.correr(
                entradas, media_root=self.media, detectar=detectar,
                estado_path=self.estado, overrides={},
                bajar=lambda url: _jpeg(), log=lambda m: None)
        return res, len(construidas)

    def test_la_silueta_se_construye_una_sola_vez_por_corrida(self):
        # Una sesión de u2net por imagen agotaba la RAM de la laptop a las
        # ~35 imágenes: la corrida tiene que reusar una sola.
        entradas = [
            self.runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg'),
            self.runner.Entrada('pendiente', 'ZA-485', 'pending/11221.jpg'),
        ]
        detectar = _detectar_secuencia([
            ([(10, 10, 30, 20)], [], [], {}), ([], [], [], {}),
            ([(10, 10, 30, 20)], [], [], {}), ([], [], [], {}),
        ])
        res, construidas = self._correr_contando_siluetas(entradas, detectar)
        self.assertEqual(res['ok'], 2)
        self.assertEqual(construidas, 1)

    def test_sin_marcas_no_se_carga_la_silueta(self):
        entradas = [self.runner.Entrada('inactivo', 'BF-017', 'products/RYL-CAP-086_0.jpg')]
        detectar = _detectar_secuencia([([], [], [], {})])
        res, construidas = self._correr_contando_siluetas(entradas, detectar)
        self.assertEqual(res['sin_marca'], 1)
        self.assertEqual(construidas, 0)

    def test_reanudar_no_reprocesa_lo_terminado(self):
        self._correr()

        def no_llamar(imagen):
            raise AssertionError('no debería reprocesar')
        res = self._correr(detectar=no_llamar)
        self.assertEqual(res['ok'], 1)
        self.assertEqual(res['sin_marca'], 1)
        self.assertEqual(res['manual'], 1)

    def test_un_error_se_reintenta_en_la_siguiente_corrida(self):
        def bajar_caido(url):
            raise OSError('sin red')
        res = self._correr(bajar=bajar_caido)
        self.assertEqual(res['error'], 3)
        self.assertEqual(res['ok'], 0)
        res = self._correr()
        self.assertEqual((res['ok'], res['sin_marca'], res['manual'], res['error']), (1, 1, 1, 0))

    def test_cambiar_un_override_reprocesa_esa_entrada(self):
        self._correr()
        # LA-037 deja de estar en manual -> AUTO: se reprocesa (única entrada no
        # terminal-con-misma-clase), consumiendo el primer resultado de la nueva
        # secuencia de detectar por defecto (marca encontrada) -> pasa a ok.
        res = self._correr(overrides={})
        self.assertEqual((res['ok'], res['sin_marca'], res['manual']), (2, 1, 0))

    def test_review_viejo_se_borra_si_pasa_a_sin_marca(self):
        from unittest.mock import patch
        from catalog.image_cleanup import relleno
        self._correr()
        revisar = self.media / '_review' / 'pending' / '11222.jpg'
        self.assertTrue(revisar.exists())
        # Forzamos el reproceso (huella distinta) con un detectar que ya no ve marca.
        with patch.object(relleno, 'NEON_PAD', 20):
            self._correr(detectar=_detectar_sin_marca)
        self.assertFalse(revisar.exists())

    def test_cambio_de_huella_reprocesa(self):
        from unittest.mock import patch
        from catalog.image_cleanup import relleno
        self._correr()
        llamadas = []

        def detectar_contador(imagen):
            llamadas.append(1)
            return [], [], [], {}

        with patch.object(relleno, 'NEON_PAD', 20):
            self._correr(detectar=detectar_contador)
        self.assertEqual(len(llamadas), 2)  # las 2 entradas no-manual se reprocesan

    def test_borra_part_huerfanos_en_original_y_review_al_empezar(self):
        huerfano_original = self.media / '_original' / 'products' / '.x.jpg.part'
        huerfano_review = self.media / '_review' / 'pending' / '.y.jpg.part'
        huerfano_original.parent.mkdir(parents=True)
        huerfano_review.parent.mkdir(parents=True)
        huerfano_original.write_bytes(b'basura')
        huerfano_review.write_bytes(b'basura')
        self._correr()
        self.assertFalse(huerfano_original.exists())
        self.assertFalse(huerfano_review.exists())

    def test_el_estado_se_guarda_despues_de_cada_imagen(self):
        vistas = []

        def detectar_que_corta(imagen):
            vistas.append(1)
            # Llamada 1: detección inicial de ZA-486 (encuentra la marca).
            # Llamada 2: chequeo posterior al relleno de ZA-486 (I3b, ya no la
            # ve -> termina 'ok' y se guarda). Llamada 3: detección inicial de
            # BF-017, ahí se corta.
            if len(vistas) == 1:
                return [(10, 10, 30, 20)], [], [], {}
            if len(vistas) == 2:
                return [], [], [], {}
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self._correr(detectar=detectar_que_corta)
        estado = self.runner.cargar_estado(self.estado)
        self.assertEqual(estado['pending/11222.jpg']['resultado'], 'ok')
        self.assertNotIn('products/RYL-CAP-086_0.jpg', estado)

    def test_cambio_de_version_algoritmo_reprocesa(self):
        """M6: VERSION_ALGORITMO entra en la huella, igual que cualquier otra
        constante -si cambia, un `ok`/`sin_marca` viejo se reprocesa."""
        from unittest.mock import patch
        self._correr()
        llamadas = []

        def detectar_contador(imagen):
            llamadas.append(1)
            return [], [], [], {}

        with patch.object(self.runner, 'VERSION_ALGORITMO', self.runner.VERSION_ALGORITMO + 1):
            self._correr(detectar=detectar_contador)
        self.assertEqual(len(llamadas), 2)  # las 2 entradas no-manual se reprocesan


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class RutasParaSubirTests(SimpleTestCase):
    """I1b: qué entradas de `estado` está bien que Task 9 suba a producción."""

    def setUp(self):
        from catalog.image_cleanup import runner
        self.runner = runner
        self.entradas = [
            runner.Entrada('pendiente', 'ZA-486', 'pending/11222.jpg'),
            runner.Entrada('inactivo', 'ZA-047', 'products/RYL-CAP-002_0.jpg'),
        ]
        self.huella_actual = runner._huella_parametros()

    def test_ok_con_huella_vieja_queda_afuera(self):
        estado = {'pending/11222.jpg': {
            'resultado': 'ok', 'huella': {**self.huella_actual, 'marca': 'OTRA'}}}
        rutas, excluidas = self.runner.rutas_para_subir(estado, self.entradas)
        self.assertEqual(rutas, [])
        self.assertEqual(excluidas['huella_vieja'], 1)

    def test_ok_fuera_del_manifiesto_queda_afuera(self):
        estado = {'pending/99999.jpg': {'resultado': 'ok', 'huella': self.huella_actual}}
        rutas, excluidas = self.runner.rutas_para_subir(estado, self.entradas)
        self.assertEqual(rutas, [])
        self.assertEqual(excluidas['fuera_del_manifiesto'], 1)

    def test_no_ok_no_cuenta_como_exclusion(self):
        estado = {'pending/11222.jpg': {'resultado': 'manual', 'huella': self.huella_actual}}
        rutas, excluidas = self.runner.rutas_para_subir(estado, self.entradas)
        self.assertEqual(rutas, [])
        self.assertEqual(excluidas, {'huella_vieja': 0, 'fuera_del_manifiesto': 0})

    def test_entradas_validas_entran_ordenadas(self):
        estado = {
            'products/RYL-CAP-002_0.jpg': {'resultado': 'ok', 'huella': self.huella_actual},
            'pending/11222.jpg': {'resultado': 'ok', 'huella': self.huella_actual},
        }
        rutas, excluidas = self.runner.rutas_para_subir(estado, self.entradas)
        self.assertEqual(rutas, ['pending/11222.jpg', 'products/RYL-CAP-002_0.jpg'])
        self.assertEqual(excluidas, {'huella_vieja': 0, 'fuera_del_manifiesto': 0})


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class HojasDeContactoTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        from PIL import Image
        from catalog.image_cleanup import contact_sheet
        self.cs = contact_sheet
        self.dir = self._media()
        self.img = self.dir / 'a.jpg'
        Image.new('RGB', (80, 50), (0, 90, 0)).save(self.img)

    def test_parte_en_hojas_de_24(self):
        hojas = self.cs.hojas_de_contacto([(f'ZA-{i}', self.img) for i in range(30)], celda=100)
        self.assertEqual(len(hojas), 2)
        self.assertEqual(hojas[0].size, (600, 400))   # 24 = 6 columnas x 4 filas
        self.assertEqual(hojas[1].size, (600, 100))   # 6 restantes = 1 fila

    def test_una_imagen_que_falta_no_rompe_la_hoja(self):
        hojas = self.cs.hojas_de_contacto([('ZA-1', self.dir / 'no-existe.jpg')], celda=100)
        self.assertEqual(len(hojas), 1)

    def test_sin_items_no_hay_hojas(self):
        self.assertEqual(self.cs.hojas_de_contacto([]), [])

    def test_una_excepcion_que_no_es_oserror_no_rompe_la_hoja(self):
        from unittest.mock import patch
        with patch.object(self.cs.Image, 'open', side_effect=ValueError('boom')):
            hojas = self.cs.hojas_de_contacto([('ZA-1', self.img)], celda=100)
        self.assertEqual(len(hojas), 1)

    def test_acepta_una_pil_image_directamente(self):
        from PIL import Image
        collage = Image.new('RGB', (40, 20), (5, 5, 5))
        hojas = self.cs.hojas_de_contacto([('ZA-1', collage)], celda=100)
        self.assertEqual(len(hojas), 1)


@skipIf(SIN_NUMPY, MOTIVO_SKIP)
class CommandTests(_MediaTemporal, SimpleTestCase):

    def setUp(self):
        self.media = self._media()
        ajuste = self.settings(MEDIA_ROOT=str(self.media))
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.manifiesto = self.media / 'manifiesto.txt'
        self.manifiesto.write_text(
            'pendiente|ZA-486|pending/11222.jpg\n'
            'inactivo|BF-017|products/RYL-CAP-086_0.jpg\n'
            'inactivo|LA-037|products/RYL-CAP-067_0.jpg\n',
            encoding='utf-8',
        )
        self.overrides = self.media / 'overrides.json'
        self.overrides.write_text(json.dumps({'LA-037': 'manual'}), encoding='utf-8')

    def _call(self, *args):
        from io import StringIO
        from unittest.mock import patch
        from django.core.management import call_command

        class DetectorFalso:
            def __init__(self):
                self._contador = 0

            def detectar(self, imagen):
                self._contador += 1
                # 1ra llamada: detección inicial de ZA-486 (marca). 2da: chequeo
                # posterior al relleno de ZA-486 (I3b, ya no la ve -> 'ok').
                # 3ra: detección inicial de BF-017 (sin marca -> 'sin_marca').
                return (([(10, 10, 30, 20)], [], [], {}) if self._contador == 1
                        else ([], [], [], {}))

        out = StringIO()
        # v5+v6: el management command (que este test no puede tocar) construye
        # runner.correr() sin `silueta` -la caja chica de ZA-486 en la
        # imagen de prueba (60x40) cae en el letrero grande por área
        # relativa e instanciaría producto.Silueta() REAL sin este parche
        # (regla dura: nunca cargar rembg/u2net en un test).
        with patch('catalog.image_cleanup.deteccion.Detector', DetectorFalso), \
             patch('catalog.image_cleanup.producto.Silueta', _SiluetaFalsa), \
             patch('catalog.image_cleanup.runner.bajar_http', lambda url, timeout=60: _jpeg()):
            call_command('clean_supplier_scene', '--manifiesto', str(self.manifiesto), *args, stdout=out)
        return out.getvalue()

    def test_corrida_completa_con_resumen_y_hojas(self):
        salida = self._call('--overrides', str(self.overrides))
        self.assertIn('ok: 1', salida)
        self.assertIn('sin_marca: 1', salida)
        self.assertIn('manual: 1', salida)
        self.assertTrue((self.media / '_review' / 'pending' / '11222.jpg').exists())
        self.assertTrue((self.media / '_review' / '_hojas' / 'ok_01.jpg').exists())
        self.assertTrue((self.media / '_review' / '_hojas' / 'revisar_01.jpg').exists())
        self.assertTrue((self.media / '_review' / '_hojas' / 'sin_marca_01.jpg').exists())

    def test_solo_procesa_los_pedidos(self):
        salida = self._call('--solo', 'ZA-486')
        self.assertIn('ok: 1', salida)
        self.assertFalse((self.media / '_review' / 'products').exists())

    def test_solo_con_un_nombre_que_no_esta_falla(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            self._call('--solo', 'ZA-999')

    def test_no_toca_la_base_de_datos(self):
        """SimpleTestCase prohíbe queries: si el command tocara la BD, este test fallaría."""
        self._call()
