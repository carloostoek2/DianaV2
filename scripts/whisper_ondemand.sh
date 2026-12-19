#!/usr/bin/env bash
# On-demand starter for the self-hosted Whisper Colab session.
#
# Diana touches $WHISPER_START_REQUEST_FILE when it needs transcription; this
# daemon notices it, launches scripts/arrancar_whisper.sh (which writes the
# down/starting/up/cooldown state Diana polls) and keeps serving. A failed start
# enters cooldown for WHISPER_ONDEMAND_COOLDOWN seconds so Diana falls back fast
# to Replicate instead of hammering Colab.
set -uo pipefail

BASE_DIR="${WHISPER_BASE_DIR:-/home/ubuntu/whisper-colab}"
START_REQUEST="${WHISPER_START_REQUEST_FILE:-$BASE_DIR/start_request}"
STATE_FILE="${WHISPER_STATE_FILE:-$BASE_DIR/state}"
URL_FILE="$BASE_DIR/url.txt"
KEY_FILE="$BASE_DIR/api_key"
LOG="${WHISPER_ONDEMAND_LOG:-$BASE_DIR/ondemand.log}"
POLL="${WHISPER_ONDEMAND_POLL:-2}"
COOLDOWN="${WHISPER_ONDEMAND_COOLDOWN:-300}"
SCRIPT="$(dirname "$(readlink -f "$0")")/arrancar_whisper.sh"

mkdir -p "$BASE_DIR"

log() { printf '%s %s\n' "$(date -Is)" "$*" >> "$LOG"; }

# The state file can say "up" after Colab killed the session or FreeVC took
# over the GPU, so the daemon trusts /health, not the word alone.
healthy() {
  [ -s "$URL_FILE" ] && [ -s "$KEY_FILE" ] || return 1
  curl -fsS --max-time 5 -H "X-API-Key: $(cat "$KEY_FILE")" \
    "$(cat "$URL_FILE")/health" 2>/dev/null | grep -q '"model_loaded": *true'
}

run_start() {
  log "start_request recibido: arrancando Whisper"
  echo starting > "$STATE_FILE"
  if "$SCRIPT" >> "$LOG" 2>&1; then
    log "Whisper arriba"
    return 0
  fi
  log "arranque falló; cooldown ${COOLDOWN}s"
  echo cooldown > "$STATE_FILE"
  return 1
}

log "daemon iniciado (poll=${POLL}s, cooldown=${COOLDOWN}s)"
last_failure=0
in_cooldown=0
while true; do
  if [ "$in_cooldown" -eq 1 ]; then
    now=$(date +%s)
    if [ $((now - last_failure)) -ge "$COOLDOWN" ]; then
      in_cooldown=0
      if [ -f "$STATE_FILE" ] && [ "$(cat "$STATE_FILE")" = "cooldown" ]; then
        echo down > "$STATE_FILE"
      fi
      log "cooldown finalizado; estado down"
    fi
  fi

  if [ ! -e "$START_REQUEST" ]; then
    sleep "$POLL"
    continue
  fi
  rm -f "$START_REQUEST"
  if healthy; then
    log "ya está sano; nada que hacer"
    echo up > "$STATE_FILE"
    continue
  fi
  now=$(date +%s)
  if [ $((now - last_failure)) -lt "$COOLDOWN" ]; then
    log "en cooldown tras un fallo; ignoro la solicitud"
    echo cooldown > "$STATE_FILE"
    in_cooldown=1
    continue
  fi
  if ! run_start; then
    last_failure=$(date +%s)
    in_cooldown=1
  fi
done
