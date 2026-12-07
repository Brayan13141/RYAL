"""Cancelar un lote: el pedido al proveedor no llegó. Sus pares por recibir se anulan
(no son mercancía ni pérdida) y el lote queda cerrado y marcado como cancelado."""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventario.models import Lote, MovimientoPar, Par
from inventario.services.dinero_lote import dinero_del_lote
from inventario.services.escaneo import recibir
from inventario.services.lotes import LoteNoCancelable, cancelar_lote, cerrar_lote
from inventario.tests.test_lotes import LotesBase
from inventario.tests.test_vistas_lotes import LotesVistaBase


class CancelarLoteServicioTests(LotesBase):
    def test_anula_los_pares_y_marca_el_lote(self):
        lote = self.crear()
        n = cancelar_lote(lote, usuario=self.user, motivo='El proveedor no lo mandó')
        self.assertEqual(n, 2)
        lote.refresh_from_db()
        self.assertIsNotNone(lote.cancelado_at)
        self.assertEqual(lote.cerrado_at, lote.cancelado_at)
        self.assertEqual(lote.motivo_cancelacion, 'El proveedor no lo mandó')
        self.assertEqual(
            set(lote.pares.values_list('estado', flat=True)), {Par.Estado.ANULADO})
        mov = MovimientoPar.objects.filter(par__lote=lote, a_estado='anulado')
        self.assertEqual(mov.count(), 2)
        self.assertEqual(set(mov.values_list('origen', flat=True)), {'cancelacion'})
        self.assertEqual(set(mov.values_list('nota', flat=True)), {'El proveedor no lo mandó'})

    def test_el_lote_cancelado_no_cuesta_nada(self):
        lote = self.crear()
        cancelar_lote(lote, usuario=self.user, motivo='no llegó')
        self.assertEqual(dinero_del_lote(lote)['costo'], Decimal('0'))

    def test_motivo_obligatorio(self):
        lote = self.crear()
        with self.assertRaises(LoteNoCancelable):
            cancelar_lote(lote, usuario=self.user, motivo='   ')
        lote.refresh_from_db()
        self.assertIsNone(lote.cancelado_at)
        self.assertEqual(lote.pares.filter(estado='por_recibir').count(), 2)

    def test_no_se_cancela_si_hay_un_par_recibido(self):
        lote = self.crear()
        lote.pares.first().transicionar('en_stock', usuario=self.user, origen='escaner')
        with self.assertRaises(LoteNoCancelable):
            cancelar_lote(lote, usuario=self.user, motivo='no llegó')
        lote.refresh_from_db()
        self.assertIsNone(lote.cancelado_at)
        self.assertEqual(lote.pares.filter(estado='por_recibir').count(), 1)

    def test_no_se_cancela_si_hay_vendidos_o_bajas(self):
        for destino in ('vendido', 'baja'):
            lote = self.crear()
            par = lote.pares.first()
            par.transicionar('en_stock', usuario=self.user, origen='escaner')
            if destino == 'vendido':
                par.transicionar('vendido', usuario=self.user, origen='escaner')
            else:
                par.transicionar('baja', usuario=self.user, origen='manual',
                                 motivo='danado', nota='roto')
            with self.assertRaises(LoteNoCancelable):
                cancelar_lote(lote, usuario=self.user, motivo='no llegó')

    def test_no_se_cancela_un_lote_cerrado_con_faltantes(self):
        lote = self.crear()
        cerrar_lote(lote, usuario=self.user)
        with self.assertRaises(LoteNoCancelable):
            cancelar_lote(lote, usuario=self.user, motivo='no llegó')

    def test_no_se_cancela_dos_veces(self):
        lote = self.crear()
        cancelar_lote(lote, usuario=self.user, motivo='no llegó')
        with self.assertRaises(LoteNoCancelable):
            cancelar_lote(lote, usuario=self.user, motivo='otra vez')
        lote.refresh_from_db()
        self.assertEqual(lote.motivo_cancelacion, 'no llegó')

    def test_las_anuladas_al_editar_no_estorban(self):
        lote = self.crear(lineas=[self.linea(cantidad=3)])
        lote.pares.first().transicionar('anulado', usuario=self.user, origen='edicion')
        self.assertEqual(cancelar_lote(lote, usuario=self.user, motivo='no llegó'), 2)

    def test_la_etiqueta_escaneada_despues_se_reconoce_como_anulada(self):
        lote = self.crear()
        par = lote.pares.first()
        cancelar_lote(lote, usuario=self.user, motivo='no llegó')
        r = recibir(par.codigo, lote=lote, usuario=self.user)
        par.refresh_from_db()
        self.assertEqual(par.estado, Par.Estado.ANULADO)
        self.assertIn('anulada', r.mensaje.lower())


