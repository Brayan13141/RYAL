"""Sugerencias de resurtido de tenis.

Por modelo base + color + talla, dos números:
- Vendidos: lo vendido desde el último lote que trajo esa combinación (tope 8 semanas).
- Por ritmo: lo que hace falta para aguantar hasta que llegue el pedido (semanas de llegada
  de la vía + 1 de colchón), menos lo que ya hay en stock y en camino.
El sugerido es el mayor de los dos. Aéreo y marítimo son el mismo producto: se suman.
"""
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from django.db.models import Count, Max, Min, Q
from django.utils import timezone

from catalog.models import TipoArticulo
from inventario.models import CALIDAD_DE_VIA, VIAS, Color, Par, TallaCalzado, TarifaFlete

VENTANA_SEMANAS = 8
COLCHON_SEMANAS = 1


@dataclass
class Fila:
    color: Color
    talla: TallaCalzado
    en_stock: int
    por_recibir: int
    vendidos: int
    por_ritmo: int
    sugerido: int
    pedir: int | None = None  # lo que sale en la celda: lo sugerido, o lo del borrador

    def __post_init__(self):
        if self.pedir is None:
            self.pedir = self.sugerido


@dataclass
class ModeloSugerido:
    base: TipoArticulo
    precio: Decimal | None
    precio_via: str | None
    filas: list[Fila] = field(default_factory=list)


def vias_de_calidad(via: str) -> list[str]:
    """La vía primero y luego las demás de su misma calidad (aéreo ↔ marítimo)."""
    calidad = CALIDAD_DE_VIA[via]
    return [via] + [v for v in VIAS if v != via and CALIDAD_DE_VIA.get(v) == calidad]


def _tenis(vias):
    """Pares de variantes con tallas de esas vías (nunca stock por cantidad)."""
    return Par.objects.filter(
        tipo__padre__isnull=False, tipo__via__in=vias, tipo__usa_tallas=True,
        tipo__padre__stock_por_cantidad=False)


def _precios(base_ids, via):
    """{base_id: (precio, vía)} con el último precio real del proveedor: primero la vía
    pedida y, si no hay, la otra de la misma calidad. Nunca se inventa."""
    orden = vias_de_calidad(via)
    filas = (Par.objects.filter(
        tipo__padre_id__in=base_ids, tipo__via__in=orden, precio_proveedor__isnull=False)
        .order_by('-lote__creado_at', '-pk')
        .values_list('tipo__padre_id', 'tipo__via', 'precio_proveedor'))
    por_via = {}
    for base_id, v, precio in filas:
        por_via.setdefault((base_id, v), precio)
    resultado = {}
    for base_id in base_ids:
        resultado[base_id] = next(
            ((por_via[(base_id, v)], v) for v in orden if (base_id, v) in por_via),
            (None, None))
    return resultado


def ultimo_precio(base: TipoArticulo, via: str) -> tuple[Decimal | None, str | None]:
    return _precios([base.pk], via)[base.pk]


def sugerencias(via: str, *, ahora: datetime | None = None) -> list[ModeloSugerido]:
    tarifa = TarifaFlete.objects.filter(via=via).first()
    if tarifa is None:
        raise ValueError(f'No hay tarifa de flete para la vía {VIAS.get(via, via)}.')
    ahora = ahora or timezone.now()
    inicio = ahora - timedelta(weeks=VENTANA_SEMANAS)
    cobertura = tarifa.semanas_llegada + COLCHON_SEMANAS
    vias = vias_de_calidad(via)
    llave = ('tipo__padre_id', 'color_id', 'talla_id')
    lote_vivo = Q(lote__cancelado_at__isnull=True)

    agregados = (_tenis(vias).exclude(estado=Par.Estado.ANULADO).values(*llave).annotate(
        en_stock=Count('pk', filter=Q(estado=Par.Estado.EN_STOCK)),
        por_recibir=Count('pk', filter=Q(estado=Par.Estado.POR_RECIBIR) & lote_vivo),
        vendidos_ventana=Count(
            'pk', filter=Q(estado=Par.Estado.VENDIDO, vendido_at__gte=inicio)),
        ultimo=Max('lote__creado_at', filter=lote_vivo),
        primero=Min('lote__creado_at', filter=lote_vivo)))
    # Fechas de venta de la ventana: "Vendidos" cuenta desde un corte distinto por fila.
    ventas = {}
    for *k, cuando in (_tenis(vias).filter(estado=Par.Estado.VENDIDO, vendido_at__gte=inicio)
                       .values_list(*llave, 'vendido_at')):
        ventas.setdefault(tuple(k), []).append(cuando)

    # Colores que siguen en cada modelo: uno quitado ya no se pide (y el alta lo rechazaría).
    asignados = set(TipoArticulo.colores.through.objects.values_list(
        'tipoarticulo_id', 'color_id'))

    crudas = []
    for a in agregados:
        if not (a['vendidos_ventana'] or a['en_stock'] or a['por_recibir']):
            continue
        if a['ultimo'] is None:
            continue
        if (a['tipo__padre_id'], a['color_id']) not in asignados:
            continue
        k = (a['tipo__padre_id'], a['color_id'], a['talla_id'])
        desde = max(a['ultimo'], inicio)
        vendidos = sum(1 for c in ventas.get(k, ()) if c >= desde)
        dias = Fraction((ahora - a['primero']).days, 7)
        semanas = min(max(dias, Fraction(1)), Fraction(VENTANA_SEMANAS))
        ritmo = Fraction(a['vendidos_ventana']) / semanas
        por_ritmo = max(0, math.ceil(ritmo * cobertura) - a['en_stock'] - a['por_recibir'])
        crudas.append((k, a['en_stock'], a['por_recibir'], vendidos, por_ritmo))

    if not crudas:
        return []
    bases = TipoArticulo.objects.in_bulk({k[0] for k, *_ in crudas})
    colores = Color.objects.in_bulk({k[1] for k, *_ in crudas})
    tallas = TallaCalzado.objects.in_bulk({k[2] for k, *_ in crudas})
    precios = _precios(list(bases), via)

    modelos = {}
    for (base_id, color_id, talla_id), en_stock, por_recibir, vendidos, por_ritmo in crudas:
        m = modelos.get(base_id)
        if m is None:
            precio, precio_via = precios[base_id]
            m = modelos[base_id] = ModeloSugerido(bases[base_id], precio, precio_via)
        m.filas.append(Fila(
            color=colores[color_id], talla=tallas[talla_id], en_stock=en_stock,
            por_recibir=por_recibir, vendidos=vendidos, por_ritmo=por_ritmo,
            sugerido=max(vendidos, por_ritmo)))
    for m in modelos.values():
        m.filas.sort(key=lambda f: (
            f.sugerido == 0, f.color.nombre, f.talla.orden, f.talla.mx_cm))
    return sorted(modelos.values(), key=lambda m: m.base.nombre.lower())
