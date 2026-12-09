import datetime
from django import forms
from .models import Cliente, Pedido, Pago, Gasto
from .phone import normalize_telefono


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ['nombre', 'telefono', 'descuento', 'notas']
        widgets = {
            'notas': forms.Textarea(attrs={'rows': 3}),
        }

    def clean_telefono(self):
        telefono = normalize_telefono(self.cleaned_data['telefono'])
        if len(telefono) != 10:
            raise forms.ValidationError('El teléfono debe tener al menos 10 dígitos.')
        return telefono


class PedidoForm(forms.ModelForm):
    class Meta:
        model = Pedido
        fields = ['cliente', 'descripcion', 'costo_producto', 'precio_venta', 'envio', 'estado']
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 3}),
        }


class PagoForm(forms.ModelForm):
    class Meta:
        model = Pago
        fields = ['fecha', 'monto', 'metodo_pago', 'notas']
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fecha'].initial = datetime.date.today


class GastoForm(forms.ModelForm):
    class Meta:
        model = Gasto
        fields = ['fecha', 'descripcion', 'monto', 'categoria']
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fecha'].initial = datetime.date.today


from catalog.models import SUFIJOS_VIA, TipoArticulo, CodigoDescuento, Category
from .models import PedidoItem


class TipoArticuloForm(forms.ModelForm):
    class Meta:
        model = TipoArticulo
        fields = ['nombre', 'keywords', 'costo', 'padre', 'via', 'usa_tallas', 'colores', 'prefijo']
        widgets = {
            'colores': forms.CheckboxSelectMultiple,
            'keywords': forms.Textarea(attrs={'rows': 3, 'style': 'font-family:monospace'}),
        }
        help_texts = {
            'keywords': 'Palabras clave separadas por coma. Ej: gorra,cap,ny,la,za',
            'costo': 'Costo al proveedor en MXN (sin markup).',
            'padre': 'Solo para variantes: el modelo base al que pertenece.',
            'via': ('Solo para variantes de tenis: aéreo, marítimo o nacional. Si el costo ya '
                    'incluye el envío (gorras, Van Cleef…), déjalo vacío y usa stock por cantidad.'),
            'prefijo': '2 a 5 letras/números en mayúscula para el código del par (ej. JD4A).',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['padre'].queryset = TipoArticulo.objects.filter(
            padre__isnull=True).exclude(pk=self.instance.pk).order_by('nombre')
        # En una variante las keywords salen del modelo base (ver clean()).
        self.fields['keywords'].required = False
        self.fields['keywords'].help_text += (
            ' En una variante no se escriben: se generan desde las del modelo base '
            '(«jordan 4» → «jordan 4 aereo»).')
        # Los colores viven en el modelo base: colores_efectivos(), el alta, el
        # import y el bot leen solo de ahí. Al editar una variante se muestran
        # y se guardan los del base; si no, el color marcado aquí no aparece.
        self._base_de_variante = self.instance.padre if self.instance.padre_id else None
        if self._base_de_variante is not None:
            self.initial['colores'] = list(self._base_de_variante.colores.all())
            self.fields['colores'].help_text = (
                f'Se guardan en el modelo base «{self._base_de_variante.nombre}» '
                'y aplican a todas sus vías.')

    def clean(self):
        datos = super().clean()
        padre, via = datos.get('padre'), datos.get('via')
        if padre and via in SUFIJOS_VIA:
            # Lo escrito se ignora: el base es la única fuente (si no, se desfasan).
            datos['keywords'] = padre.keywords_para_via(via)
        elif not (datos.get('keywords') or '').strip() and 'keywords' not in self.errors:
            self.add_error('keywords', 'Este campo es requerido.')
        return datos

    def save(self, commit=True):
        tipo = super().save(commit=commit)
        if commit and tipo.padre_id:
            colores = self.cleaned_data.get('colores') or []
            base = tipo.padre
            if self._base_de_variante is not None and self._base_de_variante.pk == base.pk:
                # Edición: el form mostró los colores del base, así que manda el conjunto.
                base.colores.set(colores)
            else:
                # Variante nueva (o cambio de base): suma sin quitar lo que el base ya tenía.
                base.colores.add(*colores)
            tipo.colores.clear()
        return tipo


class CodigoDescuentoForm(forms.ModelForm):
    categoria_web = forms.ModelChoiceField(
        queryset=Category.objects.filter(parent__isnull=True).order_by('name'),
        required=False,
        empty_label='— Global (todas las categorías) —',
        help_text='(Web) Solo aplica a productos de esta categoría raíz.',
    )

    class Meta:
        model = CodigoDescuento
        fields = ['codigo', 'descripcion', 'descuento', 'tipo_descuento', 'canal',
                  'tipo_articulo', 'categoria_web',
                  'is_active', 'usos_max', 'valid_hasta']
        widgets = {
            'valid_hasta': forms.DateInput(attrs={'type': 'date'}),
            'codigo': forms.TextInput(attrs={
                'style': 'text-transform:uppercase',
                'placeholder': 'Dejar vacío para generar automáticamente',
            }),
            'descripcion': forms.TextInput(attrs={'placeholder': 'Ej. Descuento clientes mayoreo'}),
        }
        help_texts = {
            'codigo': 'Opcional — si se deja vacío se genera automáticamente (ej. RYAB12CD).',
            'tipo_articulo': '(Negocio) Solo aplica si el pedido contiene artículos de este tipo. No permitido en canal Web.',
            'categoria_web': '(Web) Solo aplica a productos de esta categoría raíz. No permitido en canal Negocio.',
        }

    def clean(self):
        cleaned = super().clean()
        canal         = cleaned.get('canal')
        tipo_articulo = cleaned.get('tipo_articulo')
        categoria_web = cleaned.get('categoria_web')

        if canal == 'web' and tipo_articulo:
            self.add_error('tipo_articulo', 'Canal Web no puede combinar con tipo de artículo (es exclusivo del negocio).')
        if canal == 'negocio' and categoria_web:
            self.add_error('categoria_web', 'Canal Negocio no puede combinar con categoría web.')
        if tipo_articulo and categoria_web:
            self.add_error('categoria_web', 'No puedes combinar tipo de artículo y categoría web en el mismo código.')

        return cleaned


class PedidoItemForm(forms.ModelForm):
    class Meta:
        model = PedidoItem
        fields = ['nombre_snapshot', 'cantidad', 'costo_unitario', 'precio_unitario']
        labels = {
            'nombre_snapshot': 'Descripción',
            'costo_unitario':  'Costo unitario (MXN)',
            'precio_unitario': 'Precio unitario (MXN)',
        }
        widgets = {
            'nombre_snapshot': forms.TextInput(attrs={'placeholder': 'Ej. Gorra NY talla única'}),
            'costo_unitario':  forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
            'precio_unitario': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
        }

    def clean(self):
        datos = super().clean()
        item = self.instance
        # Un ítem con pares del inventario ligados se corrige quitando el par, no editando a mano.
        if item.pk and item.pares.exists():
            cambio_nombre = 'nombre_snapshot' in datos and datos['nombre_snapshot'] != item.nombre_snapshot
            baja_cantidad = 'cantidad' in datos and datos['cantidad'] < item.pares.count()
            if cambio_nombre or baja_cantidad:
                raise forms.ValidationError(
                    'Este ítem tiene pares del inventario; usa Quitar par en el pedido.')
        return datos
