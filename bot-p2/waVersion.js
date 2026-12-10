// Versión de WA Web que se le pasa a makeWASocket.
//
// Se pide al arrancar y otra vez cada vez que WhatsApp rechaza la conexión con
// 405: eso pasa cuando la versión que traía el proceso quedó vieja, y reconectar
// con la misma no sirve de nada (2026-11-30: ~48 h en bucle 405 hasta reiniciar).
// En un bucle de 405 se consulta como mucho una vez por minuto.
//
// `fuentes` se prueban en orden (GitHub de Baileys, después web.whatsapp.com).
// Las funciones de Baileys NO lanzan al fallar: devuelven la versión con la que
// se compiló el paquete con `isLatest: false`. Esa NO es una respuesta: el
// 2026-12-06 se aceptó como buena y los bots pasaron ~10 h en bucle 405.

const CODIGO_VERSION_RECHAZADA = 405
const MIN_ENTRE_CONSULTAS_MS = 60 * 1000

function esVersion(v) {
    return Array.isArray(v) && v.length === 3 && v.every(Number.isInteger)
}

function crearVersionWA({ fuentes, logger, ahora = Date.now }) {
    let version
    let ultimaConsulta = -Infinity

    // Devuelve la versión de la primera fuente que responda de verdad, o null.
    async function consultar() {
        const fallos = []
        for (const fuente of fuentes) {
            try {
                const r = await fuente()
                if (r && r.isLatest === true && esVersion(r.version)) return r.version
                fallos.push(r?.error?.message || 'respuesta sin versión vigente')
            } catch (e) {
                fallos.push(e.message)
            }
        }
        logger.warn({ fallos }, version
            ? 'No se pudo obtener la versión de WA — sigo con la que tenía'
            : 'No se pudo obtener la versión de WA — uso la default')
        return null
    }

    async function refrescar() {
        ultimaConsulta = ahora()
        const nueva = await consultar()
        if (!nueva) return version
        if (version && nueva.join('.') !== version.join('.')) {
            logger.info({ antes: version.join('.'), ahora: nueva.join('.') }, 'Versión de WA Web actualizada')
        } else {
            logger.info({ waVersion: nueva.join('.') }, 'Versión de WA Web')
        }
        version = nueva
        return version
    }

    async function alCerrar(code) {
        if (code !== CODIGO_VERSION_RECHAZADA) return
        if (ahora() - ultimaConsulta < MIN_ENTRE_CONSULTAS_MS) return
        await refrescar()
    }

    return { actual: () => version, refrescar, alCerrar }
}

module.exports = { crearVersionWA, CODIGO_VERSION_RECHAZADA, MIN_ENTRE_CONSULTAS_MS }
