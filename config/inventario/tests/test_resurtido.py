"""Resurtido de tenis: tiempo de llegada por vía, sugerencias, pantalla y PDF del pedido."""
from django.test import TestCase

from inventario.forms import TarifaFleteForm
from inventario.models import TarifaFlete


class SemanasLlegadaTests(TestCase):
    def test_valores_iniciales_por_via(self):
        t = {x.via: x.semanas_llegada for x in TarifaFlete.objects.all()}
        self.assertEqual(t, {'aereo': 2, 'maritimo': 8, 'nacional': 1})

    def test_form_edita_semanas(self):
        tarifa = TarifaFlete.objects.get(via='aereo')
        form = TarifaFleteForm(
            {'monto_por_par': '280', 'semanas_llegada': '3'}, instance=tarifa)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        tarifa.refresh_from_db()
        self.assertEqual(tarifa.semanas_llegada, 3)

    def test_form_sin_semanas_conserva_las_actuales(self):
        # Los formularios viejos (y sus tests) solo mandan el monto.
        tarifa = TarifaFlete.objects.get(via='maritimo')
        form = TarifaFleteForm({'monto_por_par': '190'}, instance=tarifa)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        tarifa.refresh_from_db()
        self.assertEqual(tarifa.semanas_llegada, 8)

    def test_catalogos_muestra_el_campo(self):
        from django.contrib.auth import get_user_model
        staff = get_user_model().objects.create_user('st', password='x', is_staff=True)
        self.client.force_login(staff)
        r = self.client.get('/panel/inventario/catalogos/?tab=fletes')
        self.assertContains(r, 'name="semanas_llegada"')


# ── Sugerencias ──────────────────────────────────────────────────────────────
from datetime import datetime, timedelta, timezone as dt_tz  # noqa: E402
from decimal import Decimal  # noqa: E402

from catalog.models import TipoArticulo  # noqa: E402
from inventario.models import Lote, Par  # noqa: E402
from inventario.services.lotes import cancelar_lote  # noqa: E402
from inventario.services.resurtido import sugerencias, ultimo_precio  # noqa: E402
from inventario.services.tipos import crear_variante  # noqa: E402
from inventario.tests.test_lotes import LotesBase  # noqa: E402

AHORA = datetime(2026, 12, 21, 18, 0, tzinfo=dt_tz.utc)


def hace(semanas, dias=0):
    return AHORA - timedelta(weeks=semanas, days=dias)


class SugerenciasBase(LotesBase):
    def lote(self, *, creado, via='aereo', tipo=None, talla=None, cantidad=2,
             precio='360', origen='manual'):
        tipo = tipo or (self.var_a if via == 'aereo' else self.var_m)
        lote = self.crear(via=via, origen=origen, lineas=[
            self.linea(tipo=tipo, talla=talla, cantidad=cantidad, precio=precio)])
        Lote.objects.filter(pk=lote.pk).update(creado_at=creado)
        lote.refresh_from_db()
        return lote

    def vender(self, lote, n, cuando):
        """Recibe y vende `n` pares del lote, con `vendido_at` = cuando."""
        pares = list(lote.pares.filter(estado='por_recibir')[:n])
        for p in pares:
            p.transicionar('en_stock', usuario=self.user, origen='escaner')
            p.transicionar('vendido', usuario=self.user, origen='escaner')
        Par.objects.filter(pk__in=[p.pk for p in pares]).update(vendido_at=cuando)

    def recibir(self, lote, n):
        for p in list(lote.pares.filter(estado='por_recibir')[:n]):
            p.transicionar('en_stock', usuario=self.user, origen='escaner')

    def fila(self, via, talla, color=None, base=None):
        base = base or self.base
        color = color or self.color
        for m in sugerencias(via, ahora=AHORA):
            if m.base.pk != base.pk:
                continue
            for f in m.filas:
                if f.color.pk == color.pk and f.talla.pk == talla.pk:
                    return f
        return None


