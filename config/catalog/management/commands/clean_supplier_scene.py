"""Management command: clean_supplier_scene

Borra el letrero de neón CAPVERSE (y cualquier otra aparición de la marca que
el OCR vea) en las escenas generadas por IA del proveedor, sin tocar el resto de
la imagen: RapidOCR encuentra cada aparición y el letrero entero se tapa con el
color de la pared, sin tocar el producto (u2net). Corre en la PC de Bryan, NO en
el servidor.
Spec: docs/superpowers/specs/2026-09-21-limpieza-escenas-proveedor-design.md

    PYTHONUTF8=1 ../venv/Scripts/python.exe manage.py clean_supplier_scene \\
        --manifiesto media/_review/manifiesto.txt [--solo ZA-486 --solo ...] \\
        [--overrides media/_review/overrides.json] [--solo-hojas]

No escribe en la BD ni en media/products/ o media/pending/: todo va a
media/_original/ (los originales bajados) y media/_review/ (resultados, estado
y hojas de contacto). Se puede cortar con Ctrl-C y retomar con el mismo comando.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Borra la palabra CAPVERSE de las escenas del proveedor, sin tocar el resto (local).'

    def add_arguments(self, parser):
        parser.add_argument('--manifiesto', required=True,
                            help='Archivo tipo|nombre|ruta generado con psql en el servidor.')
        parser.add_argument('--overrides',
                            help='JSON {nombre: "auto"|"manual"} que le gana al default.')
        parser.add_argument('--solo', action='append', default=[], metavar='NOMBRE',
                            help='Procesar sólo estos productos (repetible).')
        parser.add_argument('--solo-hojas', action='store_true',
                            help='No procesar: sólo regenerar las hojas de contacto.')

    def handle(self, *args, **opts):
        # Import perezoso: el servidor no tiene numpy/onnxruntime/rapidocr_onnxruntime
        # y no tiene por qué tenerlos.
        from catalog.image_cleanup import deteccion, runner, triage

        media_root = Path(settings.MEDIA_ROOT)
        try:
            entradas = runner.leer_manifiesto(opts['manifiesto'])
        except (OSError, runner.ManifiestoInvalido) as exc:
            raise CommandError(f'manifiesto: {exc}')

        if opts['solo']:
            pedidos = set(opts['solo'])
            entradas = [e for e in entradas if e.nombre in pedidos]
            faltan = pedidos - {e.nombre for e in entradas}
            if faltan:
                raise CommandError(f'no están en el manifiesto: {", ".join(sorted(faltan))}')

        overrides = None
        if opts['overrides']:
            try:
                overrides = triage.cargar_overrides(opts['overrides'])
            except (OSError, ValueError) as exc:
                raise CommandError(f'overrides: {exc}')

        estado_path = media_root / '_review' / 'estado.json'

        if not opts['solo_hojas']:
            self.stdout.write('Cargando OCR...')
            detector = deteccion.Detector()
            try:
                res = runner.correr(entradas, media_root=media_root, detectar=detector.detectar,
                                    estado_path=estado_path, overrides=overrides,
                                    log=self.stdout.write)
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING(
                    'Cortado. Volvé a correr el mismo comando: retoma donde quedó.'))
                return
            self.stdout.write('')
            for clave in ('ok', 'sin_marca', 'manual', 'descartada', 'error', 'sin_procesar'):
                self.stdout.write(f'{clave}: {res[clave]}')
            for motivo, n in sorted(res['motivos'].items()):
                self.stdout.write(f'  manual por {motivo}: {n}')
            if res['error']:
                self.stdout.write(self.style.WARNING(
                    'Hubo errores: volvé a correr el comando para reintentarlos.'))

        hojas = runner.generar_hojas(entradas, runner.cargar_estado(estado_path), media_root)
        self.stdout.write(f'\n{len(hojas)} hojas de contacto en {media_root / "_review" / "_hojas"}')
