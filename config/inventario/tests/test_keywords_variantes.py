"""El modelo base es la única fuente de las keywords y el nombre de sus variantes.

Antes, `crear_variante` copiaba las keywords del base una sola vez. Editar el base en
/panel/negocio/tipos/ dejaba las variantes con las viejas: «<kw nueva> aereo …» caía
en el base y el bot pedía la vía sin salida, porque su mensaje sugería justo ese texto.
"""
from decimal import Decimal

from django.test import TestCase

from catalog.models import TipoArticulo
from catalog.services import buscar_tipo_articulo
from inventario.models import PrecioVenta
from inventario.services.bot import faltantes_de_texto
from inventario.services.tipos import crear_variante
from negocio.forms import TipoArticuloForm


def _datos(tipo, **cambios):
    datos = {'nombre': tipo.nombre, 'keywords': tipo.keywords, 'costo': str(tipo.costo),
             'padre': tipo.padre_id or '', 'via': tipo.via or '',
             'usa_tallas': 'on' if tipo.usa_tallas else '', 'prefijo': tipo.prefijo or ''}
    datos.update(cambios)
    return {k: v for k, v in datos.items() if v != ''}


class KeywordsDelBaseTests(TestCase):
    def setUp(self):
        self.base = TipoArticulo.objects.create(
            nombre='Jordan 4', keywords='jordan 4', costo=Decimal('620'))
        self.aereo = crear_variante(self.base, 'aereo')
        self.maritimo = crear_variante(self.base, 'maritimo')

    def _editar_base(self, **cambios):
        form = TipoArticuloForm(_datos(self.base, **cambios), instance=self.base)
        valido = form.is_valid()
        if valido:
            form.save()
        self.aereo.refresh_from_db()
        self.maritimo.refresh_from_db()
        return form, valido

    def test_keyword_agregada_al_base_llega_a_las_variantes(self):
        _, valido = self._editar_base(keywords='jordan 4, j4 retro')
        self.assertTrue(valido)
        self.assertIn('j4 retro aereo', self.aereo.keywords_list)
        self.assertIn('j4 retro maritimo', self.maritimo.keywords_list)

    def test_texto_con_la_keyword_nueva_y_via_resuelve_a_la_variante(self):
        self._editar_base(keywords='jordan 4, j4 retro')
        texto = 'j4 retro aereo negro t27'
        tipo = buscar_tipo_articulo(texto)
        self.assertEqual(tipo, self.aereo)
        self.assertNotIn('via', [f['falta'] for f in faltantes_de_texto(texto, tipo)])

    def test_keyword_reemplazada_sale_de_las_variantes(self):
        self._editar_base(keywords='jordan cuatro')
        self.assertEqual(self.aereo.keywords_list, ['jordan cuatro aereo', 'jordan cuatro aéreo'])
        self.assertEqual(buscar_tipo_articulo('jordan cuatro aereo negro t27'), self.aereo)
        self.assertIsNone(buscar_tipo_articulo('jordan 4 aereo negro t27'))

    def test_la_sugerencia_del_bot_lleva_a_la_variante(self):
        """El mensaje de «falta vía» sugiere un texto que sí resuelve a una variante."""
        self._editar_base(keywords='jordan cuatro')
        texto = 'jordan cuatro negro t27'
        falta = faltantes_de_texto(texto, buscar_tipo_articulo(texto))
        self.assertEqual(falta[0]['falta'], 'via')
        self.assertIn('«jordan cuatro aereo …»', falta[0]['mensaje'])
        self.assertEqual(buscar_tipo_articulo('jordan cuatro aereo negro t27'), self.aereo)

    def test_keyword_del_base_que_choca_en_una_variante_se_rechaza(self):
        TipoArticulo.objects.create(nombre='Otro', keywords='j4 retro aereo', costo=Decimal('1'))
        form, valido = self._editar_base(keywords='jordan 4, j4 retro')
        self.assertFalse(valido)
        self.assertIn('j4 retro aereo', form.errors['keywords'][0])
        self.assertEqual(self.aereo.keywords_list, ['jordan 4 aereo', 'jordan 4 aéreo'])

    def test_keywords_repetidas_con_otras_mayusculas_no_se_duplican(self):
        # Caso real de prod: «Jordan 4» y «jordan 4» en el mismo base.
        self._editar_base(keywords='jordan 4, Jordan 4, JORDAN  4, j4')
        self.assertEqual(self.aereo.keywords_list,
                         ['jordan 4 aereo', 'jordan 4 aéreo', 'j4 aereo', 'j4 aéreo'])

    def test_guardar_el_base_sin_cambiar_keywords_no_toca_las_variantes(self):
        TipoArticulo.objects.filter(pk=self.aereo.pk).update(keywords='j4 especial aereo')
        _, valido = self._editar_base(costo='700')
        self.assertTrue(valido)
        self.assertEqual(self.aereo.keywords, 'j4 especial aereo')


