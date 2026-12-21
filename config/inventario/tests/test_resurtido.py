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
