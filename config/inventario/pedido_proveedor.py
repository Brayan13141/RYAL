"""PDF del pedido al proveedor (de un lote o del borrador de Resurtido), por modelo y color, con foto y tallas
en MX y EU. Es para mandárselo al proveedor: nunca lleva costos ni precios, y tampoco la
marca de la tienda (logo, colores, sitio)."""
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm

from catalog.models import TipoArticulo
from inventario.models import Color, Par, TallaCalzado, fmt_talla, foto_de
from inventario.reportes_stock import (
    FUENTE, GRIS, MARGEN, NEGRITA, PIE, _ajustar, _Hoja)

NEGRO = colors.black
LINEA = colors.HexColor('#D9D9D9')
FONDO = colors.HexColor('#F4F4F4')

FOTO = 30 * mm
RENGLON = 5.5 * mm
SEP_GRUPO = 6 * mm


class _HojaNeutra(_Hoja):
    """La hoja de los reportes sin la marca: título negro sobre blanco y pie con la página."""

    def _pagina(self):
        c, derecha = self.c, self.ancho - MARGEN
        self.pagina += 1
        arriba = self.alto - MARGEN
        c.setFillColor(NEGRO)
        c.setFont(NEGRITA, 17)
        c.drawString(MARGEN, arriba - 5 * mm, self.titulo)
        c.setFont(FUENTE, 10)
        c.drawRightString(derecha, arriba - 5 * mm, f'Fecha: {self.fecha}')
        c.setFillColor(GRIS)
        texto, tam = _ajustar(self.subtitulo, self.util, FUENTE, tam=10)
        c.setFont(FUENTE, tam)
        c.drawString(MARGEN, arriba - 11 * mm, texto)
        c.setStrokeColor(LINEA)
        c.setLineWidth(0.8)
        c.line(MARGEN, arriba - 14 * mm, derecha, arriba - 14 * mm)
        c.setFont(FUENTE, 7.5)
        c.drawRightString(derecha, PIE - 4 * mm, f'Página {self.pagina}')
        c.setFillColor(NEGRO)
        self.y = arriba - 20 * mm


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
    return _ordenar(grupos)


def _ordenar(grupos):
    ordenados = sorted(grupos.values(), key=lambda g: (g[0].nombre.lower(), g[1].nombre))
    return [(base, color, sorted(tallas.items(), key=lambda t: (t[0].orden, t[0].mx_cm)))
            for base, color, tallas in ordenados]


def _grupo(h, base, color, tallas):
    alto = max(FOTO, (len(tallas) + 2) * RENGLON) + SEP_GRUPO
    h.espacio(alto)
    c, arriba = h.c, h.y
    h.foto(foto_de(base, color), MARGEN, arriba, FOTO, FOTO, fondo=FONDO)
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
    c.setFont(NEGRITA, 10)
    c.drawRightString(h.ancho - MARGEN, y, f'Subtotal: {total} par{"es" if total != 1 else ""}')
    c.setFillColor(NEGRO)
    h.y = arriba - alto
    return total


def grupos_de_borrador(lineas, maximo):
    """Los grupos de un pedido que aún no es lote: [{'tipo_id', 'color_id', 'cantidades': {mx: n}}].

    Solo lee: no crea lote, pares ni variantes. ValueError con el motivo si algo no cuadra.
    """
    if not isinstance(lineas, list):
        raise ValueError('Solicitud inválida.')
    por_mx = {fmt_talla(t.mx_cm): t for t in TallaCalzado.objects.all()}
    try:
        ids = [(int(l['tipo_id']), int(l['color_id']), dict(l['cantidades'])) for l in lineas]
    except (KeyError, TypeError, ValueError):
        raise ValueError('Solicitud inválida.')
    bases = TipoArticulo.objects.in_bulk({b for b, _, _ in ids})
    colores = Color.objects.in_bulk({c for _, c, _ in ids})
    grupos = {}
    for base_id, color_id, cantidades in ids:
        if base_id not in bases or color_id not in colores:
            raise ValueError('Un modelo o color ya no existe. Recarga la página.')
        base = bases[base_id].modelo_base
        for mx, n in cantidades.items():
            if mx not in por_mx:
                raise ValueError(f'La talla {mx} no existe.')
            if type(n) is not int or not 0 <= n <= maximo:
                raise ValueError(f'{base.nombre}, talla {mx}: la cantidad va de 0 a {maximo}.')
            if n:
                tallas = grupos.setdefault((base.pk, color_id), (base, colores[color_id], {}))[2]
                tallas[por_mx[mx]] = tallas.get(por_mx[mx], 0) + n
    if not grupos:
        raise ValueError('No hay nada que pedir: todas las cantidades están en cero.')
    return _ordenar(grupos)


def pdf_pedido_proveedor(lote) -> bytes:
    return pdf_pedido(_grupos(lote), lote.referencia or f'Lote #{lote.pk}', lote.creado_at)


def pdf_pedido(grupos, referencia, fecha) -> bytes:
    h = _HojaNeutra('Pedido', referencia, timezone.localtime(fecha), letter, '')
    if not grupos:
        h.vacio()
        return h.cerrar()
    total = sum(_grupo(h, base, color, tallas) for base, color, tallas in grupos)
    h.espacio(12 * mm)
    h.caja(MARGEN, h.y, h.util, 10 * mm, relleno=FONDO, barra=None)
    h.c.setFont(NEGRITA, 12)
    h.c.drawString(MARGEN + 6 * mm, h.y - 6.5 * mm, f'Total: {total} par{"es" if total != 1 else ""}')
    h.c.setFillColor(GRIS)
    h.c.setFont(FUENTE, 9)
    h.c.drawRightString(h.ancho - MARGEN - 4 * mm, h.y - 6.5 * mm,
                        f'{len(grupos)} modelo{"s" if len(grupos) != 1 else ""} / color')
    return h.cerrar()
