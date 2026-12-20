#!/usr/bin/env bash
# Start the self-hosted Whisper server (faster-whisper) on a Colab T4 and
# expose it through Tailscale (primary, private + MagicDNS) or a Cloudflare
# quick tunnel (fallback when there is no Tailscale auth key).
#
#   scripts/arrancar_whisper.sh          # arranca o reinicia el servidor
#   scripts/arrancar_whisper.sh status   # cuenta, sesión y salud del servidor
#
# Reutiliza la cuenta de Colab, llavero y ts_authkey de multibot2/FreeVC
# (COLAB_SHARED_DIR, por defecto /home/ubuntu/freevc-colab) y coordina la GPU
# compartida con colab_gpu.lock.
set -euo pipefail

BASE_DIR="${WHISPER_BASE_DIR:-/home/ubuntu/whisper-colab}"
COLAB_SHARED_DIR="${COLAB_SHARED_DIR:-/home/ubuntu/freevc-colab}"
COLAB_CFG="$COLAB_SHARED_DIR/sessions.json"
COLAB_BIN="${WHISPER_COLAB_BIN:-/home/ubuntu/.local/bin/colab}"
COLAB_PY="${WHISPER_COLAB_PY:-/home/ubuntu/.local/share/uv/tools/google-colab-cli/bin/python}"
KEY_FILE="$BASE_DIR/api_key"
URL_FILE="$BASE_DIR/url.txt"
STATE_FILE="$BASE_DIR/state"
KEYRING_DIR="$COLAB_SHARED_DIR/.colab-keyring"
HOME_COLAB="$COLAB_SHARED_DIR/.colab-home"
SETTINGS_COLAB="$HOME_COLAB/.config/colab-cli/settings.json"
TS_AUTHKEY="$COLAB_SHARED_DIR/ts_authkey"
LOCK_FILE="${COLAB_GPU_LOCK:-$COLAB_SHARED_DIR/colab_gpu.lock}"
LOCK_WAIT="${COLAB_LOCK_WAIT:-120}"
FREEVC_BUSY_WAIT="${FREEVC_BUSY_WAIT:-60}"
SCRIPT_PATH="$(readlink -f "$0")"
REPO_DIR="$(cd "$(dirname "$SCRIPT_PATH")/.." && pwd)"
SES="whisper"
MODEL="${WHISPER_MODEL:-medium}"
GPU_PRIMARY="${WHISPER_GPU:-T4}"
GPU_FALLBACK="${WHISPER_GPU_FALLBACK:-T4}"

export XDG_DATA_HOME="$KEYRING_DIR"
C() { HOME="$HOME_COLAB" "$COLAB_BIN" --config "$COLAB_CFG" "$@"; }

usage() {
  cat <<EOF
Uso:
  $(basename "$0")           Arranca (o reinicia) Whisper en una sesión Colab T4.
                             WHISPER_MODEL=medium (por defecto).
                             WHISPER_GPU=T4 (fallback WHISPER_GPU_FALLBACK=T4).
  $(basename "$0") status    Muestra cuenta, sesión, túnel y salud del servidor.
  $(basename "$0") --help    Muestra esta ayuda.

Reutiliza la cuenta de Colab de:
  $COLAB_SHARED_DIR

Lock compartido de GPU:
  $LOCK_FILE

Al arrancar, Diana lee la URL y la clave de:
  $URL_FILE
  $KEY_FILE
EOF
}

tiene_cuenta() {
  timeout 15 env HOME="$HOME_COLAB" "$COLAB_PY" - <<'PY' >/dev/null 2>&1
import json
import sys

REQUIRED = ("refresh_token", "client_id", "client_secret")

try:
    import keyring
    raw = keyring.get_password("google-colab-cli", "oauth_token")
    data = json.loads(raw) if raw else None
except Exception:
    sys.exit(1)

sys.exit(0 if isinstance(data, dict) and all(data.get(k) for k in REQUIRED) else 1)
PY
}

