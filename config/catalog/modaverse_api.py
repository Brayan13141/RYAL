# -*- coding: utf-8 -*-
"""Cliente de la API de modaverse.vip.

El detalle de producto sigue siendo público, pero desde ~2026-12-09 los precios
exigen sesión: `/pricing/quotes` responde USER_NOT_Token sin el header
X-Access-Token. `new_session_client()` inicia sesión con MODAVERSE_USER /
MODAVERSE_PASSWORD del entorno; el cliente HTTP sigue separado del armador del
carrito.
"""
import os
from decimal import Decimal, InvalidOperation

import httpx

API_BASE = 'https://api.modaverse.vip/kkd_boot'
TIMEOUT  = 20.0

HEADERS = {
    'Content-Type': 'application/json',
    'Referer':      'https://www.modaverse.vip/',
    'Origin':       'https://www.modaverse.vip',
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/124.0.0.0 Safari/537.36'
    ),
}

# Un 'success: false' con alguna de estas palabras no es "no existe el producto",
# es "la API dejó de ser pública".
_AUTH_HINTS = ('token', 'login', 'auth', 'unauthorized', 'forbidden', '登录', '未登录')


class ModaverseUnavailable(RuntimeError):
    """La API no respondió, o dejó de ser pública (auth, challenge, caída)."""


def new_client() -> httpx.Client:
    return httpx.Client(headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)


def get_product(pid: str, client=None) -> dict | None:
    """Detalle del producto por productId.

    Devuelve el dict del producto, o None si la API dice que no existe.
    Lanza ModaverseUnavailable si la API no está accesible.
    """
    own = client is None
    c = client or new_client()
    try:
        resp = _post_with_retry(c, '/product/getProductById', {'productId': pid})
    finally:
        if own:
            c.close()

    try:
        data = resp.json()
    except ValueError:
        # HTML donde debería haber JSON: pantalla de login o challenge.
        raise ModaverseUnavailable(
            f'La API respondió algo que no es JSON (HTTP {resp.status_code}). '
            f'Es probable que ya no sea pública.'
        )

    if not data.get('success'):
        msg = str(data.get('message') or '')
        if any(h in msg.lower() for h in _AUTH_HINTS):
            raise ModaverseUnavailable(f'La API rechazó la consulta: {msg}')
        return None

    return data.get('data') or None


def _post_with_retry(client, path: str, payload: dict):
    url = API_BASE + path
    ultimo = None
    for intento in (1, 2):
        try:
            resp = client.post(url, json=payload)
        except httpx.HTTPError as exc:
            ultimo = f'{type(exc).__name__}: {exc}'
            continue
        if resp.status_code in (401, 403):
            raise ModaverseUnavailable(
                f'La API devolvió HTTP {resp.status_code}: ya no es pública o exige token.'
            )
        if resp.status_code == 429:
            # Rate limit, no "no existe": si lo tratáramos como éxito con
            # success=false, un bloqueo temporal se confundiría con un
            # producto faltante y el carrito quedaría incompleto sin avisar.
            raise ModaverseUnavailable(
                'La API devolvió HTTP 429: está limitando la tasa de peticiones.'
            )
        if resp.status_code >= 500:
            ultimo = f'HTTP {resp.status_code}'
            continue
        return resp
    raise ModaverseUnavailable(f'La API no respondió tras 2 intentos ({ultimo}).')


_LOTE_COTIZACION = 100


class CotizacionFallida(ModaverseUnavailable):
    """Modaverse no cotizó un renglón; `indice` es su posición en la lista pedida."""

    def __init__(self, indice: int, mensaje: str):
        super().__init__(mensaje)
        self.indice = indice


def new_session_client() -> httpx.Client:
    """Cliente con sesión iniciada (header X-Access-Token).

    Lanza ModaverseUnavailable si faltan las credenciales o el login falla; el
    mensaje nunca incluye la contraseña.
    """
    from catalog.modaverse import ModaverseLoginError, modaverse_login
    client = new_client()
    try:
        token = modaverse_login(
            client, API_BASE,
            os.environ.get('MODAVERSE_USER'), os.environ.get('MODAVERSE_PASSWORD'),
        )
    except (ModaverseLoginError, httpx.HTTPError, ValueError) as exc:
        client.close()
        raise ModaverseUnavailable(str(exc)) from exc
    client.headers['X-Access-Token'] = token
    return client


def cotizar(renglones: list, client) -> list:
    """Precio unitario de hoy (Decimal, MXN) de cada (productId, specificationIds).

    Mismo orden que `renglones`, en lotes de 100 como el carrito de Modaverse.
    Lanza ModaverseUnavailable si la respuesta no es exitosa y CotizacionFallida
    si un renglón viene con error o sin precio.
    """
    precios = []
    for inicio in range(0, len(renglones), _LOTE_COTIZACION):
        lote = renglones[inicio:inicio + _LOTE_COTIZACION]
        resp = client.post(API_BASE + '/pricing/quotes', json={
            'currency': 'MXN',
            'items': [{'productId': pid, 'specificationIds': list(specs)} for pid, specs in lote],
        })
        try:
            data = resp.json()
        except ValueError:
            raise ModaverseUnavailable('La cotización de Modaverse no respondió JSON.')
        if not data.get('success'):
            raise ModaverseUnavailable(f'Modaverse rechazó la cotización: {data.get("message")}')
        cotizaciones = data.get('data') or []
        if len(cotizaciones) != len(lote):
            raise ModaverseUnavailable('Modaverse devolvió una cotización incompleta.')
        for desfase, q in enumerate(cotizaciones):
            indice = inicio + desfase
            if q.get('error'):
                raise CotizacionFallida(indice, f'Modaverse no cotizó el renglón: {q["error"]}')
            try:
                precio = Decimal(str(q.get('unitPrice')))
            except (InvalidOperation, TypeError, ValueError):
                precio = None
            if precio is None or not precio.is_finite() or precio <= 0:
                raise CotizacionFallida(indice, 'Modaverse no dio precio para el renglón.')
            precios.append(precio)
    return precios
