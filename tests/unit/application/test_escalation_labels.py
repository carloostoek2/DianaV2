"""Escalation tipo mapping and Spanish owner labels."""

from __future__ import annotations

import pytest

from diana.application.escalation_labels import (
    SYSTEM_ESCALATION_TIPOS,
    label_es_for_tipo,
    localize_doctrine_reason,
    localize_escalation_reason,
    tipo_from_reason,
)


@pytest.mark.parametrize(
    "reason,expected",
    [
        ("frustracion_directa", "frustracion_directa"),
        ("pregunta_repetida", "pregunta_repetida"),
        ("pago_precio", "pago_precio"),
        ("compromiso_real", "compromiso_real"),
        ("identidad_ia", "identidad_ia"),
        ("palabra_prohibida", "palabra_prohibida"),
        ("safety_below_threshold", "semantica"),
        ("ok_for_human_review", "semantica"),
        ("", "semantica"),
    ],
)
def test_tipo_from_reason(reason: str, expected: str) -> None:
    assert tipo_from_reason(reason) == expected


def test_system_tipos_complete() -> None:
    assert SYSTEM_ESCALATION_TIPOS == {
        "frustracion_directa",
        "pregunta_repetida",
        "pago_precio",
        "compromiso_real",
        "identidad_ia",
        "palabra_prohibida",
    }


def test_label_es_known_tipos() -> None:
    assert "Frustración" in label_es_for_tipo("frustracion_directa")
    assert "molesta" in label_es_for_tipo("frustracion_directa")
    assert label_es_for_tipo("pregunta_repetida") == "Pregunta repetida"
    assert label_es_for_tipo("unknown_xyz") == "unknown_xyz"


def test_localize_escalation_reason_known_tokens() -> None:
    assert "Riesgo alto" in localize_escalation_reason("risk_high", "semantica")
    assert "seguridad" in localize_escalation_reason(
        "safety_below_threshold", "semantica"
    )
    assert "Frustración directa" in localize_escalation_reason(
        "frustracion_directa", "frustracion_directa"
    )


def test_localize_escalation_reason_keeps_keyword_detail_readable() -> None:
    text = localize_escalation_reason("pago_precio: cuánto,cuesta", "pago_precio")
    assert "Pago / precio" in text
    assert "cuánto" in text
    assert "cuesta" in text
    assert "pago_precio" not in text


def test_localize_escalation_reason_translates_sandbox_prefix() -> None:
    text = localize_escalation_reason(
        "SANDBOX — profile: nuevo | risk_high", "semantica"
    )
    assert "Sandbox" in text
    assert "nuevo" in text
    assert "Riesgo alto" in text
    assert "risk_high" not in text
    assert "profile:" not in text


def test_localize_escalation_reason_never_exposes_machine_tokens() -> None:
    out = localize_escalation_reason("some_internal_token", "semantica")
    assert "some_internal_token" not in out
    assert "reason=" not in out
    assert "Motivo" not in out


def test_localize_doctrine_reason_is_human_readable() -> None:
    main = localize_doctrine_reason("doctrine_not_found")
    assert "regla de negocio" in main.lower()
    assert "doctrine_not_found" not in main

    reminder = localize_doctrine_reason("recordatorio_zona_gris")
    assert "Recordatorio" in reminder
    assert "recordatorio_zona_gris" not in reminder

    sandbox = localize_doctrine_reason(
        "SANDBOX — profile: x | doctrine_not_found"
    )
    assert "Sandbox" in sandbox
    assert "regla de negocio" in sandbox.lower()
    assert "doctrine_not_found" not in sandbox
