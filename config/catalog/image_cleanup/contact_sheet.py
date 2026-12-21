"""Hojas de contacto: revisar cientos de imágenes en unos pocos vistazos."""
from PIL import Image, ImageDraw, ImageOps

ALTO_ETIQUETA = 18


def hojas_de_contacto(items, por_hoja=24, columnas=6, celda=300):
    """items: [(etiqueta, ruta_imagen)]. `ruta_imagen` puede ser una ruta (se
    abre con Image.open) o ya una PIL.Image en memoria (p. ej. un collage
    antes|después ya compuesto). Una imagen que no abre no rompe la hoja."""
    hojas = []
    for inicio in range(0, len(items), por_hoja):
        lote = items[inicio:inicio + por_hoja]
        filas = -(-len(lote) // columnas)
        hoja = Image.new('RGB', (columnas * celda, filas * celda), (20, 20, 20))
        dibujo = ImageDraw.Draw(hoja)
        for k, (etiqueta, ruta) in enumerate(lote):
            x, y = (k % columnas) * celda, (k // columnas) * celda
            try:
                if isinstance(ruta, Image.Image):
                    miniatura = ruta.convert('RGB')
                else:
                    # M3: las miniaturas de revisar/sin_marca abren el
                    # original crudo, sin normalizar todavía -a diferencia de
                    # los collages 'ok', que ya vienen transpuestos.
                    with Image.open(ruta) as im:
                        miniatura = ImageOps.exif_transpose(im).convert('RGB')
                miniatura.thumbnail((celda, celda - ALTO_ETIQUETA))
                hoja.paste(miniatura, (x, y + ALTO_ETIQUETA))
            except Exception:
                etiqueta = f'{etiqueta} (sin imagen)'
            dibujo.rectangle([x, y, x + celda - 1, y + ALTO_ETIQUETA - 1], fill=(0, 0, 0))
            dibujo.text((x + 4, y + 3), etiqueta[:48], fill=(255, 230, 0))
        hojas.append(hoja)
    return hojas
