"""Sincronizar los precios de un pedido web contra la cotización de hoy de Modaverse.

`proponer()` cotiza y calcula el antes/después sin escribir nada; `aplicar()`
cotiza fuera del bloqueo y guarda todo o nada con el pedido bloqueado. La regla
de precio es la de la tienda: costo (cotizado + envío) + ganancia de la
categoría, menos el escalón de volumen de la raíz, con piso en el costo.

Se permite aunque el carrito de Modaverse ya esté armado: cambiar precios no
altera el carrito. Pedidos cerrados (preparación en adelante) no se re-costean.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from catalog.modaverse import pid_from_url, sincronizar_precio
from catalog.modaverse_api import (
    CotizacionFallida, ModaverseUnavailable, cotizar, get_product, new_session_client,
)

from .cart_builder import build_cart_entry
from .edicion import ESTADOS_EDITABLES, _descripcion
from .models import Order, OrderItemChange

CENTAVO = Decimal('0.01')


class SincronizacionRechazada(ValueError):
    """No se puede sincronizar; el mensaje es para el admin."""


@dataclass
class Renglon:
    item: object
    estado: str                      # 'cambia' | 'igual' | 'no_modaverse'
    costo_antes: Decimal | None = None
    costo_despues: Decimal | None = None
    precio_antes: Decimal | None = None
    precio_despues: Decimal | None = None
    cotizado: Decimal | None = None
    spec_ids: list = field(default_factory=list)


@dataclass
class Propuesta:
    renglones: list
    total_antes: Decimal
    total_despues: Decimal


def precio_desde_costo(product, qty, costo):
    """Precio unitario: costo + ganancia, menos el escalón de volumen de la raíz.

    Misma regla que `orders.views._price_with_volume_tier`: el descuento sale de
    la ganancia y el piso es el costo (nunca por encima del precio sin escalón).
    """
    sin_tier = costo + Decimal(str(product.effective_profit_margin))
    root = product.category.parent if product.category.parent_id else product.category
    tier = root.volume_tiers.filter(min_qty__lte=qty).order_by('-min_qty').first()
    precio = sin_tier
    if tier:
        precio = max(min(costo, sin_tier), sin_tier - tier.discount_amount)
    return precio.quantize(CENTAVO, ROUND_HALF_UP)


def _validar_estado(order):
    if order.status not in ESTADOS_EDITABLES:
        raise SincronizacionRechazada(
            f'El pedido está en "{order.get_status_display()}": solo se sincronizan '
            f'pedidos pendientes o confirmados.')


def _pid(item):
    if item.product_id is None:
        return None
    return pid_from_url(item.product.supplier_url)


def _variante(item):
    """Lo que se pidió al proveedor; sin pedido al proveedor, lo del renglón."""
    si = item.supplier_item.first()
    if si is not None and si.variant_target:
        return si.variant_target
    return item.variant_snapshot or ''


def proponer(order, client=None):
    """Cotiza cada renglón y calcula el antes/después. No escribe nada."""
    _validar_estado(order)
    items = list(order.items.select_related('product__category__parent').order_by('pk'))
    renglones, por_cotizar = [], []
    propio = client is None
    try:
        for item in items:
            pid = _pid(item)
            if not pid:
                renglones.append(Renglon(
                    item=item, estado='no_modaverse',
                    costo_antes=item.cost_snapshot, costo_despues=item.cost_snapshot,
                    precio_antes=item.price_snapshot, precio_despues=item.price_snapshot))
                continue
            if client is None:
                client = new_session_client()
            producto = get_product(pid, client=client)
            if not producto:
                raise SincronizacionRechazada(
                    f'Modaverse ya no tiene el producto de "{_descripcion(item)}".')
            entry, status, notas = build_cart_entry(producto, _variante(item), item.quantity)
            if status != 'added':
                raise SincronizacionRechazada(f'"{_descripcion(item)}": {notas}')
            spec_ids = [s.get('productSpecificationsId')
                        for s in entry.get('orderSpecificationsList') or []]
            r = Renglon(item=item, estado='igual', spec_ids=spec_ids,
                        costo_antes=item.cost_snapshot, precio_antes=item.price_snapshot)
            renglones.append(r)
            por_cotizar.append((pid, r))

        if por_cotizar:
            try:
                precios = cotizar([(pid, r.spec_ids) for pid, r in por_cotizar], client)
            except CotizacionFallida as exc:
                r = por_cotizar[exc.indice][1]
                raise SincronizacionRechazada(f'"{_descripcion(r.item)}": {exc}') from exc
    except ModaverseUnavailable as exc:
        raise SincronizacionRechazada(f'No se pudo cotizar en Modaverse: {exc}') from exc
    finally:
        if propio and client is not None:
            client.close()

    for (pid, r), cotizado in zip(por_cotizar, precios if por_cotizar else []):
        product = r.item.product
        r.cotizado = cotizado
        r.costo_despues = (cotizado + Decimal(str(product.effective_shipping))).quantize(CENTAVO)
        r.precio_despues = precio_desde_costo(product, r.item.quantity, r.costo_despues)
        if (r.costo_despues, r.precio_despues) != (r.costo_antes, r.precio_antes):
            r.estado = 'cambia'

    total_antes = sum((r.precio_antes * r.item.quantity for r in renglones), Decimal('0'))
    total_despues = sum((r.precio_despues * r.item.quantity for r in renglones), Decimal('0'))
    return Propuesta(renglones=renglones, total_antes=total_antes, total_despues=total_despues)


def aplicar(order, usuario, client=None):
    """Cotiza (fuera del bloqueo) y guarda todo o nada con el pedido bloqueado."""
    propuesta = proponer(order, client=client)
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        _validar_estado(order)
        # Los renglones no pueden haber cambiado desde la cotización: el precio
        # depende de la cantidad (escalón) y de la variante (specs).
        vigentes = {i.pk: (i.quantity, i.variant_snapshot) for i in order.items.all()}
        cotizados = {r.item.pk: (r.item.quantity, r.item.variant_snapshot)
                     for r in propuesta.renglones}
        if vigentes != cotizados:
            raise SincronizacionRechazada(
                'El pedido cambió mientras se cotizaba; vuelve a sincronizar.')
        for r in propuesta.renglones:
            if r.estado != 'cambia':
                continue
            item = r.item
            item.cost_snapshot = r.costo_despues
            item.price_snapshot = r.precio_despues
            item.save(update_fields=['cost_snapshot', 'price_snapshot'])
            if not r.spec_ids:
                product = item.product
                campos = sincronizar_precio(product, r.cotizado)
                if campos:
                    product.save(update_fields=campos)
            OrderItemChange.objects.create(
                order=order, usuario=usuario, accion=OrderItemChange.PRECIO,
                descripcion=(f'{_descripcion(item)} · costo ${r.costo_antes} → '
                             f'${r.costo_despues}')[:300],
                cantidad_antes=item.quantity, cantidad_despues=item.quantity,
                precio_antes=r.precio_antes, precio_despues=r.precio_despues)

        # Tope del cupón: el total nunca queda negativo (mismo tope que _editar).
        subtotal = sum((i.subtotal for i in order.items.all()), Decimal('0'))
        if order.descuento_aplicado > subtotal:
            order.descuento_aplicado = subtotal
            order.save(update_fields=['descuento_aplicado', 'updated_at'])
        order.recalc_paid()
    return propuesta
