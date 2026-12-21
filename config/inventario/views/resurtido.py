from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.utils import timezone

from inventario.models import VIAS, TarifaFlete
from inventario.services.lotes import tarifas_por_via
from inventario.services.resurtido import COLCHON_SEMANAS, sugerencias


@staff_member_required
def resurtido(request):
    via = request.GET.get('via')
    if via not in VIAS:
        via = 'aereo'
    try:
        modelos, error = sugerencias(via), ''
    except ValueError as e:
        modelos, error = [], str(e)
    tarifa = TarifaFlete.objects.filter(via=via).first()
    hoy = timezone.localdate()
    return render(request, 'inventario/resurtido.html', {
        'via': via, 'vias': VIAS, 'modelos': modelos, 'error': error,
        'semanas_llegada': tarifa.semanas_llegada if tarifa else None,
        'colchon': COLCHON_SEMANAS,
        'flete': tarifas_por_via().get(via, ''),
        'referencia': f'Resurtido {VIAS[via].lower()} {hoy:%Y-%m-%d}',
    })
