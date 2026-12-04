"""2026-11-25 calibration: silence only when Diana already closed the chat."""

from diana.cognitive.closing_gate import closing_verdict, outbound_is_closing
from diana.cognitive.context_builder import _reply_shape_hint


def test_first_farewell_is_answered():
    v = closing_verdict("Pasa buena noche hermosa", last_outbound_text="jaja sí, qué rico")
    assert not v.is_closing and v.reason == "conversation_open"


def test_farewell_after_diana_farewell_closes():
    v = closing_verdict(
        "bye", last_outbound_text="Igualmente amor, descansa 😘", outbound_closed=True
    )
    assert v.is_closing


def test_ack_after_diana_farewell_closes():
    v = closing_verdict("gracias", last_outbound_text="Besitos", outbound_closed=True)
    assert v.is_closing


def test_morning_greeting_never_closes():
    for text in ("Buen día", "Buenos días hermosa, feliz día", "Hola, saludos"):
        v = closing_verdict(text, intent="saludar", outbound_closed=True)
        assert not v.is_closing
        v = closing_verdict(text, intent="saludar")
        assert not v.is_closing


def test_model_path_also_needs_closed_conversation():
    v = closing_verdict("no te preocupes", model_says_no_reply=True)
    assert not v.is_closing
    v = closing_verdict(
        "no te preocupes", model_says_no_reply=True, outbound_closed=True,
        last_outbound_text="descansa",
    )
    assert v.is_closing


def test_outbound_is_closing():
    assert outbound_is_closing("Igualmente amor, descansa 😘")
    assert outbound_is_closing("Pasa buena noche ❤")
    assert not outbound_is_closing("¿Y tú qué tal, buenas noches?")
    assert not outbound_is_closing("Qué rico, cuéntame más")
    assert not outbound_is_closing(None)


def test_reply_shape_hints():
    assert "brief" in _reply_shape_hint("saludar")
    assert "goodbye" in _reply_shape_hint("despedirse")
    assert _reply_shape_hint("otro") is None