class NombreDelBaseTests(TestCase):
    def setUp(self):
        self.base = TipoArticulo.objects.create(
            nombre='Jordan 4', keywords='jordan 4', costo=Decimal('620'))
        self.aereo = crear_variante(self.base, 'aereo')

    def _renombrar(self, nombre):
        form = TipoArticuloForm(_datos(self.base, nombre=nombre), instance=self.base)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.aereo.refresh_from_db()

    def test_renombrar_el_base_renombra_la_variante_automatica(self):
        self._renombrar('Jordan 4 Retro')
        self.assertEqual(self.aereo.nombre, 'Jordan 4 Retro A')

    def test_nombre_puesto_a_mano_se_respeta(self):
        TipoArticulo.objects.filter(pk=self.aereo.pk).update(nombre='J4 importado')
        self._renombrar('Jordan 4 Retro')
        self.assertEqual(self.aereo.nombre, 'J4 importado')


class VarianteDesdeTiposTests(TestCase):
    def setUp(self):
        self.base = TipoArticulo.objects.create(
            nombre='Jordan 4', keywords='jordan 4, j4', costo=Decimal('620'))

    def test_la_variante_toma_las_keywords_del_base(self):
        nueva = TipoArticulo(nombre='Jordan 4 A', keywords='', costo=Decimal('620'),
                             padre=self.base, via='aereo', usa_tallas=True, prefijo='JD4A')
        form = TipoArticuloForm(_datos(nueva, keywords='lo que sea'))
        self.assertTrue(form.is_valid(), form.errors)
        variante = form.save()
        self.assertEqual(variante.keywords_list,
                         ['jordan 4 aereo', 'jordan 4 aéreo', 'j4 aereo', 'j4 aéreo'])

    def test_keywords_vacias_valen_en_una_variante(self):
        nueva = TipoArticulo(nombre='Jordan 4 M', keywords='', costo=Decimal('500'),
                             padre=self.base, via='maritimo', usa_tallas=True, prefijo='JD4M')
        form = TipoArticuloForm(_datos(nueva))
        self.assertTrue(form.is_valid(), form.errors)

    def test_un_tipo_suelto_sigue_exigiendo_keywords(self):
        suelto = TipoArticulo(nombre='Gorra', keywords='', costo=Decimal('100'))
        form = TipoArticuloForm(_datos(suelto))
        self.assertFalse(form.is_valid())
        self.assertIn('keywords', form.errors)


class PreciosAlVolverseVarianteTests(TestCase):
    """Los precios de venta viven en el modelo base: el escáner y las descargas solo leen
    ahí. Un tipo con precios propios que se vuelve variante los dejaba invisibles."""

    def setUp(self):
        self.base = TipoArticulo.objects.create(
            nombre='Jordan 4', keywords='jordan 4', costo=Decimal('620'))
        self.suelto = TipoArticulo.objects.create(
            nombre='Jordan 4 A', keywords='jordan 4 aereo', costo=Decimal('620'))

    def _volver_variante(self):
        return TipoArticuloForm(
            _datos(self.suelto, padre=self.base.pk, via='aereo', usa_tallas='on',
                   prefijo='JD4A'),
            instance=self.suelto)

    def test_con_precio_propio_no_puede_volverse_variante(self):
        PrecioVenta.objects.create(tipo=self.suelto, nombre='Mayoreo', precio=Decimal('999'))
        form = self._volver_variante()
        self.assertFalse(form.is_valid())
        self.assertIn('precio', form.errors['padre'][0].lower())

    def test_sin_precios_propios_si_puede(self):
        self.assertTrue(self._volver_variante().is_valid())