exigir_cuenta() {
  if tiene_cuenta; then
    return 0
  fi
  echo "❌ No hay una cuenta de Google iniciada en $COLAB_SHARED_DIR."
  echo "   Whisper reutiliza la cuenta compartida de FreeVC (sin login aparte)."
  echo "   Ejecuta: arrancar_freevc.sh login"
  return 1
}

status_whisper() {
  echo "=== Cuenta compartida de Colab (FreeVC/Whisper) ==="
  if tiene_cuenta; then
    C whoami 2>/dev/null | grep -E "^(Email|Expires in):" || true
    echo
    echo "=== Sesión en Colab ==="
    C sessions || true
  else
    echo "Sin cuenta iniciada en $COLAB_SHARED_DIR."
  fi
  echo
  echo "=== Servidor local (Whisper) ==="
  local estado="down"
  if [ -f "$STATE_FILE" ]; then
    estado="$(cat "$STATE_FILE")"
  fi
  echo "Estado: $estado"
  if [ -s "$URL_FILE" ] && [ -s "$KEY_FILE" ]; then
    local url
    url="$(cat "$URL_FILE")"
    echo "URL: $url"
    if curl -fsS --max-time 5 -H "X-API-Key: $(cat "$KEY_FILE")" "$url/health" >/dev/null 2>&1; then
      echo "Salud: ✅ responde"
    else
      echo "Salud: ⚠️ sin respuesta"
    fi
  else
    echo "URL: (sin publicar)"
  fi
}

peer_busy() {
  local peer_url_file="$COLAB_SHARED_DIR/url.txt"
  local peer_key_file="$COLAB_SHARED_DIR/api_key"
  [ -s "$peer_url_file" ] && [ -s "$peer_key_file" ] || return 1
  local peer_url peer_key body
  peer_url="$(cat "$peer_url_file")"
  peer_key="$(cat "$peer_key_file")"
  body="$(curl -fsS --max-time 5 -H "X-API-Key: $peer_key" "$peer_url/health" 2>/dev/null)" || return 1
  printf '%s' "$body" | grep -Eq '"busy":[[:space:]]*true'
}

if [ "$#" -gt 0 ]; then
  case "$1" in
    -h|--help|help)
      usage
      exit 0
      ;;
    status|estado)
      status_whisper
      exit $?
      ;;
    *)
      echo "❌ Opción desconocida: $1"
      echo
      usage
      exit 2
      ;;
  esac
fi

mkdir -p "$BASE_DIR" "$(dirname "$SETTINGS_COLAB")" "$(dirname "$LOCK_FILE")"
if [ ! -f "$SETTINGS_COLAB" ]; then
  cat > "$SETTINGS_COLAB" <<'JSON'
{
  "update_url": "https://pypi.org/pypi/google-colab-cli/json",
  "enable_update_check": false
}
JSON
fi

exigir_cuenta || exit 1

exec 9>"$LOCK_FILE"
if ! flock -w "$LOCK_WAIT" 9; then
  echo "❌ No se pudo adquirir el lock de GPU ($LOCK_FILE) en ${LOCK_WAIT}s."
  exit 1
fi

# Esperar si FreeVC está procesando un pedido en curso antes de tomar la GPU.
waited=0
while peer_busy; do
  if [ "$waited" -ge "$FREEVC_BUSY_WAIT" ]; then
    echo "⚠️ FreeVC sigue ocupado tras ${FREEVC_BUSY_WAIT}s; abortando arranque de Whisper."
    exit 1
  fi
  echo ">> FreeVC ocupado; esperando 5s (${waited}/${FREEVC_BUSY_WAIT}s)"
  sleep 5
  waited=$((waited + 5))
done

[ -s "$KEY_FILE" ] || (umask 077; openssl rand -hex 24 > "$KEY_FILE")
chmod 600 "$KEY_FILE"
KEY="$(cat "$KEY_FILE")"
: > "$URL_FILE"
echo starting > "$STATE_FILE"

