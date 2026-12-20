"""Start the Whisper HTTP server inside a Colab session and wait for /health.

Run with `colab exec -s whisper -f ... --env WHISPER_API_KEY=...`. The server is
started as a child process, so it keeps running after this script returns.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

KEY = os.environ.get("WHISPER_API_KEY", "")
MODEL = os.environ.get("WHISPER_MODEL", "medium")
LOG = "/content/whisper_server.log"
HEALTH = "http://127.0.0.1:8000/health"
TUNNEL_BIN = "/content/cloudflared"
TUNNEL_LOG = "/content/cloudflared.log"
TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
# Tailscale es el transporte primario (privado y con MagicDNS estable). El
# quick tunnel de Cloudflare queda como respaldo si no hay auth key.
TAILSCALE_KEY_FILE = "/content/ts_authkey"
TAILSCALE_HOSTNAME = os.environ.get("WHISPER_TS_HOSTNAME", "whisper-colab")

print("== install ==", flush=True)
subprocess.run(
    "pip install -q fastapi uvicorn python-multipart faster-whisper numpy "
    "nvidia-cublas-cu12 nvidia-cudnn-cu12",
    shell=True,
    check=True,
)


def _nvidia_lib_paths() -> list[str]:
    """Return pip-installed CUDA 12 cuBLAS/cuDNN lib directories if present."""
    import glob

    dirs: list[str] = []
    for pattern in (
        "/usr/local/lib/python*/dist-packages/nvidia/cublas/lib",
        "/usr/local/lib/python*/dist-packages/nvidia/cudnn/lib",
        "/usr/local/lib/python*/site-packages/nvidia/cublas/lib",
        "/usr/local/lib/python*/site-packages/nvidia/cudnn/lib",
    ):
        for match in sorted(glob.glob(pattern)):
            if os.path.isdir(match) and match not in dirs:
                dirs.append(match)
    return dirs


env = dict(
    os.environ,
    WHISPER_API_KEY=KEY,
    WHISPER_MODEL=MODEL,
    WHISPER_PORT="8000",
    HF_HUB_DISABLE_TELEMETRY="1",
)
nvidia_libs = _nvidia_lib_paths()
if nvidia_libs:
    existing_ld = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = ":".join(nvidia_libs + ([existing_ld] if existing_ld else []))
with open(LOG, "w") as log:
    proc = subprocess.Popen(
        [sys.executable, "/content/whisper_server.py"],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )

for _ in range(120):
    if proc.poll() is not None:
        print(open(LOG, errors="replace").read()[-3000:], flush=True)
        sys.exit(1)
    try:
        request = urllib.request.Request(HEALTH, headers={"X-API-Key": KEY})
        with urllib.request.urlopen(request, timeout=3) as response:
            if response.status == 200:
                print("READY", flush=True)
                break
    except Exception:
        pass
    time.sleep(5)
else:
    print(open(LOG, errors="replace").read()[-3000:], flush=True)
    sys.exit(1)


def tailscale_key() -> str:
    """Auth key from the env or from the uploaded file (removed after read)."""
    key = (os.environ.get("TAILSCALE_AUTHKEY") or "").strip()
    if key:
        return key
    try:
        key = open(TAILSCALE_KEY_FILE).read().strip()
    except FileNotFoundError:
        return ""
    try:
        os.remove(TAILSCALE_KEY_FILE)
    except OSError:
        pass
    return key


def start_tailscale(key: str) -> str | None:
    """Join the tailnet and serve the local port through Tailscale Serve.

    Colab has no systemd and no TUN device, so tailscaled runs in userspace
    networking; ``tailscale serve`` proxies the node's HTTP port to the local
    server. Returns the MagicDNS URL or None.
    """
    print("== tailscale ==", flush=True)
    if not (
        os.path.exists("/usr/sbin/tailscaled") or os.path.exists("/usr/bin/tailscaled")
    ):
        result = subprocess.run(
            "curl -fsSL https://tailscale.com/install.sh | sh", shell=True, check=False
        )
        if result.returncode != 0:
            print("tailscale install failed", flush=True)
            return None
    os.makedirs("/var/lib/tailscale", exist_ok=True)
    os.makedirs("/var/run/tailscale", exist_ok=True)
    if subprocess.run(["pgrep", "-x", "tailscaled"], capture_output=True).returncode != 0:
        log = open("/content/tailscaled.log", "w")
        subprocess.Popen(
            [
                "tailscaled",
                "--tun=userspace-networking",
                "--state=/var/lib/tailscale/tailscaled.state",
                "--socket=/var/run/tailscale/tailscaled.sock",
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        time.sleep(5)

    subprocess.run(["pkill", "-f", "tailscale up"], check=False)
    up = subprocess.run(
        [
            "tailscale",
            "up",
            "--reset",
            "--authkey=" + key,
            "--hostname=" + TAILSCALE_HOSTNAME,
        ],
        capture_output=True,
        text=True,
    )
    if up.returncode != 0:
        print((up.stdout or "")[-1000:], flush=True)
        print((up.stderr or "")[-1000:], flush=True)
        return None

    ip = ""
    for _ in range(40):
        ip = subprocess.run(
            ["tailscale", "ip", "-4"], capture_output=True, text=True
        ).stdout.strip()
        if ip:
            break
        time.sleep(3)
    if not ip:
        print("tailscale sin IP", flush=True)
        return None

    dns = ""
    try:
        status = json.loads(
            subprocess.run(
                ["tailscale", "status", "--json"], capture_output=True, text=True
            ).stdout
        )
        dns = str(status.get("Self", {}).get("DNSName", "")).rstrip(".")
    except Exception:  # noqa: BLE001
        pass

    served = subprocess.run(
        ["tailscale", "serve", "--bg", "--http=80", "http://127.0.0.1:8000"],
        capture_output=True,
        text=True,
    )
    if served.returncode != 0:
        print((served.stderr or "")[-1000:], flush=True)
        return None
    print("TAILSCALE_IP=" + ip, flush=True)
    print("TAILSCALE_DNS=" + dns, flush=True)
    # serve enruta por Host de MagicDNS; la IP directa responde 404.
    return "http://" + (dns or TAILSCALE_HOSTNAME)


def start_tunnel() -> str | None:
    """Expose the local server through a Cloudflare quick tunnel (fallback).

    Colab free rejects the colab-cli SSH endpoint (HTTP 403), so the tunnel is
    the fallback way to reach the server when Tailscale is unavailable. The URL
    is random and ephemeral; /transcribe still requires the API key.
    """
    if not os.path.exists(TUNNEL_BIN):
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "-o",
                TUNNEL_BIN,
                "https://github.com/cloudflare/cloudflared/releases/latest/download/"
                "cloudflared-linux-amd64",
            ],
            check=True,
        )
        os.chmod(TUNNEL_BIN, 0o755)
    subprocess.run(["pkill", "-f", "cloudflared tunnel --url"], check=False)
    with open(TUNNEL_LOG, "w") as log:
        subprocess.Popen(
            [TUNNEL_BIN, "tunnel", "--url", "http://127.0.0.1:8000", "--no-autoupdate"],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    for _ in range(90):
        time.sleep(2)
        try:
            text = open(TUNNEL_LOG, errors="replace").read()
        except FileNotFoundError:
            continue
        match = TUNNEL_URL_RE.search(text)
        if match:
            return match.group(0)
    return None


ts_key = tailscale_key()
if ts_key:
    url = start_tailscale(ts_key)
    if url:
        # Sin Cloudflare si Tailscale funciona: no exponer el puerto dos veces.
        subprocess.run(["pkill", "-f", "cloudflared tunnel"], check=False)
        print(f"SERVE_URL={url}", flush=True)
        sys.exit(0)
    print("Tailscale falló; usando Cloudflare como respaldo", flush=True)

url = start_tunnel()
if not url:
    print(open(TUNNEL_LOG, errors="replace").read()[-3000:], flush=True)
    sys.exit(1)
print(f"TUNNEL_URL={url}", flush=True)
sys.exit(0)
