def normalize_telefono(value):
    """Reduce un teléfono a sus últimos 10 dígitos.

    WhatsApp entrega el JID como '521'/'52' + 10 dígitos; en el panel se
    capturan formatos variados (espacios, +52, paréntesis). Normalizar a los
    últimos 10 dígitos hace que el lookup del bot coincida con lo guardado.
    """
    return ''.join(c for c in str(value) if c.isdigit())[-10:]


def telefono_mx_10(value):
    """Teléfono mexicano capturado a mano → 10 dígitos, o None si no lo es.

    Acepta espacios, guiones, paréntesis y el prefijo de país (52 o 521, con o
    sin '+'), que es como lo escribe la gente y como lo autollena el iPhone.
    A diferencia de normalize_telefono no recorta a ciegas: un número con
    dígitos de más o de menos se rechaza en vez de quedar mal guardado.
    """
    digits = ''.join(c for c in str(value) if c.isdigit())
    if len(digits) == 13 and digits.startswith('521'):
        digits = digits[3:]
    elif len(digits) == 12 and digits.startswith('52'):
        digits = digits[2:]
    return digits if len(digits) == 10 else None
