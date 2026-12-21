"""PDF del pedido al proveedor: lo que trae un lote, por modelo y color, con foto y tallas
en MX y EU. Nunca lleva costos ni precios: es para mandárselo al proveedor."""
from django.utils import timezone
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm

from inventario.models import Par, fmt_talla, foto_de
from inventario.reportes_stock import (
    GRIS, LINEA, MARGEN, NEGRITA, NEGRO, ORO_OSCURO, FUENTE, SITIO, _ajustar, _Hoja)

FOTO = 30 * mm
RENGLON = 5.5 * mm
SEP_GRUPO = 6 * mm


def _talla(talla):
    eu = fmt_talla(talla.eu) if talla.eu is not None else '—'
    return f'MX {fmt_talla(talla.mx_cm)} · EU {eu}'


def _grupos(lote):
    """[(base, color, [(talla, cantidad)])] ordenado por modelo, color y talla. Sin anulados."""
    pares = (lote.pares.exclude(estado=Par.Estado.ANULADO)
             .select_related('tipo__padre', 'color', 'talla'))
    grupos = {}
    for p in pares:
        base = p.tipo.modelo_base
        tallas = grupos.setdefault((base.pk, p.color.pk), (base, p.color, {}))[2]
        tallas[p.talla] = tallas.get(p.talla, 0) + 1
    ordenados = sorted(grupos.values(), key=lambda g: (g[0].nombre.lower(), g[1].nombre))
    return [(base, color, sorted(tallas.items(), key=lambda t: (t[0].orden, t[0].mx_cm)))
            for base, color, tallas in ordenados]


def _grupo(h, base, color, tallas):
    alto = max(FOTO, (len(tallas) + 2) * RENGLON) + SEP_GRUPO
    h.espacio(alto)
    c, arriba = h.c, h.y
    h.foto(foto_de(base, color), MARGEN, arriba, FOTO, FOTO)
    x = MARGEN + FOTO + 6 * mm
    ancho = h.ancho - MARGEN - x
    titulo, tam = _ajustar(f'{base.nombre} · {color.nombre}', ancho, NEGRITA, tam=12)
    c.setFillColor(NEGRO)
    c.setFont(NEGRITA, tam)
    y = arriba - 5 * mm
    c.drawString(x, y, titulo)
    c.setFont(FUENTE, 10)
    for talla, cantidad in tallas:
        y -= RENGLON
        c.drawString(x, y, _talla(talla))
        c.drawRightString(h.ancho - MARGEN, y, str(cantidad))
        c.setStrokeColor(LINEA)
        c.setLineWidth(0.3)
        c.line(x, y - 1.5 * mm, h.ancho - MARGEN, y - 1.5 * mm)
    y -= RENGLON
    total = sum(n for _, n in tallas)
    c.setFillColor(ORO_OSCURO)
    c.setFont(NEGRITA, 10)
    c.drawRightString(h.ancho - MARGEN, y, f'Subtotal: {total} par{"es" if total != 1 else ""}')
    c.setFillColor(NEGRO)
    h.y = arriba - alto
    return total


def pdf_pedido_proveedor(lote) -> bytes:
    h = _Hoja('Pedido al proveedor', lote.referencia or f'Lote #{lote.pk}',
              timezone.localtime(lote.creado_at), letter, f'RYAL · {SITIO}')
    grupos = _grupos(lote)
    if not grupos:
        h.vacio()
        return h.cerrar()
    total = sum(_grupo(h, base, color, tallas) for base, color, tallas in grupos)
    h.espacio(12 * mm)
    h.caja(MARGEN, h.y, h.util, 10 * mm)
    h.c.setFont(NEGRITA, 12)
    h.c.drawString(MARGEN + 6 * mm, h.y - 6.5 * mm, f'Total: {total} par{"es" if total != 1 else ""}')
    h.c.setFillColor(GRIS)
    h.c.setFont(FUENTE, 9)
    h.c.drawRightString(h.ancho - MARGEN - 4 * mm, h.y - 6.5 * mm,
                        f'{len(grupos)} modelo{"s" if len(grupos) != 1 else ""} / color')
    return h.cerrar()