class SugerenciasTests(SugerenciasBase):
    def test_sugerido_es_el_mayor_de_vendidos_y_ritmo(self):
        lote = self.lote(creado=hace(4), cantidad=3)
        self.vender(lote, 3, hace(1))
        f = self.fila('aereo', self.t26)
        self.assertEqual(f.vendidos, 3)
        # ritmo = 3 vendidos / 4 semanas de historia; cobertura aéreo 2 + 1 = 3 → ceil(2.25) = 3
        self.assertEqual(f.por_ritmo, 3)
        self.assertEqual(f.sugerido, 3)

    def test_ritmo_gana_cuando_supera_a_vendidos(self):
        # 8 vendidos repartidos en 8 semanas, pero el último lote (hace 1 semana) no trae ventas
        viejo = self.lote(creado=hace(10), cantidad=8)
        self.vender(viejo, 8, hace(3))
        self.lote(creado=hace(1), cantidad=1)  # 1 por recibir, desde aquí cuentan los vendidos
        f = self.fila('aereo', self.t26)
        self.assertEqual(f.vendidos, 0)
        # ritmo 1/sem × 3 sem = 3, menos 1 en camino = 2
        self.assertEqual(f.por_ritmo, 2)
        self.assertEqual(f.sugerido, 2)

    def test_por_ritmo_resta_stock_y_en_camino(self):
        lote = self.lote(creado=hace(10), cantidad=10)
        self.vender(lote, 8, hace(2))
        self.recibir(lote, 1)  # 1 en stock, 1 por recibir
        f = self.fila('aereo', self.t26)
        self.assertEqual((f.en_stock, f.por_recibir), (1, 1))
        self.assertEqual(f.por_ritmo, 1)  # ceil(1 × 3) − 2

    def test_aereo_y_maritimo_se_suman(self):
        la = self.lote(creado=hace(6), cantidad=2)
        lm = self.lote(creado=hace(5), via='maritimo', cantidad=2, precio='300')
        self.vender(la, 2, hace(1))
        self.vender(lm, 1, hace(1))
        for via in ('aereo', 'maritimo'):
            f = self.fila(via, self.t26)
            self.assertEqual(f.vendidos, 3, via)
            self.assertEqual(f.por_recibir, 1, via)

    def test_nacional_va_aparte(self):
        var_n = crear_variante(self.base, 'nacional', costo=Decimal('400'))
        ln = self.lote(creado=hace(3), via='nacional', tipo=var_n, cantidad=2, precio='350')
        self.vender(ln, 2, hace(1))
        self.assertIsNone(self.fila('aereo', self.t26))
        self.assertEqual(self.fila('nacional', self.t26).vendidos, 2)

    def test_ultimo_resurtido_es_por_fila(self):
        l26 = self.lote(creado=hace(6), cantidad=3)
        self.vender(l26, 3, hace(2))
        self.lote(creado=hace(1), talla=self.t27, cantidad=2)  # solo talla 27
        self.assertEqual(self.fila('aereo', self.t26).vendidos, 3)

    def test_tope_de_8_semanas_en_vendidos(self):
        lote = self.lote(creado=hace(20), cantidad=2)
        self.vender(lote, 2, hace(12))
        self.assertIsNone(self.fila('aereo', self.t26))  # sin ventas recientes ni stock

    def test_lote_cancelado_no_cuenta(self):
        lote = self.lote(creado=hace(6), cantidad=3)
        self.vender(lote, 3, hace(2))
        cancelado = self.lote(creado=hace(1), cantidad=2)
        cancelar_lote(cancelado, usuario=self.user, motivo='no llegó')
        f = self.fila('aereo', self.t26)
        self.assertEqual(f.por_recibir, 0)
        self.assertEqual(f.vendidos, 3)  # el cancelado no reinicia el contador

    def test_historia_corta_divide_entre_semanas_reales(self):
        lote = self.lote(creado=hace(2), cantidad=4)
        self.vender(lote, 4, hace(0, dias=3))
        f = self.fila('aereo', self.t26)
        self.assertEqual(f.por_ritmo, 6)  # 4/2 = 2 por semana × 3 semanas

    def test_fila_sin_ventas_ni_stock_no_aparece(self):
        self.assertEqual(sugerencias('aereo', ahora=AHORA), [])

    def test_tipo_sin_tallas_no_aparece(self):
        gorra = TipoArticulo(nombre='Gorra NY', keywords='gorra ny', costo=Decimal('150'))
        gorra.full_clean()
        gorra.save()
        self.assertFalse(any(m.base.pk == gorra.pk for m in sugerencias('aereo', ahora=AHORA)))

    def test_filas_con_sugerido_primero(self):
        l26 = self.lote(creado=hace(10), cantidad=2)
        self.recibir(l26, 2)  # stock 2, sin ventas → sugerido 0
        l27 = self.lote(creado=hace(4), talla=self.t27, cantidad=2)
        self.vender(l27, 2, hace(1))
        [m] = sugerencias('aereo', ahora=AHORA)
        self.assertEqual([f.talla.pk for f in m.filas], [self.t27.pk, self.t26.pk])
        self.assertEqual(m.filas[1].sugerido, 0)

    def test_sin_tarifa_de_la_via(self):
        from inventario.models import TarifaFlete
        TarifaFlete.objects.filter(via='aereo').delete()
        with self.assertRaises(ValueError):
            sugerencias('aereo', ahora=AHORA)

    def test_color_quitado_del_modelo_no_se_sugiere(self):
        # El alta rechaza un color que ya no está en el modelo: sugerirlo tumbaría el lote.
        lote = self.lote(creado=hace(4), cantidad=3)
        self.vender(lote, 3, hace(1))
        self.base.colores.remove(self.color)
        self.assertIsNone(self.fila('aereo', self.t26))


