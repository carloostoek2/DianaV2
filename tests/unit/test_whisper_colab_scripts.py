"""Unit tests for the Colab Whisper server scripts and shared GPU coordination."""
from __future__ import annotations

import os
import py_compile
import stat
import subprocess
from pathlib import Path

import pytest

DIANA_ROOT = Path(__file__).resolve().parents[2]
DIANA_SCRIPTS = DIANA_ROOT / "scripts"
# El launcher de FreeVC vive en el repo hermano multibot2 (comparte el lock de
# GPU y la cuenta de Colab con Whisper). La ruta se puede fijar con
# MULTIBOT2_SCRIPTS; si el checkout no está (CI sin el repo hermano, checkout
# aislado), los tests que dependen de él se omiten en vez de fallar.
MULTIBOT_SCRIPTS = Path(
    os.environ.get("MULTIBOT2_SCRIPTS", str(DIANA_ROOT.parent / "multibot2" / "scripts"))
)

ARRANCAR_WHISPER = DIANA_SCRIPTS / "arrancar_whisper.sh"
WHISPER_ONDEMAND = DIANA_SCRIPTS / "whisper_ondemand.sh"
PARAR_WHISPER = DIANA_SCRIPTS / "parar_whisper.sh"
ARRANCAR_FREEVC = MULTIBOT_SCRIPTS / "arrancar_freevc.sh"

requiere_freevc = pytest.mark.skipif(
    not ARRANCAR_FREEVC.is_file(),
    reason=(
        "requiere el repo hermano multibot2 en "
        f"{MULTIBOT_SCRIPTS} (o MULTIBOT2_SCRIPTS)"
    ),
)

WHISPER_SERVER = DIANA_SCRIPTS / "whisper_server.py"
WHISPER_COLAB_START = DIANA_SCRIPTS / "whisper_colab_start.py"
WHISPER_SERVICE = DIANA_ROOT / "deploy" / "systemd" / "whisper-ondemand.service"


@pytest.mark.parametrize(
    "script",
    [
        ARRANCAR_WHISPER,
        WHISPER_ONDEMAND,
        PARAR_WHISPER,
        pytest.param(ARRANCAR_FREEVC, marks=requiere_freevc),
    ],
)
def test_shell_script_syntax(script: Path) -> None:
    assert script.is_file(), f"missing script: {script}"
    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, f"bash -n failed for {script}: {result.stderr}"


@pytest.mark.parametrize("script", [ARRANCAR_WHISPER, WHISPER_ONDEMAND, PARAR_WHISPER])
def test_whisper_shell_scripts_are_executable(script: Path) -> None:
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR, f"{script} must be executable"


@pytest.mark.parametrize("pyfile", [WHISPER_SERVER, WHISPER_COLAB_START])
def test_python_scripts_compile(pyfile: Path) -> None:
    assert pyfile.is_file(), f"missing python file: {pyfile}"
    py_compile.compile(str(pyfile), doraise=True)


def test_whisper_server_contract() -> None:
    text = WHISPER_SERVER.read_text(encoding="utf-8")
    assert '@app.get("/health")' in text
    assert '@app.post("/transcribe")' in text
    assert "hmac.compare_digest" in text
    assert "WHISPER_API_KEY" in text
    assert "WHISPER_PORT" in text
    assert "WHISPER_MODEL" in text
    assert "WHISPER_COMPUTE_TYPE" in text
    assert "WHISPER_MAX_AUDIO_SECONDS" in text
    assert "NamedTemporaryFile" in text
    assert 'EN_CURSO["n"]' in text
    assert "with LOCK:" in text
    assert "413" in text
    assert "beam_size=5" in text
    assert "vad_filter=True" in text
    assert "faster_whisper" in text
    assert '"model": MODEL_NAME' in text


def test_whisper_colab_start_contract() -> None:
    text = WHISPER_COLAB_START.read_text(encoding="utf-8")
    assert "faster-whisper" in text
    assert "/content/whisper_server.py" in text
    assert "start_new_session=True" in text
    assert "WHISPER_API_KEY" in text
    assert "WHISPER_MODEL" in text
    assert 'WHISPER_PORT="8000"' in text
    assert 'HF_HUB_DISABLE_TELEMETRY="1"' in text
    assert "whisper-colab" in text
    assert "SERVE_URL=" in text
    assert "TUNNEL_URL=" in text
    assert "os.remove(TAILSCALE_KEY_FILE)" in text


