"""Precio de mayoreo/menudeo de un modelo: la lista de Catálogos por calidad, salvo que el
modelo base tenga su propio precio llamado "Mayoreo" o "Menudeo" (ese gana)."""
from decimal import Decimal

from inventario.models import PrecioLista, PrecioVenta, precio_lista_de, precios_de
from inventario.services.descargas import datos_clientes
from inventario.tests.test_descargas_datos import SIN_FILTRO, DescargasBase


class PreciosDeTests(DescargasBase):
    def test_sin_precio_propio_usa_la_lista_de_su_calidad(self):
        self.assertEqual(precios_de(self.base, 'importado'),
                         {'mayoreo': Decimal('800'), 'menudeo': Decimal('1200')})
        self.assertEqual(precios_de(self.base, 'nacional'),
                         {'mayoreo': Decimal('500'), 'menudeo': Decimal('700')})

    def test_precio_propio_gana_en_las_dos_calidades(self):
        PrecioVenta.objects.create(tipo=self.base, nombre=' menudeo ', precio=Decimal('1350'))
        self.assertEqual(precios_de(self.base, 'importado'),
                         {'mayoreo': Decimal('800'), 'menudeo': Decimal('1350')})
        self.assertEqual(precios_de(self.base, 'nacional'),
                         {'mayoreo': Decimal('500'), 'menudeo': Decimal('1350')})

    def test_otros_nombres_no_reemplazan_nada(self):
        PrecioVenta.objects.create(tipo=self.base, nombre='Promo', precio=Decimal('950'))
        PrecioVenta.objects.create(tipo=self.base, nombre='Mayoreo especial', precio=Decimal('1'))
        self.assertEqual(precios_de(self.base, 'importado'),
                         {'mayoreo': Decimal('800'), 'menudeo': Decimal('1200')})

    def test_precio_propio_sin_fila_en_la_lista(self):
        PrecioLista.objects.filter(calidad='importado', tipo_venta='mayoreo').delete()
        self.assertEqual(precios_de(self.base, 'importado'), {'menudeo': Decimal('1200')})
        PrecioVenta.objects.create(tipo=self.base, nombre='MAYOREO', precio=Decimal('780'))
        self.assertEqual(precios_de(self.base, 'importado'),
                         {'mayoreo': Decimal('780'), 'menudeo': Decimal('1200')})

    def test_precio_lista_de_par_usa_el_precio_del_modelo(self):
        PrecioVenta.objects.create(tipo=self.base, nombre='Mayoreo', precio=Decimal('820'))
        self.assertEqual(precio_lista_de(self.par()),
                         {'mayoreo': Decimal('820'), 'menudeo': Decimal('1200')})
        self.assertEqual(precio_lista_de(self.par_n()),
                         {'mayoreo': Decimal('820'), 'menudeo': Decimal('700')})


class ClientesPorCalidadTests(DescargasBase):
    def test_tarjeta_parte_tallas_y_precios_por_calidad(self):
        self.par(talla=self.t27)
        self.par_m(talla=self.t265)  # marítimo también es importado
        self.par_n(talla=self.t27)
        g, = datos_clientes(SIN_FILTRO)
        self.assertEqual(g['calidades'], [
            {'calidad': 'Importado', 'tallas': ['26.5', '27'],
             'mayoreo': Decimal('800'), 'menudeo': Decimal('1200')},
            {'calidad': 'Nacional', 'tallas': ['27'],
             'mayoreo': Decimal('500'), 'menudeo': Decimal('700')},
        ])

    def test_precio_del_modelo_gana_en_la_tarjeta(self):
        PrecioVenta.objects.create(tipo=self.base, nombre='Menudeo', precio=Decimal('1350'))
        self.par()
        g, = datos_clientes(SIN_FILTRO)
        self.assertEqual(g['calidades'][0]['menudeo'], Decimal('1350'))
        self.assertEqual(g['calidades'][0]['mayoreo'], Decimal('800'))
