#!/bin/bash
# Tests de watchdog-liveness.sh con journalctl/systemctl/curl/sleep falsos.
# Correr: bash tests_watchdog/watchdog-liveness.test.sh   (exit 0 = todo verde)
#
# Los falsos leen su guion de variables de entorno:
#   FAKE_405_<svc>_10 / FAKE_405_<svc>_2  lineas con "code":405 en 10 / 2 min
#   FAKE_LAST_<svc>                        epoch de la ultima linea del journal
#   FAKE_CURL_FALLA                        puertos cuyo POST falla (ej. "8952")
# y anotan lo que se les pidio en $LOG.

set -u
AQUI="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$AQUI/../watchdog-liveness.sh"
FAKES="$(mktemp -d)"
trap 'rm -rf "$FAKES"' EXIT

cat > "$FAKES/journalctl" <<'EOF'
#!/bin/bash
svc=""; since=""; ultima=0
while [ $# -gt 0 ]; do
    case "$1" in
        -u) svc="$2"; shift ;;
        --since) since="$2"; shift ;;
        -n) ultima=1; shift ;;
    esac
    shift
done
var=$(echo "$svc" | tr '-' '_')
if [ "$ultima" = 1 ]; then
    v="FAKE_LAST_${var}"; echo "${!v:-0}.000000 RYAL node[1]: algo"; exit 0
fi
case "$since" in
    "-10 min") v="FAKE_405_${var}_10" ;;
    "-2 min")  v="FAKE_405_${var}_2" ;;
    *) exit 0 ;;
esac
for ((i = 0; i < ${!v:-0}; i++)); do
    echo '{"level":30,"code":405,"motivo":"Connection Failure","msg":"Desconectado"}'
done
echo '{"level":30,"msg":"Imagen buffereada","id":"AB405CD"}'
EOF
cat > "$FAKES/systemctl" <<'EOF'
#!/bin/bash
[ "$1" = "is-active" ] && exit 0
echo "systemctl $*" >> "$LOG"
EOF
cat > "$FAKES/curl" <<'EOF'
#!/bin/bash
url=""; datos=""
while [ $# -gt 0 ]; do
    case "$1" in
        -d) datos="$2"; shift ;;
        http*) url="$1" ;;
    esac
    shift
done
puerto=$(echo "$url" | sed -E 's#.*:([0-9]+)/.*#\1#')
echo "curl $puerto $datos" >> "$LOG"
for p in ${FAKE_CURL_FALLA:-}; do [ "$p" = "$puerto" ] && exit 22; done
exit 0
EOF
printf '#!/bin/bash\nexit 0\n' > "$FAKES/sleep"
chmod +x "$FAKES"/*

AHORA=2000000000
fallos=0

correr() {
    # Cada caso arranca de cero: estado, log y guion.
    STATE_DIR="$(mktemp -d)"; LOG="$STATE_DIR/log"; : > "$LOG"
    env -i PATH="$FAKES:/usr/bin:/bin" LOG="$LOG" STATE_DIR="$STATE_DIR" NOW="$AHORA" \
        FAKE_LAST_bot_persona1="$AHORA" FAKE_LAST_bot_persona2="$AHORA" "$@" \
        bash "$SCRIPT"
}

afirmar() {  # afirmar "descripcion" condicion...
    local desc="$1"; shift
    if "$@"; then echo "ok   - $desc"; else echo "FALLA - $desc"; fallos=$((fallos + 1)); fi
}
reinicio() { grep -q "systemctl stop $1" "$LOG" && grep -q "systemctl start $1" "$LOG"; }
no_reinicio() { ! grep -q "systemctl .* $1" "$LOG"; }

# 1. El caso del 2026-12-06: bucle de 405 que escribe cada 5 s (no hay silencio).
correr FAKE_405_bot_persona2_10=120 FAKE_405_bot_persona2_2=24
afirmar "bucle de 405 sostenido reinicia el servicio" reinicio bot-persona2
afirmar "el otro servicio sano no se toca" no_reinicio bot-persona1
afirmar "el aviso menciona el 405" grep -q "405" "$LOG"

# 2. Un 405 suelto (cambio de version que el bot resuelve solo) no es un bucle.
correr FAKE_405_bot_persona2_10=2 FAKE_405_bot_persona2_2=1
afirmar "pocos 405 no reinician" no_reinicio bot-persona2

# 3. Hubo bucle pero ya paro: nada en los ultimos 2 min.
correr FAKE_405_bot_persona2_10=60 FAKE_405_bot_persona2_2=0
afirmar "un bucle que ya termino no reinicia" no_reinicio bot-persona2

# 4. Un "405" dentro de un id de mensaje no cuenta (solo "code":405).
correr FAKE_405_bot_persona2_10=0 FAKE_405_bot_persona2_2=0
afirmar "el 405 dentro de un id no cuenta" no_reinicio bot-persona2

# 5. Cooldown: reiniciado hace 5 min, no se reinicia otra vez.
STATE_PRE="$(mktemp -d)"
echo $((AHORA - 300)) > "$STATE_PRE/.watchdog_liveness_last_restart_bot-persona2"
LOG="$STATE_PRE/log"; : > "$LOG"
env -i PATH="$FAKES:/usr/bin:/bin" LOG="$LOG" STATE_DIR="$STATE_PRE" NOW="$AHORA" \
    FAKE_LAST_bot_persona1="$AHORA" FAKE_LAST_bot_persona2="$AHORA" \
    FAKE_405_bot_persona2_10=120 FAKE_405_bot_persona2_2=24 bash "$SCRIPT"
afirmar "respeta el cooldown de 20 min" no_reinicio bot-persona2

# 6. Si el que esta en bucle es persona1, su endpoint de avisos (8952) no
#    puede mandar nada: el aviso tiene que salir por el de persona2 (8953).
correr FAKE_405_bot_persona1_10=120 FAKE_405_bot_persona1_2=24 FAKE_CURL_FALLA=8952
afirmar "si 8952 falla, avisa por 8953" grep -q "curl 8953" "$LOG"

# 7. Lo de antes sigue igual: 6 h de silencio total reinicia.
correr FAKE_LAST_bot_persona1=$((AHORA - 7 * 3600))
afirmar "6 h de silencio siguen reiniciando" reinicio bot-persona1

echo
[ "$fallos" -eq 0 ] && echo "TODO VERDE" || echo "$fallos FALLAS"
exit "$fallos"