class UltimoPrecioTests(SugerenciasBase):
    def test_ultimo_precio_de_la_misma_via(self):
        self.lote(creado=hace(6), precio='340')
        self.lote(creado=hace(2), precio='360')
        self.assertEqual(ultimo_precio(self.base, 'aereo'), (Decimal('360.00'), 'aereo'))

    def test_ultimo_precio_cae_a_la_otra_via_importada(self):
        self.lote(creado=hace(2), via='maritimo', precio='300')
        self.assertEqual(ultimo_precio(self.base, 'aereo'), (Decimal('300.00'), 'maritimo'))

    def test_nacional_no_toma_precios_importados(self):
        self.lote(creado=hace(2), precio='360')
        self.assertEqual(ultimo_precio(self.base, 'nacional'), (None, None))

    def test_sin_historial_de_precio(self):
        self.lote(creado=hace(2), origen='inicial', precio=None)
        self.assertEqual(ultimo_precio(self.base, 'aereo'), (None, None))

    def test_el_precio_viaja_en_la_sugerencia(self):
        lote = self.lote(creado=hace(3), via='maritimo', precio='300')
        self.vender(lote, 1, hace(1))
        [m] = sugerencias('aereo', ahora=AHORA)
        self.assertEqual((m.precio, m.precio_via), (Decimal('300.00'), 'maritimo'))


# ── Pantalla ─────────────────────────────────────────────────────────────────
import json  # noqa: E402

from django.urls import reverse  # noqa: E402

from inventario.tests.test_vistas_lotes import LotesVistaBase  # noqa: E402