def test_shared_gpu_lock_and_coordination_in_whisper_launcher() -> None:
    text = ARRANCAR_WHISPER.read_text(encoding="utf-8")
    assert "COLAB_SHARED_DIR" in text
    assert "colab_gpu.lock" in text
    assert "flock -w" in text
    assert "FREEVC_BUSY_WAIT" in text
    assert "peer_busy" in text
    assert '"[freevc]"' in text
    assert "stop -s freevc" in text
    assert '.colab-keyring' in text
    assert '.colab-home' in text
    assert 'sessions.json' in text
    assert 'ts_authkey' in text
    assert '-f "$REPO_DIR/scripts/whisper_colab_start.py"' in text
    assert 'GPU_PRIMARY="${WHISPER_GPU:-T4}"' in text
    assert 'GPU_FALLBACK="${WHISPER_GPU_FALLBACK:-T4}"' in text
    assert "SERVE_URL" in text
    assert "TUNNEL_URL" in text


@requiere_freevc
def test_shared_gpu_lock_and_coordination_in_freevc_launcher() -> None:
    text = ARRANCAR_FREEVC.read_text(encoding="utf-8")
    assert "colab_gpu.lock" in text
    assert "flock -w" in text
    assert "WHISPER_BASE_DIR" in text
    assert "WHISPER_BUSY_WAIT" in text
    assert "whisper_busy" in text
    assert '"[whisper]"' in text
    assert "stop -s whisper" in text
    # Lock acquisition must happen only after account check (not in help/login/whoami/status).
    assert text.index("exigir_cuenta || exit 1") < text.index("flock -w")


def test_whisper_ondemand_and_service() -> None:
    ondemand = WHISPER_ONDEMAND.read_text(encoding="utf-8")
    assert "arrancar_whisper.sh" in ondemand
    assert "WHISPER_BASE_DIR" in ondemand
    assert "cooldown" in ondemand
    assert '"model_loaded": *true' in ondemand

    service = WHISPER_SERVICE.read_text(encoding="utf-8")
    assert "WorkingDirectory=%h/repos/DianaV2" in service
    assert "Environment=WHISPER_BASE_DIR=%h/whisper-colab" in service
    assert "ExecStart=%h/repos/DianaV2/scripts/whisper_ondemand.sh" in service
    assert "SyslogIdentifier=whisper-ondemand" in service


def test_arrancar_whisper_help(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["WHISPER_BASE_DIR"] = str(tmp_path / "whisper-colab")
    env["COLAB_SHARED_DIR"] = str(tmp_path / "freevc-colab")
    result = subprocess.run(
        ["bash", str(ARRANCAR_WHISPER), "--help"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert result.returncode == 0
    assert "status" in result.stdout
    assert "colab_gpu.lock" in result.stdout
    assert not (tmp_path / "freevc-colab").exists()


@requiere_freevc
def test_arrancar_freevc_help(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["FREEVC_BASE_DIR"] = str(tmp_path / "freevc-colab")
    env["WHISPER_BASE_DIR"] = str(tmp_path / "whisper-colab")
    result = subprocess.run(
        ["bash", str(ARRANCAR_FREEVC), "--help"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert result.returncode == 0
    assert "login" in result.stdout
    assert "whoami" in result.stdout
    assert "status" in result.stdout


def test_parar_whisper_uses_shared_account_and_lock(tmp_path: Path) -> None:
    base = tmp_path / "whisper-colab"
    shared = tmp_path / "freevc-colab"
    log = tmp_path / "colab.log"
    fake_colab = tmp_path / "colab"
    fake_colab.write_text(
        f"""#!/usr/bin/env bash
printf 'HOME=%s\\n' "${{HOME:-}}" >> "{log}"
printf 'XDG_DATA_HOME=%s\\n' "${{XDG_DATA_HOME:-}}" >> "{log}"
printf 'ARGS=%s\\n' "$*" >> "{log}"
exit 0
""",
        encoding="utf-8",
    )
    fake_colab.chmod(fake_colab.stat().st_mode | stat.S_IXUSR)

    env = os.environ.copy()
    env.update(
        {
            "WHISPER_BASE_DIR": str(base),
            "COLAB_SHARED_DIR": str(shared),
            "WHISPER_COLAB_BIN": str(fake_colab),
        }
    )
    result = subprocess.run(
        ["bash", str(PARAR_WHISPER)],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    invocations = log.read_text(encoding="utf-8")
    assert f"XDG_DATA_HOME={shared}/.colab-keyring" in invocations
    assert f"HOME={shared}/.colab-home" in invocations
    assert f"--config {shared}/sessions.json stop -s whisper" in invocations
    assert (shared / "colab_gpu.lock").exists()
    assert (base / "state").read_text(encoding="utf-8").strip() == "down"
    assert (base / "url.txt").read_text(encoding="utf-8") == ""
