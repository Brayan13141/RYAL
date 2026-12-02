import io
import struct
import uuid

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from PIL import Image, ImageOps, UnidentifiedImageError

LADO_MAXIMO = 800
MAX_PIXELES = 60_000_000
ERROR = 'Sube una foto JPG, PNG o WEBP'


def reducir_foto(archivo):
    """Endereza (EXIF), reduce a 800 px de lado mayor y devuelve un JPEG."""
    try:
        img = Image.open(archivo, formats=['JPEG', 'PNG', 'WEBP'])
        if img.width * img.height > MAX_PIXELES:  # antes de decodificar un solo píxel
            raise ValueError(ERROR)
        img.draft('RGB', (2 * LADO_MAXIMO, 2 * LADO_MAXIMO))  # JPEG: decodifica a escala reducida
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            img = img.convert('RGBA')
            fondo = Image.new('RGB', img.size, (255, 255, 255))
            fondo.paste(img, mask=img.getchannel('A'))
            img = fondo
        else:
            img = img.convert('RGB')
    except (UnidentifiedImageError, OSError, EOFError, struct.error, ValueError,
            Image.DecompressionBombError):
        raise ValueError(ERROR)
    img.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=85)
    return ContentFile(buf.getvalue(), name=f'{uuid.uuid4().hex}.jpg')


def _validar(tipo, color):
    if tipo.padre_id:
        raise ValueError('La foto va en el modelo base, no en la variante.')
    if color is not None and not tipo.colores.filter(pk=color.pk).exists():
        raise ValueError(f'El color «{color.nombre}» no está asignado a {tipo.nombre}.')


def _borrar_al_confirmar(storage, nombre):
    if nombre:
        transaction.on_commit(lambda: storage.delete(nombre))


def poner_foto(tipo, color, archivo):
    """Guarda `archivo` (ya reducido) como foto del modelo o de un color; borra la anterior."""
    from inventario.models import FotoColor
    _validar(tipo, color)
    with transaction.atomic():
        if color is None:
            campo = tipo.foto
            viejo = campo.name if campo else None
            campo.save(archivo.name, archivo, save=False)
            tipo.save(update_fields=['foto'])
        else:
            fc = FotoColor.objects.filter(tipo=tipo, color=color).first()
            viejo = fc.imagen.name if fc and fc.imagen else None
            if fc is None:
                fc = FotoColor(tipo=tipo, color=color)
            campo = fc.imagen
            campo.save(archivo.name, archivo, save=False)
            fc.save()
        _borrar_al_confirmar(campo.storage, viejo)
    return campo


def quitar_foto(tipo, color):
    """Quita la foto del modelo o de un color, si la hay, y borra su archivo."""
    from inventario.models import FotoColor
    _validar(tipo, color)
    with transaction.atomic():
        if color is None:
            if not tipo.foto:
                return
            storage, viejo = tipo.foto.storage, tipo.foto.name
            tipo.foto = ''
            tipo.save(update_fields=['foto'])
        else:
            fc = FotoColor.objects.filter(tipo=tipo, color=color).first()
            if fc is None:
                return
            storage, viejo = fc.imagen.storage, fc.imagen.name
            fc.delete()
        _borrar_al_confirmar(storage, viejo)


def modelos_inventario():
    """Modelos base del inventario: con variantes, colores, tallas o stock por cantidad."""
    from catalog.models import TipoArticulo
    return (TipoArticulo.objects
            .filter(padre__isnull=True)
            .filter(Q(variantes__isnull=False) | Q(colores__isnull=False)
                    | Q(usa_tallas=True) | Q(stock_por_cantidad=True))
            .distinct().order_by('nombre')
            .prefetch_related('colores', 'fotos_color'))


def resumen_fotos(tipo):
    """Estado de fotos de un modelo con los datos ya cargados (sin consultas si hay prefetch)."""
    asignados = {c.pk for c in tipo.colores.all()}
    con_foto = sum(1 for fc in tipo.fotos_color.all() if fc.color_id in asignados)
    from inventario.models import portada
    foto, color = portada(tipo, en_disco=False)
    return {
        'clase': 'gorras' if tipo.stock_por_cantidad else 'tenis',
        # Con foto = la propia o, si no tiene, la del primer color con foto (ver portada).
        'tiene_foto': foto is not None,
        'foto_propia': bool(tipo.foto),
        'portada_url': foto.url if foto is not None else None,
        'portada_color': color.nombre if color is not None else None,
        'colores_total': len(asignados),
        'colores_con_foto': con_foto,
        'faltan_colores': con_foto < len(asignados),
    }
