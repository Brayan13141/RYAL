from django.contrib.admin.views.decorators import staff_member_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from catalog.models import TipoArticulo
from inventario.models import Color
from inventario.services.fotos import (
    ERROR, modelos_inventario, poner_foto, quitar_foto, reducir_foto, resumen_fotos)


def _error(texto):
    return JsonResponse({'ok': False, 'error': texto}, status=400)


def _color(request):
    """(color, None) si es válido u omitido; (None, respuesta de error) si no."""
    valor = request.POST.get('color', '')
    if not valor:
        return None, None
    color = Color.objects.filter(pk=int(valor)).first() if valor.isdigit() else None
    if color is None:
        return None, _error('Color inválido')
    return color, None


def _respuesta(pk, url):
    tipo = TipoArticulo.objects.prefetch_related('colores', 'fotos_color').get(pk=pk)
    return JsonResponse({'ok': True, 'url': url, **{
        k: v for k, v in resumen_fotos(tipo).items() if k != 'clase'}})


@staff_member_required
@require_POST
def foto_subir(request, pk):
    tipo = get_object_or_404(TipoArticulo, pk=pk, padre__isnull=True)
    color, error = _color(request)
    if error:
        return error
    archivo = request.FILES.get('archivo')
    if not archivo:
        return _error(ERROR)
    try:
        campo = poner_foto(tipo, color, reducir_foto(archivo))
    except ValueError as e:
        return _error(str(e))
    return _respuesta(tipo.pk, campo.url)


@staff_member_required
@require_POST
def foto_quitar(request, pk):
    tipo = get_object_or_404(TipoArticulo, pk=pk, padre__isnull=True)
    color, error = _color(request)
    if error:
        return error
    try:
        quitar_foto(tipo, color)
    except ValueError as e:
        return _error(str(e))
    return _respuesta(tipo.pk, None)


@staff_member_required
def fotos(request):
    filas = []
    for tipo in modelos_inventario():
        por_color = {fc.color_id: fc for fc in tipo.fotos_color.all()}
        colores = [{'color': c, 'url': por_color[c.pk].imagen.url if c.pk in por_color else None}
                   for c in tipo.colores.all()]
        filas.append({'tipo': tipo, 'r': resumen_fotos(tipo), 'colores': colores,
                      'url': tipo.foto.url if tipo.foto else None})
    return render(request, 'inventario/fotos.html', {
        'filas': filas,
        'total': len(filas),
        'con_foto': sum(1 for f in filas if f['r']['tiene_foto']),
    })