class ResurtidoVistaTests(LotesVistaBase):
    def setUp(self):
        super().setUp()
        from inventario.models import TallaCalzado
        self.t26 = TallaCalzado.objects.get(mx_cm=Decimal('26'))
        self.url = reverse('inventario:resurtido')

    def lote_vendido(self, via='aereo', precio='360', vendidos=1):
        from inventario.services.lotes import crear_lote
        tipo = self.base.variante(via) or crear_variante(self.base, via, costo=Decimal('540'))
        lote = crear_lote(via=via, origen='manual', usuario=self.staff, referencia='L', lineas=[{
            'tipo': tipo, 'color': self.color, 'talla': self.t26, 'cantidad': 2,
            'precio_proveedor': Decimal(precio)}])
        for p in list(lote.pares.all()[:vendidos]):
            p.transicionar('en_stock', usuario=self.staff, origen='escaner')
            p.transicionar('vendido', usuario=self.staff, origen='escaner')
        return lote

    def post_lote(self, **kw):
        datos = {'via': 'maritimo', 'origen': 'manual', 'referencia': 'Resurtido',
                 'client_token': 'tok-1',
                 'lineas': [{'tipo_id': self.base.pk, 'color_id': self.color.pk,
                             'cantidades': {'26': 2}, 'precio_proveedor': '300'}]}
        datos.update(kw)
        return self.client.post(reverse('inventario:alta_manual'), json.dumps(datos),
                                content_type='application/json')

    def test_requiere_staff(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_muestra_fila_con_mx_eu_y_sugerido(self):
        self.lote_vendido()
        r = self.client.get(self.url + '?via=aereo')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Jordan 4')
        eu = format(self.t26.eu.normalize(), 'f')
        self.assertContains(r, f'<small>EU {eu}</small>')
        fila = r.context['modelos'][0].filas[0]
        self.assertContains(r, f'value="{fila.sugerido}"')
        self.assertContains(r, 'Resurtido aéreo')

    def test_card_como_stock_con_celda_editable_y_lo_que_hay(self):
        self.lote_vendido()
        r = self.client.get(self.url + '?via=aereo')
        self.assertContains(
            r, f'class="inv-lote-card res-modelo" data-modelo="{self.base.pk}"', count=1)
        self.assertContains(r, 'class="res-cant"', count=1)
        self.assertContains(r, 'max="500"', count=1)  # el tope del alta manual
        [t] = r.context['tablas']
        [celda] = t['filas'][0]['celdas']
        f = celda['f']
        self.assertContains(r, f'<i>hay {f.en_stock}</i>')
        self.assertContains(
            r, f'data-hay="{f.en_stock}" data-camino="{f.por_recibir}" '
               f'data-vendidos="{f.vendidos}" data-ritmo="{f.por_ritmo}"')
        self.assertEqual(t['total'], f.sugerido)

    def test_combinacion_sin_historia_no_es_editable(self):
        from inventario.models import Color, TallaCalzado
        from inventario.services.lotes import crear_lote
        self.lote_vendido()
        gris = Color.objects.create(nombre='Gris res')
        self.base.colores.add(gris)
        t27 = TallaCalzado.objects.get(mx_cm=Decimal('27'))
        crear_lote(via='aereo', origen='manual', usuario=self.staff, referencia='G', lineas=[{
            'tipo': self.base.variante('aereo'), 'color': gris, 'talla': t27, 'cantidad': 1,
            'precio_proveedor': Decimal('360')}])
        r = self.client.get(self.url + '?via=aereo')
        [t] = r.context['tablas']
        self.assertEqual([c['clave'] for c in t['columnas']], ['26', '27'])
        self.assertEqual([[bool(c['f']) for c in f['celdas']] for f in t['filas']],
                         [[False, True], [True, False]]
                         if t['filas'][0]['color'] == gris else [[True, False], [False, True]])
        self.assertContains(r, 'class="res-cant"', count=2)

    def test_buscador_y_chips_como_stock(self):
        self.lote_vendido()
        r = self.client.get(self.url + '?via=aereo')
        self.assertContains(r, 'id="res-buscar"')
        self.assertContains(r, 'class="inv-filtro-carril"', count=3)  # la vía es un selector
        self.assertContains(r, 'js/ryal_texto.js')
        self.assertContains(r, 'js/inventario_stock.js')
        self.assertContains(r, 'id="res-pdf"')
        self.assertContains(r, reverse('inventario:resurtido_pdf'))

    def test_precio_de_otra_via_lleva_leyenda(self):
        self.lote_vendido(via='maritimo', precio='300')
        r = self.client.get(self.url + '?via=aereo')
        self.assertContains(r, 'último precio: marítimo')
        self.assertContains(r, 'value="300.00"')

    def test_sin_tarifa_muestra_mensaje_no_500(self):
        from inventario.models import TarifaFlete
        TarifaFlete.objects.filter(via='aereo').delete()
        r = self.client.get(self.url + '?via=aereo')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'No hay tarifa de flete')

    def test_sin_sugerencias_muestra_vacio(self):
        r = self.client.get(self.url + '?via=aereo')
        self.assertContains(r, 'No hay nada que resurtir')

    def test_via_invalida_cae_a_aereo(self):
        r = self.client.get(self.url + '?via=xx')
        self.assertEqual(r.context['via'], 'aereo')

    def test_menu_tiene_resurtido(self):
        r = self.client.get(self.url)
        self.assertContains(r, f'href="{self.url}"')

    def test_payload_de_la_pantalla_crea_el_lote(self):
        r = self.post_lote()
        self.assertEqual(r.status_code, 200, r.content)
        lote = Lote.objects.get(pk=r.json()['lote_id'])
        self.assertEqual(lote.pares.filter(estado='por_recibir').count(), 2)
        self.assertEqual(lote.pares.first().tipo, self.base.variante('maritimo'))

    def test_mismo_client_token_no_duplica(self):
        self.post_lote()
        r = self.post_lote()
        self.assertTrue(r.json().get('duplicado'))
        self.assertEqual(Lote.objects.count(), 1)

    def test_sin_precio_no_crea_lote(self):
        r = self.post_lote(lineas=[{'tipo_id': self.base.pk, 'color_id': self.color.pk,
                                    'cantidades': {'26': 2}, 'precio_proveedor': None}])
        self.assertEqual(r.status_code, 400)
        self.assertIn('falta el precio', r.json()['error'])
        self.assertEqual(Lote.objects.count(), 0)