# La cuenta gratuita de Colab solo permite una GPU: detener FreeVC si está activa.
if C sessions 2>/dev/null | grep -qF "[freevc]"; then
  echo ">> Deteniendo la sesión FreeVC (GPU compartida)"
  C stop -s freevc 2>/dev/null || true
  if [ -d "$COLAB_SHARED_DIR" ]; then
    : > "$COLAB_SHARED_DIR/url.txt"
    echo down > "$COLAB_SHARED_DIR/state"
  fi
fi

if C sessions 2>/dev/null | grep -qF "[$SES]"; then
  echo ">> Reiniciando la sesión Whisper existente"
  C stop -s "$SES" 2>/dev/null || true
fi

crear_sesion() {
  local gpu="$1"
  echo ">> Creando sesión '$SES' ($gpu)"
  timeout 300 env HOME="$HOME_COLAB" "$COLAB_BIN" --config "$COLAB_CFG" \
    new -s "$SES" --gpu "$gpu"
}

if ! crear_sesion "$GPU_PRIMARY"; then
  echo ">> $GPU_PRIMARY no disponible; reintentando una vez en $GPU_FALLBACK"
  C stop -s "$SES" >/dev/null 2>&1 || true
  sleep 5
  if ! crear_sesion "$GPU_FALLBACK"; then
    echo "❌ Colab no creó la sesión ($GPU_PRIMARY y $GPU_FALLBACK) en 5 min cada intento."
    exit 1
  fi
fi

echo ">> Subiendo servidor Whisper"
C upload -s "$SES" "$REPO_DIR/scripts/whisper_server.py" /content/whisper_server.py
if [ -s "$TS_AUTHKEY" ]; then
  echo ">> Subiendo auth key de Tailscale"
  C upload -s "$SES" "$TS_AUTHKEY" /content/ts_authkey
fi

echo ">> Instalando y arrancando Whisper ($MODEL; puede tardar varios minutos)"
timeout 1500 env HOME="$HOME_COLAB" "$COLAB_BIN" --config "$COLAB_CFG" exec -s "$SES" \
  -f "$REPO_DIR/scripts/whisper_colab_start.py" --timeout 1200 \
  --env "WHISPER_API_KEY=$KEY" --env "WHISPER_MODEL=$MODEL" \
  > "$BASE_DIR/ultimo_arranque.log" 2>&1 \
  || { echo "❌ Falló el arranque; ver $BASE_DIR/ultimo_arranque.log"; tail -n 40 "$BASE_DIR/ultimo_arranque.log"; exit 1; }

SERVE_URL="$(grep -oE 'SERVE_URL=https?://[^[:space:]]+' "$BASE_DIR/ultimo_arranque.log" | tail -n 1 | cut -d= -f2- || true)"
TUNNEL_URL="$(grep -oE 'TUNNEL_URL=https?://[^[:space:]]+' "$BASE_DIR/ultimo_arranque.log" | tail -n 1 | cut -d= -f2- || true)"
PUBLIC_URL="${SERVE_URL:-$TUNNEL_URL}"
if [ -z "$PUBLIC_URL" ]; then
  echo "❌ El servidor arrancó pero no publicó Tailscale ni Cloudflare."
  tail -n 40 "$BASE_DIR/ultimo_arranque.log"
  exit 1
fi

echo -n ">> Verificando $PUBLIC_URL/health"
for _ in $(seq 1 90); do
  if curl -fsS --max-time 10 "$PUBLIC_URL/health" 2>/dev/null | grep -q '"model_loaded": *true'; then
    echo " ✅"
    echo "$PUBLIC_URL" > "$URL_FILE"
    echo up > "$STATE_FILE"
    echo "URL: $PUBLIC_URL | Clave: $KEY_FILE"
    exit 0
  fi
  echo -n "."
  sleep 2
done
echo; echo "⚠️ La URL no responde. Revisa $BASE_DIR/ultimo_arranque.log"
exit 1
