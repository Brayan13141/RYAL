#!/bin/bash
# Watchdog de actividad (liveness) para los bots de WEB_RYAL.
# Corre cada 5 min via systemd timer (watchdog-liveness.timer). Reinicia un
# bot (stop -> pausa 15s -> start) y avisa por WhatsApp en dos casos:
#
#  1. BUCLE DE 405: muchos `"code":405` en los ultimos 10 min y siguen
#     saliendo en los ultimos 2. WhatsApp rechaza la version de WA Web del
#     proceso. Incidentes: 2026-07-29, 2026-11-30 (~48 h) y 2026-12-06
#     (~10 h). El bucle escribe una linea cada 5-10 s, asi que la regla de
#     silencio (2) NUNCA lo veia. Un 405 suelto es normal: el bot vuelve a
#     pedir la version (bot/waVersion.js) y reconecta; por eso el umbral.
#  2. SILENCIO: ninguna linea nueva en journalctl en SILENCE_THRESHOLD_SEC,
#     aunque systemd lo marque `active` (incidente 2026-07-29).
#
# Complementa (no reemplaza) watchdog-persona2.sh, especifico para tormentas
# sostenidas de Bad MAC.
#
# La pausa de 15s (en vez de un `restart` directo o una pausa de 5s) es
# deliberada: el 2026-07-29 se midio que un restart con pausa de 5s
# volvio a colgarse en <1 min, y uno con pausa de 30s quedo estable -- ver
# _context/projects/web-ryal.md para el detalle del incidente.
#
# Versionado en el repo desde 2026-12-08 (antes vivia solo en el servidor).
# Tests: bash tests_watchdog/watchdog-liveness.test.sh

set -uo pipefail

SERVICES="bot-persona1 bot-persona2"
# 2026-08-11: el umbral estaba en 900 (15 min) y provocaba ~52 restarts/dia
# autoinfligidos en bot-persona2 y ~28 en bot-persona1. Causa: el bot corre con
# logger pino nivel warn, o sea un bot SANO Y OCIOSO no escribe NADA en el journal;
# el watchdog leia ese silencio normal como muerte. Mitigacion: umbral a 6h.
SILENCE_THRESHOLD_SEC=21600    # 6h sin ninguna linea de log = sospechoso
UMBRAL_405=20                  # "code":405 en los ultimos 10 min (bucle: ~70-120)
UMBRAL_405_RECIENTE=3          # ...y que SIGA pasando: al menos 3 en los ultimos 2 min
RESTART_PAUSE_SEC=15
COOLDOWN_SECONDS=1200           # no reiniciar el mismo servicio mas de 1 vez cada 20 min
# Endpoints de aviso en orden: persona1 y persona2. Si el bot en problemas es el
# dueno del primero, ese no puede mandar nada; se prueba el siguiente.
NOTIFY_URLS="http://127.0.0.1:8952/notify http://127.0.0.1:8953/notify"

# Inyectables para los tests.
STATE_DIR="${STATE_DIR:-/root/app}"
now="${NOW:-$(date +%s)}"

contar_405() {  # contar_405 <servicio> <desde>
    journalctl -u "$1" --since "$2" -o cat 2>/dev/null | grep -ac '"code":405' || true
}

notificar() {
    local msg="$1" url
    for url in $NOTIFY_URLS; do
        curl -sf -m 15 -X POST "$url" -H 'Content-Type: application/json' \
            -d "{\"message\":\"${msg}\"}" > /dev/null 2>&1 && return 0
    done
    return 0
}

for svc in $SERVICES; do
    # Si esta parado a proposito (ej. esperando re-login QR manual), no tocar.
    systemctl is-active --quiet "$svc" || continue

    msg=""
    n405=$(contar_405 "$svc" "-10 min")
    n405_reciente=$(contar_405 "$svc" "-2 min")

    if [ "$n405" -ge "$UMBRAL_405" ] && [ "$n405_reciente" -ge "$UMBRAL_405_RECIENTE" ]; then
        msg="ALERTA watchdog-liveness: ${svc} en bucle de 405 (${n405} rechazos de WhatsApp en 10 min, ${n405_reciente} en los ultimos 2). Mientras dure no registra nada. Reiniciado automaticamente (stop -> pausa ${RESTART_PAUSE_SEC}s -> start). Verificar en el log la Version de WA Web y que diga Bot conectado."
    else
        last_line=$(journalctl -u "$svc" -n 1 -o short-unix 2>/dev/null | awk '{print $1}')
        [ -z "$last_line" ] && continue
        last_ts=${last_line%.*}
        silence=$(( now - last_ts ))
        [ "$silence" -lt "$SILENCE_THRESHOLD_SEC" ] && continue
        msg="ALERTA watchdog-liveness: ${svc} sin actividad en journalctl por ~$(( silence / 60 )) min (systemd lo marcaba active pero no servia nada). Reiniciado automaticamente (stop -> pausa ${RESTART_PAUSE_SEC}s -> start). Verificar que reconecto bien."
    fi

    state_file="${STATE_DIR}/.watchdog_liveness_last_restart_${svc}"
    last_restart=0
    if [ -f "$state_file" ]; then
        last_restart=$(cat "$state_file" 2>/dev/null || echo 0)
    fi
    if [ $(( now - last_restart )) -lt "$COOLDOWN_SECONDS" ]; then
        continue
    fi

    systemctl stop "$svc"
    sleep "$RESTART_PAUSE_SEC"
    systemctl start "$svc"
    echo "$now" > "$state_file"

    notificar "$msg"
done

exit 0