# ── PDF del pedido al proveedor ──────────────────────────────────────────────
from inventario.pedido_proveedor import pdf_pedido_proveedor  # noqa: E402


class PedidoProveedorTests(LotesVistaBase):
    def setUp(self):
        super().setUp()
        from inventario.models import TallaCalzado
        self.t26 = TallaCalzado.objects.get(mx_cm=Decimal('26'))
        self.t27 = TallaCalzado.objects.get(mx_cm=Decimal('27'))

    def lote(self, origen='manual', lineas=None):
        from inventario.services.lotes import crear_lote
        precio = None if origen == 'inicial' else Decimal('360')
        lineas = lineas or [
            {'tipo': self.var_a, 'color': self.color, 'talla': self.t26, 'cantidad': 2,
             'precio_proveedor': precio},
            {'tipo': self.var_a, 'color': self.color, 'talla': self.t27, 'cantidad': 1,
             'precio_proveedor': precio}]
        return crear_lote(via='aereo', origen=origen, lineas=lineas, usuario=self.staff,
                          referencia='Resurtido aéreo')

    def get(self, lote):
        return self.client.get(reverse('inventario:lote_pedido_proveedor', args=[lote.pk]))

    def test_pdf_con_tallas_mx_y_eu_y_totales(self):
        r = self.get(self.lote())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        eu26 = format(self.t26.eu.normalize(), 'f').encode()
        self.assertIn(b'MX 26', r.content)
        self.assertIn(b'EU ' + eu26, r.content)
        self.assertIn(b'MX 27', r.content)
        self.assertIn(b'Total: 3 pares', r.content)
        self.assertIn(b'Jordan 4', r.content)

    def test_pdf_sin_dinero(self):
        import re
        pdf = pdf_pedido_proveedor(self.lote())
        # Solo el texto dibujado: las imágenes (el logo) van en ASCII85 y pueden traer '$'.
        textos = re.findall(rb'\((.*?)\) Tj', pdf)
        self.assertTrue(textos)
        self.assertFalse([t for t in textos if b'$' in t or b'360' in t], textos)

    def test_pdf_sin_la_marca(self):
        import re
        from inventario.reportes_stock import ORO, ORO_OSCURO
        pdf = pdf_pedido_proveedor(self.lote())
        textos = b' '.join(re.findall(rb'\((.*?)\) Tj', pdf)).lower()
        self.assertIn(b'pedido', textos)
        self.assertIn('Resurtido aéreo'.encode('latin-1').lower().replace(b'\xe9', b'\\351'), textos)
        self.assertNotIn(b'ryal', textos)
        self.assertNotIn(b'sneackers', textos)
        self.assertNotIn(b'/Subtype /Image', pdf)  # sin fotos, la única imagen sería el logo
        for color in (ORO, ORO_OSCURO):
            rgb = ' '.join(f'{x:.6f}'.rstrip('0').lstrip('0') for x in color.rgb()).encode()
            self.assertNotIn(rgb + b' rg', pdf)

    def test_anulados_no_salen(self):
        lote = self.lote()
        par = lote.pares.filter(talla=self.t26).first()
        par.transicionar('anulado', usuario=self.staff, origen='edicion')
        pdf = pdf_pedido_proveedor(lote)
        self.assertIn(b'Total: 2 pares', pdf)

    def test_talla_sin_eu(self):
        from inventario.models import TallaCalzado
        TallaCalzado.objects.filter(pk=self.t27.pk).update(eu=None)
        pdf = pdf_pedido_proveedor(self.lote())
        self.assertIn(b'MX 27 \\267 EU \\227', pdf)  # "MX 27 · EU —" en WinAnsi
        self.assertIn(b'Total: 3 pares', pdf)

    def test_lote_inicial_y_cancelado_tambien(self):
        from inventario.services.lotes import cancelar_lote
        self.assertEqual(self.get(self.lote(origen='inicial')).status_code, 200)
        cancelado = self.lote()
        cancelar_lote(cancelado, usuario=self.staff, motivo='no llegó')
        self.assertEqual(self.get(cancelado).status_code, 200)

    def test_requiere_staff(self):
        lote = self.lote()
        self.client.logout()
        self.assertEqual(self.get(lote).status_code, 302)

    def test_detalle_del_lote_tiene_el_boton(self):
        lote = self.lote()
        r = self.client.get(reverse('inventario:lote_detalle', args=[lote.pk]))
        self.assertContains(r, reverse('inventario:lote_pedido_proveedor', args=[lote.pk]))