class CancelarLoteVistaTests(LotesVistaBase):
    def setUp(self):
        super().setUp()
        self.post_alta()
        self.lote = Lote.objects.get()
        self.url = reverse('inventario:lote_cancelar', args=[self.lote.pk])

    def test_cancela_y_redirige_al_detalle(self):
        r = self.client.post(self.url, {'motivo': 'El proveedor canceló'})
        self.assertRedirects(r, reverse('inventario:lote_detalle', args=[self.lote.pk]))
        self.lote.refresh_from_db()
        self.assertIsNotNone(self.lote.cancelado_at)
        self.assertFalse(self.lote.pares.exclude(estado='anulado').exists())

    def test_sin_motivo_no_cancela_y_avisa(self):
        r = self.client.post(self.url, {'motivo': ''}, follow=True)
        self.lote.refresh_from_db()
        self.assertIsNone(self.lote.cancelado_at)
        self.assertContains(r, 'motivo')

    def test_con_un_par_recibido_avisa_por_que(self):
        par = self.lote.pares.first()
        par.transicionar('en_stock', usuario=self.staff, origen='escaner')
        r = self.client.post(self.url, {'motivo': 'no llegó'}, follow=True)
        self.lote.refresh_from_db()
        self.assertIsNone(self.lote.cancelado_at)
        self.assertContains(r, 'ya se escane')

    def test_solo_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_solo_staff(self):
        self.client.logout()
        self.client.post(self.url, {'motivo': 'x'})
        self.lote.refresh_from_db()
        self.assertIsNone(self.lote.cancelado_at)

    def test_detalle_ofrece_cancelar_solo_si_se_puede(self):
        detalle = reverse('inventario:lote_detalle', args=[self.lote.pk])
        self.assertContains(self.client.get(detalle), self.url)
        self.lote.pares.first().transicionar('en_stock', usuario=self.staff, origen='escaner')
        self.assertNotContains(self.client.get(detalle), self.url)

    def test_detalle_tiene_campo_visible_para_el_motivo(self):
        # Antes el motivo se pedía con un prompt() de JS roto (salto de línea
        # dentro del string): el navegador descartaba el handler y nunca había
        # dónde escribirlo. Ahora es un textarea obligatorio dentro del form.
        r = self.client.get(reverse('inventario:lote_detalle', args=[self.lote.pk]))
        html = r.content.decode()
        form = html[html.index(f'action="{self.url}"'):]
        form = form[:form.index('</form>')]
        self.assertIn('<textarea name="motivo"', form)
        self.assertIn('required', form)
        self.assertNotIn('prompt(', html)

    def test_detalle_y_lista_muestran_cancelado_con_motivo(self):
        self.client.post(self.url, {'motivo': 'El proveedor canceló'})
        r = self.client.get(reverse('inventario:lote_detalle', args=[self.lote.pk]))
        self.assertContains(r, 'Cancelado el')
        self.assertContains(r, 'El proveedor canceló')
        self.assertNotContains(r, reverse('inventario:lote_cerrar', args=[self.lote.pk]))
        r = self.client.get(reverse('inventario:lotes'))
        self.assertContains(r, '>Cancelado<')

    def test_el_escaner_ya_no_lo_ofrece(self):
        self.client.post(self.url, {'motivo': 'no llegó'})
        r = self.client.get(reverse('inventario:escanear'))
        self.assertNotIn(self.lote, r.context['lotes'])
        r = self.client.get(reverse('inventario:escanear') + f'?lote={self.lote.pk}')
        self.assertNotIn(self.lote, r.context['lotes'])
