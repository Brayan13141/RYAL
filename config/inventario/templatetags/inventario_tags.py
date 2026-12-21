from django import template

register = template.Library()

ICONOS_VIA = {'aereo': 'bi-airplane', 'maritimo': 'bi-water', 'nacional': 'bi-truck'}


@register.filter
def via_icono(via):
    """Clase de Bootstrap Icons de la vía: avión, barco o camión (MODA IA, nacional)."""
    return ICONOS_VIA.get(via, 'bi-box-seam')


@register.filter
def talla_num(valor):
    """Talla sin ceros sobrantes (26.0 -> 26); vacía -> '—'."""
    if valor is None:
        return '—'
    from inventario.models import fmt_talla
    return fmt_talla(valor)


@register.filter
def via_nombre(via):
    """'maritimo' -> 'marítimo' (en minúsculas, para leyendas)."""
    from inventario.models import VIAS
    return VIAS.get(via, via or '').lower()
