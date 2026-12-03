// La versión de WA Web se pedía una sola vez al arrancar. El caso real
// (2026-11-30 ~23:57 UTC): WhatsApp dejó de aceptar `2.3000.1043857760` y los
// dos bots pasaron ~48 h reconectando cada 5 s con esa misma versión, todos
// rechazados con `405 Connection Failure`. Solo un reinicio pidió la nueva
// (`2.3000.1056491763`) y conectó al instante.
//
// Regla: ante un 405, volver a pedir la versión antes de reconectar (como
// mucho una vez por minuto, para no golpear GitHub en cada vuelta del bucle).

const { crearVersionWA, CODIGO_VERSION_RECHAZADA } = require('./waVersion')

const logger = { info: jest.fn(), warn: jest.fn() }
const vieja = [2, 3000, 1043857760]
const nueva = [2, 3000, 1056491763]

function armar({ respuestas, ahora = () => 0 }) {
    const fetchLatest = jest.fn()
    for (const r of respuestas) {
        if (r instanceof Error) fetchLatest.mockRejectedValueOnce(r)
        else fetchLatest.mockResolvedValueOnce({ version: r })
    }
    return { fetchLatest, wa: crearVersionWA({ fetchLatest, logger, ahora }) }
}

test('el código que dispara el refresco es 405', () => {
    expect(CODIGO_VERSION_RECHAZADA).toBe(405)
})

test('al arrancar pide la versión', async () => {
    const { wa } = armar({ respuestas: [vieja] })
    await wa.refrescar()
    expect(wa.actual()).toEqual(vieja)
})

test('un 405 vuelve a pedir la versión y se queda con la nueva', async () => {
    let t = 0
    const { fetchLatest, wa } = armar({ respuestas: [vieja, nueva], ahora: () => t })
    await wa.refrescar()
    t = 10 * 60 * 1000
    await wa.alCerrar(405)
    expect(fetchLatest).toHaveBeenCalledTimes(2)
    expect(wa.actual()).toEqual(nueva)
})

test('otros cierres (408, 428, 515) no piden la versión', async () => {
    let t = 0
    const { fetchLatest, wa } = armar({ respuestas: [vieja], ahora: () => t })
    await wa.refrescar()
    t = 10 * 60 * 1000
    for (const code of [408, 428, 515, undefined]) await wa.alCerrar(code)
    expect(fetchLatest).toHaveBeenCalledTimes(1)
    expect(wa.actual()).toEqual(vieja)
})

test('en un bucle de 405 pide la versión como mucho una vez por minuto', async () => {
    let t = 0
    const { fetchLatest, wa } = armar({ respuestas: [vieja, vieja, nueva], ahora: () => t })
    await wa.refrescar()                 // t=0: arranque
    for (let i = 1; i <= 11; i++) {      // 11 cierres cada 5 s: t = 5 s … 55 s
        t = i * 5000
        await wa.alCerrar(405)
    }
    expect(fetchLatest).toHaveBeenCalledTimes(1)
    t = 60 * 1000                         // ya pasó un minuto desde el arranque
    await wa.alCerrar(405)
    expect(fetchLatest).toHaveBeenCalledTimes(2)
    t = 120 * 1000
    await wa.alCerrar(405)
    expect(fetchLatest).toHaveBeenCalledTimes(3)
    expect(wa.actual()).toEqual(nueva)
})

test('si falla la consulta conserva la versión que tenía', async () => {
    let t = 0
    const { wa } = armar({ respuestas: [vieja, new Error('sin red')], ahora: () => t })
    await wa.refrescar()
    t = 10 * 60 * 1000
    await wa.alCerrar(405)
    expect(wa.actual()).toEqual(vieja)
    expect(logger.warn).toHaveBeenCalled()
})
