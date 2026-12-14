"""AutonomySwitch — interruptor general: persistencia, fail-closed y kill-switch."""

from __future__ import annotations

from typing import Any

import pytest

from diana.application.autonomy_switch import (
    CLAVE_AUTONOMIA_GENERAL,
    AutonomySwitch,
)


class _Store:
    def __init__(self, value: Any | None = None) -> None:
        self.value = value
        self.set_calls: list[tuple[str, Any]] = []
        self.fail_get = False
        self.fail_set = False

    async def get(self, key: str) -> Any | None:
        assert key == CLAVE_AUTONOMIA_GENERAL
        if self.fail_get:
            raise RuntimeError("db down")
        return self.value

    async def set(self, key: str, value: Any) -> None:
        assert key == CLAVE_AUTONOMIA_GENERAL
        if self.fail_set:
            raise RuntimeError("db down")
        self.value = value
        self.set_calls.append((key, value))


@pytest.mark.asyncio
async def test_missing_key_uses_environment_value() -> None:
    switch = AutonomySwitch(store=_Store(), env_master_on=True)
    assert await switch.load() is True
    assert switch.is_active() is True


@pytest.mark.asyncio
async def test_stored_false_wins_over_environment() -> None:
    switch = AutonomySwitch(store=_Store({"activo": False}), env_master_on=True)
    assert await switch.load() is False
    assert switch.is_active() is False


@pytest.mark.asyncio
async def test_stored_true_is_on() -> None:
    switch = AutonomySwitch(store=_Store(True), env_master_on=True)
    assert await switch.load() is True


@pytest.mark.asyncio
async def test_environment_kill_switch_overrides_stored_true() -> None:
    switch = AutonomySwitch(store=_Store({"activo": True}), env_master_on=False)
    assert await switch.load() is False
    assert switch.is_active() is False


@pytest.mark.asyncio
async def test_db_error_on_load_fails_closed() -> None:
    store = _Store()
    store.fail_get = True
    switch = AutonomySwitch(store=store, env_master_on=True)
    assert await switch.load() is False
    assert switch.is_active() is False


@pytest.mark.asyncio
async def test_unreadable_value_fails_closed() -> None:
    switch = AutonomySwitch(store=_Store({"activo": "quizas"}), env_master_on=True)
    assert await switch.load() is False


@pytest.mark.asyncio
async def test_disable_is_immediate_and_persisted() -> None:
    store = _Store({"activo": True})
    switch = AutonomySwitch(store=store, env_master_on=True)
    await switch.load()
    ok, message = await switch.set_active(False)
    assert ok is True
    assert switch.is_active() is False
    assert store.value["activo"] is False
    assert "APAGADA" in message


@pytest.mark.asyncio
async def test_disable_survives_db_failure_in_memory() -> None:
    store = _Store({"activo": True})
    store.fail_set = True
    switch = AutonomySwitch(store=store, env_master_on=True)
    await switch.load()
    ok, message = await switch.set_active(False)
    assert ok is True
    assert switch.is_active() is False
    assert "No se pudo guardar" in message


@pytest.mark.asyncio
async def test_enable_requires_persisted_state() -> None:
    store = _Store({"activo": False})
    store.fail_set = True
    switch = AutonomySwitch(store=store, env_master_on=True)
    await switch.load()
    ok, message = await switch.set_active(True)
    assert ok is False
    assert switch.is_active() is False
    assert "sigue apagada" in message


@pytest.mark.asyncio
async def test_enable_persists_and_activates() -> None:
    store = _Store({"activo": False})
    switch = AutonomySwitch(store=store, env_master_on=True)
    await switch.load()
    ok, message = await switch.set_active(True)
    assert ok is True
    assert switch.is_active() is True
    assert store.value["activo"] is True
    assert "ENCENDIDA" in message


@pytest.mark.asyncio
async def test_enable_blocked_when_environment_is_off() -> None:
    store = _Store({"activo": False})
    switch = AutonomySwitch(store=store, env_master_on=False)
    await switch.load()
    ok, message = await switch.set_active(True)
    assert ok is False
    assert switch.is_active() is False
    assert store.set_calls == []
    assert "configuración del servidor" in message
