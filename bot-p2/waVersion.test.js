// La versión de WA Web se pedía una sola vez al arrancar. El caso real
// (2026-11-30 ~23:57 UTC): WhatsApp dejó de aceptar `2.3000.1043857760` y los
// dos bots pasaron ~48 h reconectando cada 5 s con esa misma versión, todos
// rechazados con `405 Connection Failure`. Solo un reinicio pidió la nueva
// (`2.3000.1056491763`) y conectó al instante.
//
// Regla: ante un 405, volver a pedir la versión antes de reconectar (como
// mucho una vez por minuto, para no golpear GitHub en cada vuelta del bucle).
//
// Segundo caso real (2026-12-06, 08:50 → 18:48 UTC, ~10 h sin ventas): las
// funciones de Baileys NO lanzan cuando fallan. Devuelven la versión con la
// que se compiló el paquete (`2.3000.1043857760` en 7.0.0-rc14) con
// `isLatest: false` y el error dentro. Se aceptaba como buena: el bot
// arrancó con una versión que WhatsApp ya rechazaba, y cada refresco por 405
// volvía a "conseguir" la misma. Regla: solo cuenta una respuesta con
// `isLatest: true`; si una fuente falla se prueba la siguiente.

const { crearVersionWA, CODIGO_VERSION_RECHAZADA } = require('./waVersion')

const logger = { info: jest.fn(), warn: jest.fn() }
const vieja = [2, 3000, 1043857760]
const nueva = [2, 3000, 1056491763]
const deFabrica = [2, 3000, 1043857760]

const ok = (version) => ({ version, isLatest: true })
// Lo que devuelve Baileys cuando la consulta falla: no lanza.
const respaldoDeBaileys = (mensaje = 'Failed to fetch') => ({
    version: deFabrica, isLatest: false, error: new Error(mensaje),
})

function fuenteCon(respuestas) {
    const fuente = jest.fn()
    for (const r of respuestas) {
        if (r instanceof Error) fuente.mockRejectedValueOnce(r)
        else fuente.mockResolvedValueOnce(Array.isArray(r) ? ok(r) : r)
    }
    return fuente
}

function armar({ respuestas, ahora = () => 0 }) {
    const fetchLatest = fuenteCon(respuestas)
    return { fetchLatest, wa: crearVersionWA({ fuentes: [fetchLatest], logger, ahora }) }
}

beforeEach(() => jest.clearAllMocks())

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

test('si la consulta lanza conserva la versión que tenía', async () => {
    let t = 0
    const { wa } = armar({ respuestas: [vieja, new Error('sin red')], ahora: () => t })
    await wa.refrescar()
    t = 10 * 60 * 1000
    await wa.alCerrar(405)
    expect(wa.actual()).toEqual(vieja)
    expect(logger.warn).toHaveBeenCalled()
})

// --- 2026-12-06: el respaldo de Baileys no es una versión ---------------------

test('el respaldo de Baileys (isLatest: false) no pisa la versión buena', async () => {
    let t = 0
    const { wa } = armar({ respuestas: [nueva, respaldoDeBaileys()], ahora: () => t })
    await wa.refrescar()
    t = 10 * 60 * 1000
    await wa.alCerrar(405)
    expect(wa.actual()).toEqual(nueva)
})

test('si la primera fuente devuelve el respaldo, usa la segunda', async () => {
    const github = fuenteCon([respaldoDeBaileys()])
    const whatsapp = fuenteCon([nueva])
    const wa = crearVersionWA({ fuentes: [github, whatsapp], logger })
    await wa.refrescar()
    expect(whatsapp).toHaveBeenCalledTimes(1)
    expect(wa.actual()).toEqual(nueva)
})

test('si la primera fuente lanza, usa la segunda', async () => {
    const github = fuenteCon([new Error('ECONNRESET')])
    const whatsapp = fuenteCon([nueva])
    const wa = crearVersionWA({ fuentes: [github, whatsapp], logger })
    await wa.refrescar()
    expect(wa.actual()).toEqual(nueva)
})

test('si la primera fuente responde, no consulta la segunda', async () => {
    const github = fuenteCon([nueva])
    const whatsapp = fuenteCon([vieja])
    const wa = crearVersionWA({ fuentes: [github, whatsapp], logger })
    await wa.refrescar()
    expect(whatsapp).not.toHaveBeenCalled()
    expect(wa.actual()).toEqual(nueva)
})

test('al arrancar sin ninguna fuente buena no inventa versión (Baileys usa la suya)', async () => {
    const wa = crearVersionWA({
        fuentes: [fuenteCon([respaldoDeBaileys()]), fuenteCon([respaldoDeBaileys()])], logger,
    })
    await wa.refrescar()
    expect(wa.actual()).toBeUndefined()
})

test('el motivo del fallo queda en el log', async () => {
    const wa = crearVersionWA({
        fuentes: [fuenteCon([respaldoDeBaileys('Too Many Requests')])], logger,
    })
    await wa.refrescar()
    const textos = JSON.stringify(logger.warn.mock.calls)
    expect(textos).toContain('Too Many Requests')
})
