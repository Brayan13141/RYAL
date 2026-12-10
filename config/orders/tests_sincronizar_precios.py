"""Sincronizar precios de un pedido contra la cotización de hoy de Modaverse."""
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase

from catalog.modaverse_api import CotizacionFallida
from catalog.models import Category, Product, VolumeTier
from orders.models import Order, OrderItem, OrderItemChange, SupplierOrder, SupplierOrderItem
from orders.sincronizar_precios import (
    SincronizacionRechazada, aplicar, precio_desde_costo, proponer,
)

URL = 'https://www.modaverse.vip/#/proinfo/{}'


def _api_producto(pid, specs=None):
    return {'productId': pid, 'productName': pid, 'productSpecificationsList': specs or []}


class SincronizarPreciosTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.bolsos = Category.objects.create(name='Bolsos', slug='bolsos', profit_margin=100)
        cls.carteras = Category.objects.create(
            name='Carteras', slug='carteras', parent=cls.bolsos, profit_margin=200)
        cls.lv = Product.objects.create(
            sku='LV1', name='M24861', category=cls.bolsos, base_price=Decimal('1060'),
            modaverse_price=Decimal('1060'), supplier_url=URL.format('PA'))
        cls.coach = Product.objects.create(
            sku='CC1', name='CC-047', category=cls.bolsos, base_price=Decimal('980'),
            modaverse_price=Decimal('980'), supplier_url=URL.format('PB'))
        cls.cartera = Product.objects.create(
            sku='QB1', name='QBKB-012', category=cls.carteras, base_price=Decimal('290'),
            modaverse_price=Decimal('290'), supplier_url=URL.format('PC'))
        cls.staff = User.objects.create_user('staff', password='x', is_staff=True)

    def setUp(self):
        self.order = Order.objects.create(customer_name='Ana', customer_phone='4451129186')
        self.i1 = self._renglon(self.lv, Decimal('1060'), Decimal('1160'))
        self.i2 = self._renglon(self.coach, Decimal('980'), Decimal('1080'))
        self.client_mv = MagicMock()
        patcher = patch('orders.sincronizar_precios.new_session_client', return_value=self.client_mv)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('orders.sincronizar_precios.get_product',
                        side_effect=lambda pid, client=None: _api_producto(pid))
        self.get_product = patcher.start()
        self.addCleanup(patcher.stop)

    def _renglon(self, product, costo, precio, qty=1, variante=''):
        return OrderItem.objects.create(
            order=self.order, product=product, quantity=qty, price_snapshot=precio,
            cost_snapshot=costo, sku_snapshot=product.sku, name_snapshot=product.name,
            variant_snapshot=variante)

    def _cotizar(self, *precios):
        return patch('orders.sincronizar_precios.cotizar',
                     return_value=[Decimal(str(p)) for p in precios])

    def test_proponer_no_escribe(self):
        with self._cotizar(1084, 1003):
            prop = proponer(self.order)
        self.assertEqual([r.estado for r in prop.renglones], ['cambia', 'cambia'])
        self.assertEqual([r.costo_despues for r in prop.renglones], [Decimal('1084'), Decimal('1003')])
        self.assertEqual([r.precio_despues for r in prop.renglones], [Decimal('1184'), Decimal('1103')])
        self.assertEqual(prop.total_antes, Decimal('2240'))
        self.assertEqual(prop.total_despues, Decimal('2287'))
        self.i1.refresh_from_db()
        self.lv.refresh_from_db()
        self.assertEqual(self.i1.price_snapshot, Decimal('1160'))
        self.assertEqual(self.lv.base_price, Decimal('1060'))
        self.assertFalse(OrderItemChange.objects.exists())

    def test_aplicar_guarda_costo_precio_y_bitacora(self):
        with self._cotizar(1084, 1003):
            aplicar(self.order, self.staff)
        self.i1.refresh_from_db()
        self.i2.refresh_from_db()
        self.lv.refresh_from_db()
        self.assertEqual((self.i1.cost_snapshot, self.i1.price_snapshot), (Decimal('1084'), Decimal('1184')))
        self.assertEqual((self.i2.cost_snapshot, self.i2.price_snapshot), (Decimal('1003'), Decimal('1103')))
        self.assertEqual(self.lv.base_price, Decimal('1084'))
        cambios = OrderItemChange.objects.filter(order=self.order)
        self.assertEqual(cambios.count(), 2)
        self.assertTrue(all(c.accion == OrderItemChange.PRECIO for c in cambios))
        c = cambios.get(precio_antes=Decimal('1160'))
        self.assertEqual(c.precio_despues, Decimal('1184'))
        self.assertIn('1060', c.descripcion)
        self.assertIn('1084', c.descripcion)
        self.assertEqual(c.usuario, self.staff)

    def test_respeta_la_ganancia_de_la_raiz(self):
        self.i2.delete()
        self._renglon(self.cartera, Decimal('290'), Decimal('390'))
        with self._cotizar(1084, 297):
            prop = proponer(self.order)
        self.assertEqual(prop.renglones[1].precio_despues, Decimal('397'))

    def test_escalon_de_volumen(self):
        VolumeTier.objects.create(category=self.bolsos, min_qty=10, discount_amount=Decimal('30'))
        self.i2.delete()
        self.i1.quantity = 12
        self.i1.save()
        with self._cotizar(1084):
            prop = proponer(self.order)
        self.assertEqual(prop.renglones[0].precio_despues, Decimal('1154'))

    def test_precio_desde_costo_piso_en_el_costo(self):
        VolumeTier.objects.create(category=self.bolsos, min_qty=10, discount_amount=Decimal('150'))
        self.assertEqual(precio_desde_costo(self.lv, 12, Decimal('1084')), Decimal('1084'))
        self.assertEqual(precio_desde_costo(self.lv, 1, Decimal('1084')), Decimal('1184'))

    def test_carrito_lanzado_se_permite(self):
        so = SupplierOrder.objects.create(order=self.order, status='done')
        SupplierOrderItem.objects.create(supplier_order=so, order_item=self.i1, status='added')
        with self._cotizar(1084, 1003):
            aplicar(self.order, self.staff)
        self.i1.refresh_from_db()
        self.assertEqual(self.i1.price_snapshot, Decimal('1184'))

    def test_estado_no_editable(self):
        Order.objects.filter(pk=self.order.pk).update(status='in_preparation')
        self.order.refresh_from_db()
        with self._cotizar(1084, 1003), self.assertRaises(SincronizacionRechazada):
            aplicar(self.order, self.staff)
        self.i1.refresh_from_db()
        self.assertEqual(self.i1.price_snapshot, Decimal('1160'))

    def test_renglon_no_modaverse(self):
        yupoo = Product.objects.create(
            sku='Y1', name='Tenis Yupoo', category=self.bolsos, base_price=Decimal('500'),
            supplier_url='https://x.yupoo.com/albums/1')
        i3 = self._renglon(yupoo, Decimal('500'), Decimal('600'))
        i4 = OrderItem.objects.create(
            order=self.order, product=None, quantity=1, price_snapshot=Decimal('50'),
            cost_snapshot=Decimal('10'), sku_snapshot='X', name_snapshot='Borrado')
        with self._cotizar(1084, 1003) as cot:
            prop = aplicar(self.order, self.staff)
        self.assertEqual(len(cot.call_args.args[0]), 2)
        estados = {r.item.pk: r.estado for r in prop.renglones}
        self.assertEqual(estados[i3.pk], 'no_modaverse')
        self.assertEqual(estados[i4.pk], 'no_modaverse')
        i3.refresh_from_db()
        self.i1.refresh_from_db()
        self.assertEqual(i3.price_snapshot, Decimal('600'))
        self.assertEqual(self.i1.price_snapshot, Decimal('1184'))

    def test_cotizacion_fallida_no_guarda_nada(self):
        with patch('orders.sincronizar_precios.cotizar', side_effect=CotizacionFallida(1, 'x')), \
                self.assertRaises(SincronizacionRechazada) as ctx:
            aplicar(self.order, self.staff)
        self.assertIn('CC-047', str(ctx.exception))
        self.i1.refresh_from_db()
        self.assertEqual(self.i1.price_snapshot, Decimal('1160'))
        self.assertFalse(OrderItemChange.objects.exists())

    def test_producto_inexistente_en_modaverse(self):
        self.get_product.side_effect = lambda pid, client=None: None if pid == 'PB' else _api_producto(pid)
        with self._cotizar(1084, 1003), self.assertRaises(SincronizacionRechazada) as ctx:
            proponer(self.order)
        self.assertIn('CC-047', str(ctx.exception))

    def test_renglon_con_specs_no_toca_el_producto(self):
        spec_m = {'productSpecificationsId': 'S-M', 'specificationsName': '尺码',
                  'foreignLanguageName1': 'talla', 'foreignLanguageName2': 'M',
                  'specificationsValue': 'M', 'unitPrice': 0}
        self.get_product.side_effect = lambda pid, client=None: _api_producto(
            pid, [spec_m] if pid == 'PA' else [])
        self.i1.variant_snapshot = 'Talla M'
        self.i1.save()
        with self._cotizar(1100, 1003) as cot:
            aplicar(self.order, self.staff)
        self.assertEqual(cot.call_args.args[0][0], ('PA', ['S-M']))
        self.i1.refresh_from_db()
        self.lv.refresh_from_db()
        self.assertEqual(self.i1.cost_snapshot, Decimal('1100'))
        self.assertEqual(self.lv.base_price, Decimal('1060'))

    def test_tope_del_cupon(self):
        Order.objects.filter(pk=self.order.pk).update(descuento_aplicado=Decimal('2200'))
        self.order.refresh_from_db()
        with self._cotizar(1000, 900):
            aplicar(self.order, self.staff)
        self.order.refresh_from_db()
        self.assertEqual(self.order.descuento_aplicado, Decimal('2100'))

    def test_estado_cambia_entre_vista_y_aplicar(self):
        import orders.sincronizar_precios as sp
        original = sp.proponer

        def proponer_y_avanzar(order, client=None):
            prop = original(order, client=client)
            Order.objects.filter(pk=order.pk).update(status='in_preparation')
            return prop

        with self._cotizar(1084, 1003), patch.object(sp, 'proponer', proponer_y_avanzar), \
                self.assertRaises(SincronizacionRechazada):
            sp.aplicar(self.order, self.staff)
        self.i1.refresh_from_db()
        self.assertEqual(self.i1.price_snapshot, Decimal('1160'))

    def test_renglon_cambia_entre_vista_y_aplicar(self):
        import orders.sincronizar_precios as sp
        original = sp.proponer

        def proponer_y_editar(order, client=None):
            prop = original(order, client=client)
            OrderItem.objects.filter(pk=self.i1.pk).update(quantity=12)
            return prop

        with self._cotizar(1084, 1003), patch.object(sp, 'proponer', proponer_y_editar), \
                self.assertRaises(SincronizacionRechazada):
            sp.aplicar(self.order, self.staff)
        self.i2.refresh_from_db()
        self.assertEqual(self.i2.price_snapshot, Decimal('1080'))
