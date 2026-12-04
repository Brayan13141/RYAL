// Caso real (2026-12-03): Baileys 7.0.0-rc14 no registra `CB:status`. WhatsApp
// manda los estados de los contactos como stanzas <status> de primer nivel, el
// bot nunca les da ack y el servidor retiene TODO lo que entra a la sesión: los
// mensajes solo llegaban en bloque, marcados offline (`append`), en cada
// reconexión forzada por `stream:error <ack class="status">` (~cada 50 min), y
// el handler de messages.upsert los descartaba. Cero ventas registradas.
// Upstream: WhiskeySockets/Baileys#2858 (la 7.0.1 ya trae el handler).

const { instalarAckDeEstados } = require('./statusAck')
const { EventEmitter } = require('events')

function armarSock({ ackFalla = false } = {}) {
    const ws = new EventEmitter()
    const sendMessageAck = ackFalla
        ? jest.fn().mockRejectedValue(new Error('socket cerrado'))
        : jest.fn().mockResolvedValue(undefined)
    return { ws, sendMessageAck }
}

const nodoEstado = { tag: 'status', attrs: { id: 'AC214CFE', from: 'status@broadcast', type: 'media' } }

test('da ack a cada stanza <status> que llega', async () => {
    const sock = armarSock()
    const logger = { warn: jest.fn() }
    expect(instalarAckDeEstados(sock, logger)).toBe(true)

    sock.ws.emit('CB:status', nodoEstado)
    await new Promise(setImmediate)

    expect(sock.sendMessageAck).toHaveBeenCalledTimes(1)
    // ack sin código de error: un NACK deja la stanza pendiente igual
    expect(sock.sendMessageAck).toHaveBeenCalledWith(nodoEstado)
})

test('no instala nada si Baileys ya maneja CB:status (7.0.1+)', () => {
    const sock = armarSock()
    sock.ws.on('CB:status', () => {})
    expect(instalarAckDeEstados(sock, { warn: jest.fn() })).toBe(false)
    expect(sock.ws.listenerCount('CB:status')).toBe(1)
})

test('un ack que falla se registra y no tumba el proceso', async () => {
    const sock = armarSock({ ackFalla: true })
    const logger = { warn: jest.fn() }
    instalarAckDeEstados(sock, logger)

    sock.ws.emit('CB:status', nodoEstado)
    await new Promise(setImmediate)

    expect(logger.warn).toHaveBeenCalledTimes(1)
    expect(logger.warn.mock.calls[0][1]).toMatch(/ack/i)
})
