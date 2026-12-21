"""Limpieza de fotos del proveedor: borra el letrero CAPVERSE sin tocar el resto.

Ver docs/superpowers/specs/2026-09-21-limpieza-escenas-proveedor-design.md.
rapidocr_onnxruntime, rembg y scipy sólo se importan donde se usan
(deteccion.Detector, producto.Silueta y las funciones de relleno): el servidor
no tiene esas dependencias y no tiene por qué tenerlas.
"""