class PedidoBorradorTests(LotesVistaBase):
    """El PDF desde Resurtido: es el borrador, va antes que el lote."""

    def post(self, lineas=None, **kw):
        datos = {'referencia': 'Pedido enero', 'lineas': lineas if lineas is not None else [
            {'tipo_id': str(self.base.pk), 'color_id': str(self.color.pk),
             'cantidades': {'26': 2, '27': 3}}]}
        datos.update(kw)
        return self.client.post(reverse('inventario:resurtido_pdf'), {'datos': json.dumps(datos)})

    def test_pdf_sin_crear_lote_ni_variantes(self):
        variantes = TipoArticulo.objects.count()
        r = self.post()
        self.assertEqual(r.status_code, 200, r.content[:200])
        self.assertEqual(r['Content-Type'], 'application/pdf')
        for texto in (b'Jordan 4', b'MX 26', b'MX 27', b'Total: 5 pares', b'Pedido enero'):
            self.assertIn(texto, r.content)
        self.assertEqual((Lote.objects.count(), Par.objects.count()), (0, 0))
        self.assertEqual(TipoArticulo.objects.count(), variantes)

    def test_sin_cantidades_explica(self):
        r = self.post(lineas=[])
        self.assertEqual(r.status_code, 400)
        self.assertIn('nada que pedir', r.content.decode())

    def test_datos_invalidos_no_son_500(self):
        linea = {'tipo_id': self.base.pk, 'color_id': self.color.pk}
        for lineas in ('x', [1], [{}], [{**linea, 'cantidades': {'99': 1}}],
                       [{**linea, 'cantidades': {'26': -1}}], [{**linea, 'cantidades': {'26': 501}}],
                       [{**linea, 'cantidades': {'26': '2'}}],
                       [{**linea, 'tipo_id': 999999, 'cantidades': {'26': 1}}]):
            self.assertEqual(self.post(lineas=lineas).status_code, 400, lineas)
        for crudo in ('', 'no json', '[]'):
            r = self.client.post(reverse('inventario:resurtido_pdf'), {'datos': crudo})
            self.assertEqual(r.status_code, 400, crudo)

    def test_solo_staff_y_solo_post(self):
        self.assertEqual(self.client.get(reverse('inventario:resurtido_pdf')).status_code, 405)
        self.client.logout()
        self.assertEqual(self.post().status_code, 302)


