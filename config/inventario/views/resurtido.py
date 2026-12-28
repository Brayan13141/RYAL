from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.utils import timezone

from inventario.models import VIAS, TarifaFlete, fmt_talla, portada
from inventario.services.lotes import tarifas_por_via
from inventario.services.resurtido import COLCHON_SEMANAS, sugerencias
from inventario.views.lotes import MAX_POR_TALLA
from inventario.views.stock import _clave_color


def _tablas(modelos):
    """Las sugerencias como las cards de Stock: una por modelo, color × talla.

    Cada celda lleva su `Fila` en 'f', o None si esa combinación no tiene historia (no hay
    de dónde sugerir). Devuelve también los chips de talla y color con lo que se sugiere pedir.
    """
    todas, por_talla, por_color, tablas = {}, {}, {}, []
    for m in modelos:
        tallas = {f.talla.pk: f.talla for f in m.filas}
        todas.update(tallas)
        columnas = sorted(tallas.values(), key=lambda t: (t.orden, t.mx_cm))
        por_fila = {}  # color_id -> {'color', 'clave_color', 'tallas', 'total'}
        for f in m.filas:
            clave = _clave_color(f.color)
            fila = por_fila.setdefault(f.color.pk, {
                'color': f.color, 'clave_color': clave, 'tallas': {}, 'total': 0})
            fila['tallas'][f.talla.pk] = f
            fila['total'] += f.sugerido
            por_talla[f.talla.pk] = por_talla.get(f.talla.pk, 0) + f.sugerido
            chip = por_color.setdefault(clave, {
                'clave': clave, 'nombre': f.color.nombre.strip().capitalize(), 'n': 0})
            chip['n'] += f.sugerido
        filas = sorted(por_fila.values(), key=lambda x: x['clave_color'])
        for fila in filas:
            fila['celdas'] = [{'clave': fmt_talla(t.mx_cm), 'f': fila['tallas'].get(t.pk)}
                              for t in columnas]
        foto, foto_color = portada(m.base)
        tablas.append({
            'base': m.base, 'precio': m.precio, 'precio_via': m.precio_via,
            'foto': foto, 'foto_color': foto_color, 'filas': filas,
            'total': sum(f['total'] for f in filas),
            'columnas': [{'clave': fmt_talla(t.mx_cm), 'eu': t.eu,
                          'n': sum(x['tallas'][t.pk].sugerido for x in filas
                                   if t.pk in x['tallas'])} for t in columnas]})
    chips_talla = [{'clave': fmt_talla(t.mx_cm), 'n': por_talla[t.pk]}
                   for t in sorted(todas.values(), key=lambda t: (t.orden, t.mx_cm))]
    return tablas, chips_talla, [por_color[k] for k in sorted(por_color)]


@staff_member_required
def resurtido(request):
    via = request.GET.get('via')
    if via not in VIAS:
        via = 'aereo'
    try:
        modelos, error = sugerencias(via), ''
    except ValueError as e:
        modelos, error = [], str(e)
    tablas, tallas, colores = _tablas(modelos)
    tarifa = TarifaFlete.objects.filter(via=via).first()
    hoy = timezone.localdate()
    return render(request, 'inventario/resurtido.html', {
        'via': via, 'vias': VIAS, 'modelos': modelos, 'error': error,
        'tablas': tablas, 'tallas': tallas, 'colores': colores, 'max_por_talla': MAX_POR_TALLA,
        'semanas_llegada': tarifa.semanas_llegada if tarifa else None,
        'colchon': COLCHON_SEMANAS,
        'flete': tarifas_por_via().get(via, ''),
        'referencia': f'Resurtido {VIAS[via].lower()} {hoy:%Y-%m-%d}',
    })
