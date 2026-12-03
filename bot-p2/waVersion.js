// Versión de WA Web que se le pasa a makeWASocket.
//
// Se pide al arrancar y otra vez cada vez que WhatsApp rechaza la conexión con
// 405: eso pasa cuando la versión que traía el proceso quedó vieja, y reconectar
// con la misma no sirve de nada (2026-11-30: ~48 h en bucle 405 hasta reiniciar).
// En un bucle de 405 se consulta como mucho una vez por minuto.

const CODIGO_VERSION_RECHAZADA = 405
const MIN_ENTRE_CONSULTAS_MS = 60 * 1000

function crearVersionWA({ fetchLatest, logger, ahora = Date.now }) {
    let version
    let ultimaConsulta = -Infinity

    async function refrescar() {
        ultimaConsulta = ahora()
        try {
            const nueva = (await fetchLatest()).version
            if (version && nueva.join('.') !== version.join('.')) {
                logger.info({ antes: version.join('.'), ahora: nueva.join('.') }, 'Versión de WA Web actualizada')
            } else {
                logger.info({ waVersion: nueva.join('.') }, 'Versión de WA Web')
            }
            version = nueva
        } catch (e) {
            logger.warn({ err: e.message }, version
                ? 'No se pudo obtener la versión de WA — sigo con la que tenía'
                : 'No se pudo obtener la versión de WA — uso la default')
        }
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
