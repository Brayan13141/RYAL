"""Borradores de pedido: guardar lo que se quiere pedir, reabrirlo y convertirlo en lote."""
from django.db import transaction
from django.db.models import Count, Q

from catalog.models import TipoArticulo
from inventario.models import VIAS, BorradorPedido, Color, Par, TallaCalzado, fmt_talla
from inventario.pedido_proveedor import grupos_de_borrador
from inventario.services.lotes import leer_flete
from inventario.services.resurtido import Fila, ModeloSugerido, vias_de_calidad


def abiertos():
    return BorradorPedido.objects.filter(lote__isnull=True)


def _limpiar(datos, maximo):
    """Campos del borrador a partir de lo que manda la pantalla. ValueError si algo no cuadra."""
    via = datos.get('via')
    if via not in VIAS:
        raise ValueError('Vía inválida.')
    lineas = datos.get('lineas')
    grupos_de_borrador(lineas, maximo)
    limpias = []
    for l in lineas:
        precio = str(l.get('precio_proveedor') or '').strip()
        if len(precio) > 20:
            raise ValueError('El precio del proveedor es demasiado largo.')
        cantidades = {mx: n for mx, n in l['cantidades'].items() if n}
        if cantidades:
            limpias.append({'tipo_id': int(l['tipo_id']), 'color_id': int(l['color_id']),
                            'cantidades': cantidades, 'precio_proveedor': precio})
    if TipoArticulo.objects.filter(
            pk__in={l['tipo_id'] for l in limpias}, padre__isnull=False).exists():
        raise ValueError('Solicitud inválida.')
    flete = str(datos.get('flete_por_par') or '').strip()[:20]
    leer_flete(flete or None)
    referencia = str(datos.get('referencia') or '').strip()[:80]
    return {'via': via, 'lineas': limpias, 'flete_por_par': flete,
            'referencia': referencia or f'Pedido {VIAS[via].lower()}'}


def bloquear(pk):
    """El borrador bajo candado, o None si ya no existe. ValueError si ya es un lote."""
    try:
        b = BorradorPedido.objects.select_for_update().filter(pk=pk).first()
    except (TypeError, ValueError):
        raise ValueError('Solicitud inválida.')
    if b is not None and b.lote_id:
        raise ValueError(f'Ese borrador ya se convirtió en el lote #{b.lote_id}.')
    return b


def _sin_repetir(referencia):
    """La referencia, con « (2)», « (3)»… si otro borrador abierto ya la usa."""
    usadas = set(abiertos().values_list('referencia', flat=True))
    libre, n = referencia, 2
    while libre in usadas:
        sufijo = f' ({n})'
        libre, n = referencia[:80 - len(sufijo)] + sufijo, n + 1
    return libre


def guardar(datos, *, usuario, maximo):
    """Crea el borrador, o actualiza el de `borrador_id` si sigue abierto."""
    campos = _limpiar(datos, maximo)
    with transaction.atomic():
        b = bloquear(datos['borrador_id']) if datos.get('borrador_id') else None
        if b is None:
            campos['referencia'] = _sin_repetir(campos['referencia'])
            return BorradorPedido.objects.create(creado_por=usuario, **campos)
        for campo, valor in campos.items():
            setattr(b, campo, valor)
        b.save()
    return b


def aplicar(borrador, modelos):
    """Las sugerencias de hoy con las cantidades y precios del borrador.

    Lo que el borrador pide y hoy ya no se sugiere se agrega, para que nada se pierda. Lo que
    no pide queda en 0. Devuelve (modelos, pares del borrador cuyo modelo, color o talla ya
    no existe).
    """
    pedido, precios = {}, {}
    for l in borrador.lineas:
        for mx, n in l['cantidades'].items():
            k = (l['tipo_id'], l['color_id'], mx)
            pedido[k] = pedido.get(k, 0) + n
        if l.get('precio_proveedor'):
            precios[l['tipo_id']] = l['precio_proveedor']
    por_base = {m.base.pk: m for m in modelos}
    for m in modelos:
        for f in m.filas:
            f.pedir = pedido.pop((m.base.pk, f.color.pk, fmt_talla(f.talla.mx_cm)), 0)

    perdidos = 0
    if pedido:
        bases = TipoArticulo.objects.in_bulk({k[0] for k in pedido})
        colores = Color.objects.in_bulk({k[1] for k in pedido})
        tallas = {fmt_talla(t.mx_cm): t for t in TallaCalzado.objects.all()}
        hay = {(b, c, t): (s, r) for b, c, t, s, r in Par.objects.filter(
            tipo__padre_id__in=bases, tipo__via__in=vias_de_calidad(borrador.via))
            .values('tipo__padre_id', 'color_id', 'talla_id').annotate(
                s=Count('pk', filter=Q(estado=Par.Estado.EN_STOCK)),
                r=Count('pk', filter=Q(estado=Par.Estado.POR_RECIBIR,
                                       lote__cancelado_at__isnull=True)))
            .values_list('tipo__padre_id', 'color_id', 'talla_id', 's', 'r')}
        for (base_id, color_id, mx), n in pedido.items():
            if base_id not in bases or color_id not in colores or mx not in tallas:
                perdidos += n
                continue
            if base_id not in por_base:
                por_base[base_id] = ModeloSugerido(bases[base_id], None, None)
            talla = tallas[mx]
            stock, por_recibir = hay.get((base_id, color_id, talla.pk), (0, 0))
            por_base[base_id].filas.append(Fila(
                color=colores[color_id], talla=talla, en_stock=stock, por_recibir=por_recibir,
                vendidos=0, por_ritmo=0, sugerido=0, pedir=n))
    for base_id, precio in precios.items():
        if base_id in por_base:
            por_base[base_id].precio = precio
            por_base[base_id].precio_via = borrador.via
    return sorted(por_base.values(), key=lambda m: m.base.nombre.lower()), perdidos
