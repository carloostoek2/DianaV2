#!/usr/bin/env bash
# Stop the Whisper Colab session using the shared GPU lock and Colab account.
set -euo pipefail

BASE_DIR="${WHISPER_BASE_DIR:-/home/ubuntu/whisper-colab}"
COLAB_SHARED_DIR="${COLAB_SHARED_DIR:-/home/ubuntu/freevc-colab}"
COLAB_CFG="$COLAB_SHARED_DIR/sessions.json"
COLAB_BIN="${WHISPER_COLAB_BIN:-/home/ubuntu/.local/bin/colab}"
LOCK_FILE="${COLAB_GPU_LOCK:-$COLAB_SHARED_DIR/colab_gpu.lock}"

export XDG_DATA_HOME="$COLAB_SHARED_DIR/.colab-keyring"
HOME_COLAB="$COLAB_SHARED_DIR/.colab-home"
export HOME="$HOME_COLAB"
mkdir -p "$BASE_DIR" "$HOME_COLAB" "$(dirname "$LOCK_FILE")"

exec 9>"$LOCK_FILE"
if ! flock -w 30 9; then
  echo "❌ No se pudo adquirir el lock de GPU ($LOCK_FILE) en 30s." >&2
  exit 1
fi

timeout 30 "$COLAB_BIN" --config "$COLAB_CFG" stop -s whisper 2>/dev/null || true
: > "$BASE_DIR/url.txt"
echo down > "$BASE_DIR/state"
echo "Whisper detenido"
