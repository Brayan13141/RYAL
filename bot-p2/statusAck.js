'use strict'

/**
 * Ack para las stanzas <status> de primer nivel.
 *
 * Baileys 7.0.0-rc14 no registra `CB:status`. WhatsApp manda los estados de
 * los contactos como <status> (no como <message from="status@broadcast">) y,
 * mientras uno queda sin ack, retiene todo lo que entra a la sesión. Los
 * mensajes solo llegaban en bloque en cada reconexión, marcados offline
 * (`append`), y messages.upsert los descartaba: el 2026-12-03 el 4451129186
 * pasó un día entero sin registrar una venta. Upstream: Baileys#2858.
 *
 * Si Baileys ya trae su propio handler (7.0.1+), no hace nada.
 *
 * @returns {boolean} true si instaló el handler.
 */
function instalarAckDeEstados(sock, logger) {
    if (sock.ws.listenerCount('CB:status') > 0) return false
    sock.ws.on('CB:status', (node) => {
        // Ack sin código de error: un NACK deja la stanza pendiente igual.
        sock.sendMessageAck(node).catch((err) => {
            logger.warn({ err: err?.message, id: node?.attrs?.id }, 'No se pudo dar ack a un <status>')
        })
    })
    return true
}

module.exports = { instalarAckDeEstados }
