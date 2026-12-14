"""Interruptor de autonomía general — el control de la dueña desde Telegram.

Responde una sola pregunta: **¿puede Diana enviar sola ahora mismo?**

Compone dos llaves:

- ``FEATURE_AUTONOMOUS_MODE`` (entorno): kill-switch del servidor. Si está
  apagado, el interruptor no puede encenderse desde el panel.
- ``system_config['autonomia_general']``: estado durable que la dueña cambia
  con el botón de 🧭 Camino a la autonomía. Sobrevive reinicios.

Apagado no distingue VIP: ningún envío autónomo sale, tampoco para un VIP con
``auto_send`` activado. Encendido no activa VIPs por sí solo; habilita a los
que la dueña ya activó uno por uno (o a todos con ``GLOBAL_MODE=autonomous``).

Este módulo no decide el contenido, no habla con Telegram y no entrega
mensajes: solo publica un booleano que el Decisor y el ``AutonomousModeService``
leen en cada turno. La escritura es fail-safe: apagar surte efecto en memoria
aunque falle la base; encender exige que el estado quede guardado.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

logger = logging.getLogger("diana.application")

__all__ = [
    "CLAVE_AUTONOMIA_GENERAL",
    "AutonomySwitch",
    "AutonomyStateStore",
]

#: Clave del bloque en ``system_config``.
CLAVE_AUTONOMIA_GENERAL = "autonomia_general"


class AutonomyStateStore(Protocol):
    """Lectura/escritura mínima de ``system_config`` (la implementa el repo)."""

    async def get(self, key: str) -> Any | None: ...

    async def set(self, key: str, value: Any) -> None: ...


def _leer_activo(raw: Any) -> bool | None:
    """Interpreta el valor guardado; ``None`` si no se puede entender."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, Mapping):
        value = raw.get("activo")
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes", "on")
        return None
    if isinstance(raw, str):
        return raw.strip().lower() in ("true", "1", "yes", "on")
    return None


class AutonomySwitch:
    """Estado en proceso del interruptor general + persistencia en la base."""

    def __init__(
        self,
        *,
        store: AutonomyStateStore,
        env_master_on: bool,
    ) -> None:
        self._store = store
        self._env_master_on = bool(env_master_on)
        # Antes de ``load()`` se usa el valor de entorno: el arranque no deja
        # una ventana con autonomía apagada si el servidor la tiene encendida.
        self._active = bool(env_master_on)

    @property
    def env_enabled(self) -> bool:
        """True si el servidor permite autonomía (kill-switch de entorno)."""
        return self._env_master_on

    def is_active(self) -> bool:
        """Estado efectivo: entorno encendido Y la dueña no lo apagó."""
        return self._env_master_on and self._active

    async def load(self) -> bool:
        """Carga el estado durable al arrancar.

        - Clave ausente → se usa el valor del entorno (instalación nueva).
        - Clave ilegible / error de base → **apagado** (fail-closed): ante la
          duda, nada se envía solo.
        """
        self._active = False
        try:
            raw = await self._store.get(CLAVE_AUTONOMIA_GENERAL)
        except Exception:
            logger.exception("autonomy_switch_load_failed")
            return self.is_active()
        if raw is None:
            self._active = self._env_master_on
        else:
            parsed = _leer_activo(raw)
            if parsed is None:
                logger.warning(
                    "autonomy_switch_value_unreadable",
                    extra={"value_type": type(raw).__name__},
                )
                self._active = False
            else:
                self._active = parsed
        logger.info(
            "autonomy_switch_loaded",
            extra={
                "activo": self.is_active(),
                "env_enabled": self._env_master_on,
                "guardado": self._active,
            },
        )
        return self.is_active()

    async def set_active(self, activo: bool) -> tuple[bool, str]:
        """Enciende o apaga el interruptor general.

        Apagar es inmediato en memoria y la persistencia es best-effort: si la
        base falla, el apagado se aplica igual y se avisa que no sobrevivirá al
        reinicio. Encender solo se confirma cuando quedó guardado, para que un
        reinicio no lo revierta en silencio.
        """
        if activo and not self._env_master_on:
            return False, (
                "La autonomía está apagada desde la configuración del servidor "
                "y no se puede encender desde el panel."
            )

        payload = {
            "activo": bool(activo),
            "actualizado_en": datetime.now(UTC).isoformat(),
        }

        if not activo:
            # Seguridad primero: apagar surte efecto aunque la base no responda.
            self._active = False
            try:
                await self._store.set(CLAVE_AUTONOMIA_GENERAL, payload)
            except Exception:
                logger.exception("autonomy_switch_persist_failed")
                return True, (
                    "Autonomía general APAGADA. No se pudo guardar el cambio: "
                    "si el bot se reinicia podría volver a encenderse; avísame."
                )
            logger.info("autonomy_switch_disabled", extra={"persisted": True})
            return True, (
                "Autonomía general APAGADA. Las respuestas de Diana pasan por "
                "tu cola."
            )

        try:
            await self._store.set(CLAVE_AUTONOMIA_GENERAL, payload)
        except Exception:
            logger.exception("autonomy_switch_persist_failed")
            return False, (
                "No se pudo guardar el encendido. La autonomía sigue apagada; "
                "inténtalo de nuevo en un momento."
            )
        self._active = True
        logger.info("autonomy_switch_enabled", extra={"persisted": True})
        return True, (
            "Autonomía general ENCENDIDA. Los VIP que activaste pueden recibir "
            "respuesta sola; los demás siguen pasando por tu cola."
        )