class BorradoresTests(LotesVistaBase):
    """Guardar el pedido es opcional; se reabre con lo guardado y al final se vuelve lote."""

    def linea(self, cantidades=None, precio='360', **kw):
        return {'tipo_id': str(self.base.pk), 'color_id': str(self.color.pk),
                'cantidades': cantidades or {'26': 2, '27': 3}, 'precio_proveedor': precio, **kw}

    def guardar(self, **kw):
        datos = {'via': 'aereo', 'referencia': 'Enero', 'flete_por_par': '250',
                 'lineas': [self.linea()]}
        datos.update(kw)
        return self.client.post(reverse('inventario:borrador_guardar'), json.dumps(datos),
                                content_type='application/json')

    def borrador(self, **kw):
        from inventario.models import BorradorPedido
        r = self.guardar(**kw)
        self.assertEqual(r.status_code, 200, r.content)
        return BorradorPedido.objects.get(pk=r.json()['id'])

    def abrir(self, b):
        return self.client.get(reverse('inventario:resurtido'), {'borrador': b.pk})

    def alta(self, b, **kw):
        return self.post_alta(borrador_id=b.pk, lineas=[self.linea()], **kw)

    def test_guardar_no_crea_lote_y_se_lista(self):
        b = self.borrador()
        self.assertEqual((b.total_pares, Lote.objects.count(), Par.objects.count()), (5, 0, 0))
        r = self.client.get(reverse('inventario:resurtido'))
        self.assertContains(r, f'?borrador={b.pk}')
        self.assertContains(r, '5 pares')

    def test_descargar_pdf_no_guarda_borrador(self):
        from inventario.models import BorradorPedido
        r = self.client.post(reverse('inventario:resurtido_pdf'), {'datos': json.dumps(
            {'referencia': 'x', 'lineas': [self.linea()]})})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(BorradorPedido.objects.count(), 0)

    def test_reabrir_trae_cantidades_precio_y_flete_aunque_hoy_no_se_sugiera(self):
        r = self.abrir(self.borrador(lineas=[self.linea(precio='355.50')]))
        self.assertEqual(r.status_code, 200)
        [t] = r.context['tablas']
        self.assertEqual([c['f'].pedir for c in t['filas'][0]['celdas']], [2, 3])
        self.assertContains(r, 'value="355.50"')
        self.assertContains(r, 'value="250"')
        self.assertContains(r, 'Guardar cambios')

    def test_reabrir_pone_en_cero_lo_que_no_se_pidio_y_conserva_la_sugerencia(self):
        from inventario.models import TallaCalzado
        from inventario.services.lotes import crear_lote
        t26 = TallaCalzado.objects.get(mx_cm=Decimal('26'))
        lote = crear_lote(via='aereo', origen='manual', usuario=self.staff, referencia='L', lineas=[{
            'tipo': self.var_a, 'color': self.color, 'talla': t26, 'cantidad': 1,
            'precio_proveedor': Decimal('360')}])
        par = lote.pares.get()
        par.transicionar('en_stock', usuario=self.staff, origen='escaner')
        par.transicionar('vendido', usuario=self.staff, origen='escaner')
        r = self.abrir(self.borrador(lineas=[self.linea({'27': 4})]))
        [t] = r.context['tablas']
        c26, c27 = [c['f'] for c in t['filas'][0]['celdas']]
        self.assertEqual((c26.pedir, c27.pedir, t['total']), (0, 4, 4))
        self.assertGreater(c26.sugerido, 0)

    def test_guardar_cambios_actualiza_el_mismo(self):
        from inventario.models import BorradorPedido
        b = self.borrador()
        b2 = self.borrador(borrador_id=str(b.pk), lineas=[self.linea({'26': 1})])
        self.assertEqual((b2.pk, b2.total_pares, BorradorPedido.objects.count()), (b.pk, 1, 1))

    def test_varios_borradores_con_nombres_distintos(self):
        from inventario.models import BorradorPedido
        largo = 'x' * 80
        bs = [self.borrador() for _ in range(3)] + [self.borrador(referencia=largo) for _ in range(2)]
        self.assertEqual([b.referencia for b in bs],
                         ['Enero', 'Enero (2)', 'Enero (3)', largo, 'x' * 76 + ' (2)'])
        r = self.client.get(reverse('inventario:resurtido'))
        self.assertEqual(r.context['borradores'].count(), 5)
        # Guardar cambios no renombra, y cerrar uno deja abiertos los demás.
        self.assertEqual(self.borrador(borrador_id=bs[0].pk).referencia, 'Enero')
        self.alta(bs[1])
        self.assertEqual(BorradorPedido.objects.filter(lote__isnull=True).count(), 4)

    def test_guardar_como_nuevo_solo_dentro_de_un_borrador(self):
        self.assertContains(self.abrir(self.borrador()), 'id="res-guardar-nuevo"')
        self.assertNotContains(self.client.get(reverse('inventario:resurtido')), 'res-guardar-nuevo"')

    def test_sin_precio_se_puede_guardar(self):
        self.assertEqual(self.abrir(self.borrador(lineas=[self.linea(precio=None)])).status_code, 200)

    def test_crear_el_lote_cierra_el_borrador_y_no_se_repite(self):
        b = self.borrador()
        r = self.alta(b)
        self.assertEqual(r.status_code, 200, r.content)
        b.refresh_from_db()
        self.assertEqual(b.lote_id, r.json()['lote_id'])
        r = self.alta(b)
        self.assertEqual(r.status_code, 400)
        self.assertIn(f'lote #{b.lote_id}', r.json()['error'])
        self.assertEqual(Lote.objects.count(), 1)
        self.assertRedirects(self.abrir(b), reverse('inventario:lote_detalle', args=[b.lote_id]))
        self.assertEqual(self.guardar(borrador_id=b.pk).status_code, 400)

    def test_si_el_lote_falla_el_borrador_sigue_abierto(self):
        b = self.borrador()
        r = self.post_alta(borrador_id=b.pk, lineas=[self.linea(precio=None)])
        self.assertEqual(r.status_code, 400)
        b.refresh_from_db()
        self.assertIsNone(b.lote_id)

    def test_borrador_no_cuenta_como_en_camino(self):
        self.borrador()
        self.assertEqual(sugerencias('aereo'), [])

    def test_pdf_del_borrador_guardado(self):
        r = self.client.get(reverse('inventario:borrador_pdf', args=[self.borrador().pk]))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertIn(b'Total: 5 pares', r.content)
        self.assertNotIn(b'360', b''.join(__import__('re').findall(rb'\((.*?)\) Tj', r.content)))

    def test_borrar_solo_los_abiertos(self):
        from inventario.models import BorradorPedido
        b, c = self.borrador(), self.borrador(referencia='Otro')
        self.alta(c)
        for x in (b, c):
            url = reverse('inventario:borrador_borrar', args=[x.pk])
            self.assertEqual(self.client.get(url).status_code, 405)
            self.client.post(url)
        self.assertEqual(list(BorradorPedido.objects.values_list('pk', flat=True)), [c.pk])

    def test_color_borrado_avisa_y_no_truena(self):
        from inventario.models import Color
        gris = Color.objects.create(nombre='gris b')
        b = self.borrador(lineas=[self.linea(), self.linea({'26': 1}, color_id=str(gris.pk))])
        gris.delete()
        r = self.abrir(b)
        self.assertEqual((r.status_code, r.context['perdidos']), (200, 1))
        self.assertEqual(self.client.get(
            reverse('inventario:borrador_pdf', args=[b.pk])).status_code, 400)

    def test_entradas_invalidas(self):
        for kw in ({'via': 'x'}, {'lineas': []}, {'lineas': [self.linea({'26': 501})]},
                   {'flete_por_par': 'abc'}, {'borrador_id': 'abc'},
                   {'lineas': [self.linea(tipo_id=self.var_a.pk)]}):
            self.assertEqual(self.guardar(**kw).status_code, 400, kw)
        for malo in ('abc', '999999'):
            r = self.client.get(reverse('inventario:resurtido'), {'borrador': malo})
            self.assertEqual(r.status_code, 404)

    def test_solo_staff(self):
        b = self.borrador()
        self.client.logout()
        self.assertEqual(self.guardar().status_code, 302)
        self.assertEqual(self.client.get(
            reverse('inventario:borrador_pdf', args=[b.pk])).status_code, 302)
