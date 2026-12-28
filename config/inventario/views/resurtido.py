import json

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventario.models import VIAS, BorradorPedido, TarifaFlete, fmt_talla, portada
from inventario.pedido_proveedor import grupos_de_borrador, pdf_pedido
from inventario.services import borradores
from inventario.services.lotes import tarifas_por_via
from inventario.services.resurtido import COLCHON_SEMANAS, sugerencias
from inventario.views.lotes import MAX_POR_TALLA
from inventario.views.stock import _clave_color


def _tablas(modelos):
    """Las sugerencias como las cards de Stock: una por modelo, color × talla.

    Cada celda lleva su `Fila` en 'f', o None si esa combinación no tiene historia (no hay
    de dónde sugerir). Devuelve también los chips de talla y color con lo que se va a pedir.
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
            fila['total'] += f.pedir
            por_talla[f.talla.pk] = por_talla.get(f.talla.pk, 0) + f.pedir
            chip = por_color.setdefault(clave, {
                'clave': clave, 'nombre': f.color.nombre.strip().capitalize(), 'n': 0})
            chip['n'] += f.pedir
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
                          'n': sum(x['tallas'][t.pk].pedir for x in filas
                                   if t.pk in x['tallas'])} for t in columnas]})
    chips_talla = [{'clave': fmt_talla(t.mx_cm), 'n': por_talla[t.pk]}
                   for t in sorted(todas.values(), key=lambda t: (t.orden, t.mx_cm))]
    return tablas, chips_talla, [por_color[k] for k in sorted(por_color)]


def _borrador_o_404(pk):
    try:
        return get_object_or_404(BorradorPedido, pk=int(pk))
    except (ValueError, OverflowError):
        raise Http404


def _pdf(grupos, referencia, fecha):
    respuesta = HttpResponse(pdf_pedido(grupos, referencia, fecha), content_type='application/pdf')
    respuesta['Content-Disposition'] = (
        f'inline; filename="pedido-{timezone.localtime(fecha):%Y-%m-%d}.pdf"')
    return respuesta


def _texto_400(motivo):
    return HttpResponse(motivo, status=400, content_type='text/plain; charset=utf-8')


@staff_member_required
def resurtido(request):
    borrador, perdidos = None, 0
    if request.GET.get('borrador'):
        borrador = _borrador_o_404(request.GET['borrador'])
        if borrador.lote_id:
            messages.info(request, 'Ese borrador ya se convirtió en este lote.')
            return redirect('inventario:lote_detalle', pk=borrador.lote_id)
    via = borrador.via if borrador else request.GET.get('via')
    if via not in VIAS:
        via = 'aereo'
    try:
        modelos, error = sugerencias(via), ''
        if borrador:
            modelos, perdidos = borradores.aplicar(borrador, modelos)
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
        'flete': (borrador.flete_por_par if borrador else '') or tarifas_por_via().get(via, ''),
        'referencia': (borrador.referencia if borrador
                       else f'Resurtido {VIAS[via].lower()} {hoy:%Y-%m-%d}'),
        'borrador': borrador, 'perdidos': perdidos,
        'borradores': borradores.abiertos().exclude(pk=borrador.pk if borrador else None),
    })


@staff_member_required
@require_POST
def resurtido_pdf(request):
    """PDF del pedido tal como está en pantalla. Es un borrador: no crea lote ni guarda nada."""
    try:
        datos = json.loads(request.POST.get('datos') or '')
        if not isinstance(datos, dict):
            raise ValueError
    except ValueError:
        return _texto_400('Solicitud inválida.')
    try:
        grupos = grupos_de_borrador(datos.get('lineas'), MAX_POR_TALLA)
    except ValueError as e:
        return _texto_400(str(e))
    return _pdf(grupos, str(datos.get('referencia') or '').strip()[:80], timezone.now())


@staff_member_required
@require_POST
def borrador_guardar(request):
    try:
        datos = json.loads(request.body or b'{}')
        if not isinstance(datos, dict):
            raise ValueError('Solicitud inválida.')
        b = borradores.guardar(datos, usuario=request.user, maximo=MAX_POR_TALLA)
    except json.JSONDecodeError:
        return JsonResponse({'ok': False, 'error': 'Solicitud inválida.'}, status=400)
    except ValueError as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    messages.success(request, f'Borrador «{b.referencia}» guardado: {b.total_pares} pares.')
    return JsonResponse({'ok': True, 'id': b.pk,
                         'url': f"{reverse('inventario:resurtido')}?borrador={b.pk}"})


@staff_member_required
def borrador_pdf(request, pk):
    b = get_object_or_404(BorradorPedido, pk=pk)
    try:
        grupos = grupos_de_borrador(b.lineas, MAX_POR_TALLA)
    except ValueError as e:
        return _texto_400(str(e))
    return _pdf(grupos, b.referencia, b.actualizado_at)


@staff_member_required
@require_POST
def borrador_borrar(request, pk):
    b = borradores.abiertos().filter(pk=pk).first()  # el que ya es lote no se borra
    if b is not None:
        b.delete()
        messages.success(request, f'Borrador «{b.referencia}» borrado.')
    return redirect('inventario:resurtido')
