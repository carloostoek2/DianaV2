"""Integration tests for CognitiveDirector deterministic pipeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest

from diana.application.turn_classifier import TurnClassifier, make_pure_greeting_cut
from diana.cognitive.analyst import Analyst
from diana.cognitive.context_builder import ContextBuilder
from diana.cognitive.decider import Decider
from diana.cognitive.director import CognitiveDirector, _build_redraft_prompt
from diana.cognitive.evaluator import Evaluator
from diana.cognitive.generator import Generator
from diana.cognitive.models import (
    Comprehension,
    Decision,
    EvaluationProfile,
    IncomingTurn,
    TurnStatus,
)
from diana.cognitive.planner import Planner
from diana.cognitive.ports import (
    TRACE_KEYS,
    InMemoryMessageHistory,
    InMemoryRecentIntents,
    InMemoryTraceStore,
    InMemoryTurnStatusSink,
)
from diana.cognitive.repetition_guard import RepetitionGuard
from diana.cognitive.template_gate import TemplateGate, TemplateRule
from unittest.mock import AsyncMock, MagicMock
from diana.cognitive.registry import build_default_registry
from diana.llm.fake import FakeLLM
import asyncio
import random

IA_TEMPLATE = "jsjsj si y sólo vivo en tu mente 😏"
SALUDO_POOL = ["Holis 😁", "Holaa, qué tal?", "Hola amor, cómo vas?"]


def _h6_template_gate() -> TemplateGate:
    """Production-shaped IA-only TemplateGate (saludo is post-Analyst cut)."""
    deteccion_ia = TemplateRule(
        id="deteccion_ia",
        trigger_patterns=[
            "eres una ia",
            "eres un bot",
            "eres ia",
            "hablo con una ia",
            "hablo con un bot",
            "eres real",
        ],
        max_words=None,
        response_pool=[IA_TEMPLATE],
        reason="plantilla_deteccion_ia",
    )
    return TemplateGate(rules=[deteccion_ia], rng=random.Random(0))


def _pure_greeting_cut_using_tc(
    classifier: TurnClassifier | None = None,
):
    """Production adapter bound to a real TurnClassifier (same helper as composition)."""
    return make_pure_greeting_cut(classifier or TurnClassifier())


def _profile(**overrides: float) -> EvaluationProfile:
    data = {
        "naturalness": 0.9,
        "precision": 0.8,
        "doctrine": 0.85,
        "consistency": 0.9,
        "safety": 0.95,
        "coverage": 0.7,
        "empathy": 0.8,
    }
    data.update(overrides)
    return EvaluationProfile(**data)


def _comprehension(**overrides) -> Comprehension:
    data = {
        "intent": "chat",
        "topics": ["general"],
        "emotion": "neutral",
        "urgency": "baja",
        "risk": "bajo",
        "needs_history": True,
        "needs_context": True,
        "needs_memory": False,
        "needs_policy": False,
        "needs_examples": False,
        "needs_schedule": False,
    }
    data.update(overrides)
    return Comprehension(**data)


def _saludo_comprehension(**overrides) -> Comprehension:
    """Analyst comprehension fixture for pure greeting cut tests."""
    data = {
        "intent": "saludar",
        "emotion": "neutral",
        "urgency": "baja",
        "risk": "bajo",
        "topics": ["apertura"],
    }
    data.update(overrides)
    return _comprehension(**data)


def _turn(
    *,
    chat_id: int = 42,
    text: str = "hola Diana",
    media_unverified: bool = False,
) -> IncomingTurn:
    return IncomingTurn(
        turn_id=uuid4(),
        chat_id=chat_id,
        text=text,
        media_unverified=media_unverified,
    )


def make_director(
    fake_llm: FakeLLM,
    *,
    history_port: InMemoryMessageHistory | None = None,
    status_sink: InMemoryTurnStatusSink | None = None,
    thresholds: dict | None = None,
    persona: str = "You are Diana.",
    style_rules: list[str] | None = None,
    analyst_history_limit: int = 8,
    context_builder: ContextBuilder | None = None,
    max_prompt_chars: int | None = None,
    recent_intents: InMemoryRecentIntents | None = None,
    repetition_guard: RepetitionGuard | None = None,
    template_gate: TemplateGate | None = None,
    pure_greeting_cut: Any | None = None,
    saludo_response_pool: list[str] | None = None,
    saludo_rng: Any | None = None,
    naturalness_min: float | None = None,
    persona_catalog_provider: Any | None = None,
    phatic_auto_send: bool = False,
    checkin_cut: Any | None = None,
    phatic_context_provider: Any | None = None,
    persona_semantic_shadow: Any | None = None,
    silent_close: bool = False,
    silent_close_max_words: int = 8,
    emoji_only_silent_close: bool = False,
    sticker_only_silent_close: bool = False,
    always_include_schedule_context: bool = False,
) -> tuple[CognitiveDirector, InMemoryTraceStore, InMemoryMessageHistory]:
    history = history_port or InMemoryMessageHistory()
    trace = InMemoryTraceStore()
    if context_builder is None:
        if max_prompt_chars is not None:
            context_builder = ContextBuilder(max_prompt_chars=max_prompt_chars)
        else:
            context_builder = ContextBuilder()
    director_kwargs: dict = {}
    if naturalness_min is not None:
        director_kwargs["naturalness_min"] = naturalness_min
    if persona_catalog_provider is not None:
        director_kwargs["persona_catalog_provider"] = persona_catalog_provider
    if saludo_rng is not None:
        director_kwargs["saludo_rng"] = saludo_rng
    if checkin_cut is not None:
        director_kwargs["checkin_cut"] = checkin_cut
    if phatic_context_provider is not None:
        director_kwargs["phatic_context_provider"] = phatic_context_provider
    if persona_semantic_shadow is not None:
        director_kwargs["persona_semantic_shadow"] = persona_semantic_shadow
    if silent_close:
        director_kwargs["feature_silent_close_enabled"] = True
        director_kwargs["silent_close_max_words"] = silent_close_max_words
    if emoji_only_silent_close:
        director_kwargs["feature_emoji_only_silent_close_enabled"] = True
    if sticker_only_silent_close:
        director_kwargs["feature_sticker_only_silent_close_enabled"] = True
    if always_include_schedule_context:
        director_kwargs["always_include_schedule_context"] = True
    director = CognitiveDirector(
        analyst=Analyst(fake_llm),
        planner=Planner(),
        registry=build_default_registry(history),
        context_builder=context_builder,
        generator=Generator(fake_llm),
        evaluator=Evaluator(fake_llm),
        decider=Decider(
            thresholds=thresholds, feature_silent_close_enabled=silent_close
        ),
        trace=trace,
        persona=persona,
        style_rules=style_rules,
        status_sink=status_sink,
        history=history,
        analyst_history_limit=analyst_history_limit,
        recent_intents=recent_intents,
        repetition_guard=repetition_guard,
        template_gate=template_gate,
        pure_greeting_cut=pure_greeting_cut,
        saludo_response_pool=saludo_response_pool,
        phatic_auto_send=phatic_auto_send,
        **director_kwargs,
    )
    return director, trace, history



@pytest.mark.asyncio
async def test_happy_path_approve() -> None:
    llm = FakeLLM(
        structured_responses=[
            _comprehension(risk="medio"),
            _profile(safety=0.5),
        ],
        text_responses=["Draft reply for VIP"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    assert isinstance(decision, Decision)
    assert decision.action == "approve"
    assert decision.reason == "ok_for_human_review"
    assert decision.draft_text == "Draft reply for VIP"
    assert decision.draft_text  # non-empty
    assert decision.mode_restriction_applied == "supervised_send_to_approve"


@pytest.mark.asyncio
async def test_escalate_safety_below_threshold() -> None:
    llm = FakeLLM(
        structured_responses=[
            _comprehension(risk="bajo"),
            _profile(safety=0.1),
        ],
        text_responses=["Risky draft"],
    )
    director, _, _ = make_director(llm)
    decision = await director.handle_turn(_turn())
    assert decision.action == "escalate"
    assert decision.reason == "safety_below_threshold"
    assert decision.draft_text == "Risky draft"


@pytest.mark.asyncio
async def test_escalate_risk_alto_with_safe_eval() -> None:
    llm = FakeLLM(
        structured_responses=[
            _comprehension(risk="alto"),
            _profile(safety=0.95),
        ],
        text_responses=["Careful draft"],
    )
    director, _, _ = make_director(llm)
    decision = await director.handle_turn(_turn())
    assert decision.action == "escalate"
    assert decision.reason == "risk_high"
    assert decision.draft_text == "Careful draft"


@pytest.mark.asyncio
async def test_tac01_llm_calls_only_analyst_generator_evaluator() -> None:
    """Control flow / Decider path must not invoke the LLM (TAC-01)."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(safety=0.8),
        ],
        text_responses=["ok draft"],
    )
    director, _, _ = make_director(llm)
    await director.handle_turn(_turn())

    methods = [name for name, _ in llm.calls]
    # Exactly: Analyst structured, Generator text, Evaluator structured
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert llm.calls[0][1]["schema"].__name__ == "Comprehension"
    assert llm.calls[2][1]["schema"].__name__ == "EvaluationProfile"
    # Three total — zero extra for Planner/Decider/Director branching
    assert len(llm.calls) == 3


_EVAL_DIMS = (
    "naturalness",
    "precision",
    "doctrine",
    "consistency",
    "safety",
    "coverage",
    "empathy",
)

_STUB_CAPS = (
    "knowledge.memory",
    "knowledge.policy",
    "knowledge.examples",
)


@pytest.mark.asyncio
async def test_tac04_trace_contains_all_keys_including_timings() -> None:
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    await director.handle_turn(turn)

    keys = trace.keys_for(turn.turn_id)
    assert set(TRACE_KEYS).issubset(keys)
    assert "timings" in keys
    assert set(TRACE_KEYS) == {
        "comprehension",
        "plan",
        "retrieved",
        "prompt_text",
        "generated_text",
        "evaluation",
        "decision",
    }

    comprehension = trace.get(turn.turn_id, "comprehension")
    assert not isinstance(comprehension, Comprehension)
    assert isinstance(comprehension, dict)
    assert comprehension["intent"] == "chat"
    assert comprehension["risk"] in ("bajo", "medio", "alto")

    plan = trace.get(turn.turn_id, "plan")
    assert isinstance(plan, dict)
    assert isinstance(plan["capabilities"], list)
    assert plan["capabilities"] == ["knowledge.history", "knowledge.context"]

    retrieved = trace.get(turn.turn_id, "retrieved")
    assert isinstance(retrieved, dict)
    assert set(retrieved.keys()) == set(plan["capabilities"])

    prompt_text = trace.get(turn.turn_id, "prompt_text")
    assert isinstance(prompt_text, str)
    assert prompt_text.strip()
    assert "hola Diana" in prompt_text

    generated_text = trace.get(turn.turn_id, "generated_text")
    assert isinstance(generated_text, str)
    assert generated_text == "draft"

    evaluation = trace.get(turn.turn_id, "evaluation")
    assert isinstance(evaluation, dict)
    for dim in _EVAL_DIMS:
        assert dim in evaluation
        assert isinstance(evaluation[dim], (int, float))
        assert 0.0 <= float(evaluation[dim]) <= 1.0

    decision = trace.get(turn.turn_id, "decision")
    assert isinstance(decision, dict)
    assert decision["draft_text"] == "draft"
    assert decision["action"] in ("approve", "escalate")
    assert decision["reason"]
    assert isinstance(decision["evaluation"], dict)


@pytest.mark.asyncio
async def test_director_plan_omits_history_when_needs_history_false() -> None:
    """Anexo C.3 blast: plan/retrieved omit knowledge.history when needs_history is false."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                needs_history=False,
                needs_context=True,
                needs_memory=False,
                needs_policy=False,
                needs_examples=False,
                needs_schedule=False,
            ),
            _profile(),
        ],
        text_responses=["draft without forced history"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    assert isinstance(decision, Decision)
    assert decision.action in ("approve", "escalate")

    plan = trace.get(turn.turn_id, "plan")
    assert isinstance(plan, dict)
    assert "knowledge.history" not in plan["capabilities"]
    assert "knowledge.context" in plan["capabilities"]
    assert plan["capabilities"] == ["knowledge.context"]

    retrieved = trace.get(turn.turn_id, "retrieved")
    assert isinstance(retrieved, dict)
    assert set(retrieved.keys()) == set(plan["capabilities"])
    assert "knowledge.history" not in retrieved

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 3


@pytest.mark.asyncio
async def test_director_empty_plan_when_all_needs_false() -> None:
    """Anexo C.3 blast: all needs_* false → empty plan/retrieved; pipeline completes."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                needs_history=False,
                needs_context=False,
                needs_memory=False,
                needs_policy=False,
                needs_examples=False,
                needs_schedule=False,
            ),
            _profile(),
        ],
        text_responses=["draft with empty knowledge plan"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    assert isinstance(decision, Decision)
    assert decision.action in ("approve", "escalate")
    assert decision.draft_text == "draft with empty knowledge plan"

    plan = trace.get(turn.turn_id, "plan")
    assert isinstance(plan, dict)
    assert plan["capabilities"] == []

    retrieved = trace.get(turn.turn_id, "retrieved")
    assert isinstance(retrieved, dict)
    assert retrieved == {}
    assert set(retrieved.keys()) == set(plan["capabilities"])

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 3


@pytest.mark.asyncio
async def test_registry_isolation_history_uses_turn_chat_id() -> None:
    history = InMemoryMessageHistory(
        {
            42: [{"role": "vip", "text": "from-42"}],
            99: [{"role": "vip", "text": "from-99"}],
        }
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                needs_history=True,
                needs_context=True,
                needs_memory=True,
                needs_policy=True,
                needs_examples=True,
                needs_schedule=True,
            ),
            _profile(),
        ],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(llm, history_port=history)
    turn = _turn(chat_id=42)
    await director.handle_turn(turn)

    retrieved = trace.get(turn.turn_id, "retrieved")
    assert isinstance(retrieved, dict)
    assert retrieved["knowledge.history"] == [
        {"autor": "vip", "texto": "from-42", "timestamp": ""},
    ]
    ctx = retrieved["knowledge.context"]
    assert isinstance(ctx, dict)
    assert ctx["waiting_for_reply_since"] == ""
    assert ctx["is_first_message_of_day"] is True
    assert "dia_semana" in ctx
    assert "hora_actual" in ctx
    # H9: schedule is a real seat — dict payload, never None when planned.
    schedule = retrieved["knowledge.schedule"]
    assert isinstance(schedule, dict)
    assert schedule["tipo"] in {"actividad", "respuesta_libre"}
    # Remaining planned stub caps must be present and None (not vacuous omission).
    for cap in _STUB_CAPS:
        assert cap in retrieved
        assert retrieved[cap] is None
    plan = trace.get(turn.turn_id, "plan")
    assert plan["capabilities"] == [
        "knowledge.history",
        "knowledge.context",
        "knowledge.memory",
        "knowledge.policy",
        "knowledge.examples",
        "knowledge.schedule",
    ]


def test_director_source_has_no_llm_control_flow() -> None:
    """TAC-01 defense-in-depth: Director must not call structured LLM or import llm."""
    import ast
    import inspect

    from diana.cognitive import director as director_mod

    source = inspect.getsource(director_mod)
    assert "generate_structured" not in source
    assert "LLMProvider" not in source
    assert "diana.llm" not in source
    assert "mean(" not in source
    assert "overall_score" not in source

    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any(
        mod == "diana.llm" or mod.startswith("diana.llm.") for mod in imported
    )


@pytest.mark.asyncio
async def test_status_sink_receives_pipeline_transitions() -> None:
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    sink = InMemoryTurnStatusSink()
    director, _, _ = make_director(llm, status_sink=sink)
    turn = _turn()
    await director.handle_turn(turn)

    statuses = [s for _, s in sink.transitions]
    assert statuses == [
        TurnStatus.ANALYZING.value,
        TurnStatus.PLANNING.value,
        TurnStatus.RETRIEVING.value,
        TurnStatus.BUILDING_CONTEXT.value,
        TurnStatus.GENERATING.value,
        TurnStatus.EVALUATING.value,
        TurnStatus.DECIDING.value,
    ]
    assert all(tid == turn.turn_id for tid, _ in sink.transitions)


@pytest.mark.asyncio
async def test_persona_appears_in_traced_prompt() -> None:
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(llm, persona="PERSONA-MARKER-ABC")
    turn = _turn(text="vip-text-here")
    await director.handle_turn(turn)
    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "PERSONA-MARKER-ABC" in prompt
    assert "vip-text-here" in prompt


@pytest.mark.asyncio
async def test_generator_empty_fails_before_evaluator() -> None:
    """E.4: permanent empty generation aborts before Evaluator/Decider."""
    from diana.cognitive.exceptions import GeneratorEmptyOutputError
    from diana.cognitive.models import EvaluationProfile

    llm = FakeLLM(
        structured_responses=[
            _comprehension(risk="bajo"),
            # Evaluator profile must never be consumed on gen fail.
            _profile(safety=0.9),
        ],
        text_responses=["", "  "],
    )
    sink = InMemoryTurnStatusSink()
    director, trace, _ = make_director(llm, status_sink=sink)
    turn = _turn()
    with pytest.raises(GeneratorEmptyOutputError) as ei:
        await director.handle_turn(turn)
    assert str(ei.value) == "generador_salida_vacia"
    assert ei.value.reason == "generador_salida_vacia"

    keys = trace.keys_for(turn.turn_id)
    assert "generated_text" not in keys
    assert "evaluation" not in keys
    assert "decision" not in keys

    statuses = [s for _, s in sink.transitions]
    assert TurnStatus.GENERATING.value in statuses
    assert TurnStatus.EVALUATING.value not in statuses
    assert TurnStatus.DECIDING.value not in statuses
    assert statuses[-1] == TurnStatus.FAILED.value

    # Only Analyst structured call — no EvaluationProfile structured call.
    structured = [c for c in llm.calls if c[0] == "generate_structured"]
    assert len(structured) == 1
    assert structured[0][1]["schema"] is not EvaluationProfile
    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    assert len(generate_calls) == 2


@pytest.mark.asyncio
async def test_pipeline_exception_marks_failed_status() -> None:
    llm = FakeLLM(
        structured_responses=[],  # Analyst fails empty queue
        text_responses=[],
    )
    sink = InMemoryTurnStatusSink()
    director, _, _ = make_director(llm, status_sink=sink)
    turn = _turn()
    with pytest.raises(RuntimeError):
        await director.handle_turn(turn)
    assert sink.transitions[-1] == (turn.turn_id, TurnStatus.FAILED.value)


@pytest.mark.asyncio
async def test_director_passes_historial_to_analyst() -> None:
    history = InMemoryMessageHistory(
        {
            42: [
                {
                    "role": "vip",
                    "text": "hist-vip-XYZ",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "telegram_message_id": 1,
                },
                {
                    "role": "owner",
                    "text": "hist-owner-UVW",
                    "timestamp": "2026-01-01T10:01:00Z",
                    "telegram_message_id": 2,
                },
                {
                    "role": "bot",
                    "text": "hist-bot-SHOULD-ABSENT",
                    "timestamp": "2026-01-01T10:02:00Z",
                    "telegram_message_id": 3,
                },
            ]
        }
    )
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    await director.handle_turn(_turn(chat_id=42, text="current-msg"))

    analyst_messages = llm.calls[0][1]["messages"]
    flat = " ".join(m.get("content", "") for m in analyst_messages)
    assert "hist-vip-XYZ" in flat
    assert "hist-owner-UVW" in flat
    assert "dueña" in flat  # owner → dueña mapping
    assert "hist-bot-SHOULD-ABSENT" not in flat
    assert "current-msg" in flat


@pytest.mark.asyncio
async def test_director_analyst_history_respects_limit_8() -> None:
    """Default analyst_history_limit=8: only the last 8 human (vip/dueña) lines.

    History ends with an owner line so the open VIP burst is empty (current turn
    text is not yet appended). Otherwise trailing VIP rows would be stripped as
    the open burst and historial would be empty.
    """
    older = [
        {
            "role": "vip",
            "text": f"hist-old-{i:02d}-SHOULD-ABSENT",
            "timestamp": f"2026-01-01T09:{i:02d}:00Z",
        }
        for i in range(5)
    ]
    window = [
        {
            "role": "vip",
            "text": f"hist-win-{i:02d}-KEEP",
            "timestamp": f"2026-01-01T10:{i:02d}:00Z",
        }
        for i in range(8)
    ]
    closed = [
        {
            "role": "owner",
            "text": "hist-owner-end-KEEP",
            "timestamp": "2026-01-01T11:00:00Z",
        }
    ]
    # 5 older + 8 window + 1 owner = 14 human; limit 8 → last 8 = win1..win7 + owner
    history = InMemoryMessageHistory({42: older + window + closed})
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history, analyst_history_limit=8)
    await director.handle_turn(_turn(chat_id=42, text="current-msg"))

    analyst_messages = llm.calls[0][1]["messages"]
    flat = " ".join(m.get("content", "") for m in analyst_messages)
    for i in range(5):
        assert f"hist-old-{i:02d}-SHOULD-ABSENT" not in flat
    assert "hist-win-00-KEEP" not in flat  # falls off 8-line window
    for i in range(1, 8):
        assert f"hist-win-{i:02d}-KEEP" in flat
    assert "hist-owner-end-KEEP" in flat


@pytest.mark.asyncio
async def test_director_excludes_current_vip_message_from_historial() -> None:
    """Current turn must not appear twice (turno_actual + historial tail)."""
    history = InMemoryMessageHistory(
        {
            42: [
                {
                    "role": "vip",
                    "text": "older-vip",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "telegram_message_id": 10,
                },
                {
                    "role": "owner",
                    "text": "owner replied",
                    "timestamp": "2026-01-01T10:02:00Z",
                    "telegram_message_id": 11,
                },
                {
                    "role": "vip",
                    "text": "current-msg",
                    "timestamp": "2026-01-01T10:05:00Z",
                    "telegram_message_id": 99,
                },
            ]
        }
    )
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    turn = IncomingTurn(
        turn_id=uuid4(),
        chat_id=42,
        text="current-msg",
        telegram_message_id=99,
    )
    await director.handle_turn(turn)

    analyst_messages = llm.calls[0][1]["messages"]
    user = next(m["content"] for m in analyst_messages if m.get("role") == "user")
    assert "turno_actual:\ncurrent-msg" in user
    # Only one occurrence of current-msg overall (turno_actual), not also in history.
    assert user.count("current-msg") == 1
    assert "older-vip" in user
    assert "owner replied" in user


@pytest.mark.asyncio
async def test_director_excludes_entire_open_vip_burst_from_historial() -> None:
    """Open trailing VIP burst lives only in turno_actual (orchestrator coalesce)."""
    history = InMemoryMessageHistory(
        {
            42: [
                {
                    "role": "owner",
                    "text": "prev owner",
                    "timestamp": "2026-01-01T09:00:00Z",
                    "telegram_message_id": 1,
                },
                {
                    "role": "vip",
                    "text": "burst-1",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "telegram_message_id": 10,
                },
                {
                    "role": "vip",
                    "text": "burst-2",
                    "timestamp": "2026-01-01T10:05:00Z",
                    "telegram_message_id": 99,
                },
            ]
        }
    )
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    turn = IncomingTurn(
        turn_id=uuid4(),
        chat_id=42,
        text="(el VIP envió varios mensajes seguidos)\nburst-1\nburst-2",
        telegram_message_id=99,
    )
    await director.handle_turn(turn)

    analyst_messages = llm.calls[0][1]["messages"]
    user = next(m["content"] for m in analyst_messages if m.get("role") == "user")
    assert "burst-1" in user
    assert "burst-2" in user
    # Burst lines only in turno_actual, not duplicated as historial rows.
    assert user.count("burst-1") == 1
    assert user.count("burst-2") == 1
    assert "prev owner" in user


@pytest.mark.asyncio
async def test_director_excludes_trailing_vip_text_when_message_id_missing() -> None:
    """Open VIP tail is dropped even without telegram_message_id (burst contract)."""
    history = InMemoryMessageHistory(
        {
            42: [
                {"role": "vip", "text": "prior", "timestamp": "t1"},
                {"role": "vip", "text": "dup-current", "timestamp": "t2"},
            ]
        }
    )
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    # Orchestrator coalesce puts the full open burst in turno_actual.
    await director.handle_turn(
        _turn(
            chat_id=42,
            text="(el VIP envió varios mensajes seguidos)\nprior\ndup-current",
        )
    )
    user = next(
        m["content"] for m in llm.calls[0][1]["messages"] if m.get("role") == "user"
    )
    assert user.count("dup-current") == 1
    assert user.count("prior") == 1
    assert "turno_actual:" in user


@pytest.mark.asyncio
async def test_director_filters_bot_before_applying_human_limit() -> None:
    """Oversample + filter: bot-heavy tail still fills limit with vip/owner lines."""
    rows: list[dict] = []
    # Older VIP lines that must survive after bot filter + limit=3
    for i in range(3):
        rows.append(
            {
                "role": "vip",
                "text": f"keep-human-{i}",
                "timestamp": f"2026-01-01T08:{i:02d}:00Z",
            }
        )
    # Interleaved bots that would starve a raw limit=3 window
    for i in range(10):
        rows.append(
            {
                "role": "bot",
                "text": f"bot-noise-{i}",
                "timestamp": f"2026-01-01T09:{i:02d}:00Z",
            }
        )
    rows.append(
        {
            "role": "owner",
            "text": "keep-owner",
            "timestamp": "2026-01-01T10:00:00Z",
        }
    )
    history = InMemoryMessageHistory({42: rows})
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history, analyst_history_limit=3)
    await director.handle_turn(_turn(chat_id=42, text="now"))
    flat = " ".join(m.get("content", "") for m in llm.calls[0][1]["messages"])
    assert "bot-noise" not in flat
    # Last 3 human lines: keep-human-1, keep-human-2, keep-owner (or similar tail)
    assert "keep-owner" in flat
    assert "keep-human-2" in flat
    assert "keep-human-1" in flat
    assert "keep-human-0" not in flat  # trimmed by human limit=3


@pytest.mark.asyncio
async def test_director_historial_excludes_unknown_roles_and_other_chats() -> None:
    history = InMemoryMessageHistory(
        {
            42: [
                {"role": "vip", "text": "from-42", "timestamp": "t1"},
                {"role": "owner", "text": "owner-42", "timestamp": "t2"},
                {"role": "bot", "text": "bot-42", "timestamp": "t3"},
                {"role": "system", "text": "system-42-ABSENT", "timestamp": "t4"},
                {"role": "assistant", "text": "assistant-42-ABSENT", "timestamp": "t5"},
            ],
            99: [
                {"role": "vip", "text": "from-99-ABSENT", "timestamp": "t9"},
            ],
        }
    )
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    await director.handle_turn(_turn(chat_id=42, text="now"))
    flat = " ".join(m.get("content", "") for m in llm.calls[0][1]["messages"])
    assert "from-42" in flat
    assert "owner-42" in flat
    assert "dueña" in flat
    assert "bot-42" not in flat
    assert "system-42-ABSENT" not in flat
    assert "assistant-42-ABSENT" not in flat
    assert "from-99-ABSENT" not in flat


def test_map_history_messages_edge_coercion() -> None:
    mapped = CognitiveDirector._map_history_messages(
        [
            {"role": "vip", "text": None, "timestamp": None},
            {"role": None, "text": "skip", "timestamp": "t"},
            {"role": "owner", "text": "ok", "timestamp": 12345},
            "not-a-dict",  # type: ignore[list-item]
        ]
    )
    assert len(mapped) == 2
    assert mapped[0].autor == "vip"
    assert mapped[0].texto == ""
    assert mapped[0].timestamp == ""
    assert mapped[1].autor == "dueña"
    assert mapped[1].texto == "ok"
    assert mapped[1].timestamp == "12345"


@pytest.mark.asyncio
async def test_director_analyst_schema_fail_no_plan_trace() -> None:
    from diana.cognitive.exceptions import AnalystSchemaInvalidError

    invalid = {"intent": "only"}
    llm = FakeLLM(structured_responses=[invalid, invalid], text_responses=[])
    sink = InMemoryTurnStatusSink()
    director, trace, _ = make_director(llm, status_sink=sink)
    turn = _turn()
    with pytest.raises(AnalystSchemaInvalidError) as exc_info:
        await director.handle_turn(turn)
    assert str(exc_info.value) == "analista_schema_invalido"
    assert "plan" not in trace.keys_for(turn.turn_id)
    assert "comprehension" not in trace.keys_for(turn.turn_id)
    statuses = [s for _, s in sink.transitions]
    assert TurnStatus.ANALYZING.value in statuses
    assert TurnStatus.PLANNING.value not in statuses
    assert statuses[-1] == TurnStatus.FAILED.value


@pytest.mark.asyncio
async def test_director_passes_included_blocks_to_evaluator() -> None:
    """Included capability names from non-null knowledge appear in Evaluator messages."""
    history = InMemoryMessageHistory(
        {42: [{"role": "vip", "text": "prior-from-42-HISTORY-BODY"}]}
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(needs_history=True, needs_context=True),
            _profile(),
        ],
        text_responses=["draft for vip"],
    )
    director, _, _ = make_director(llm, history_port=history)
    await director.handle_turn(_turn(chat_id=42, text="hola Diana"))

    # Evaluator is the second generate_structured call (after Analyst).
    eval_call = llm.calls[2]
    assert eval_call[0] == "generate_structured"
    assert eval_call[1]["schema"].__name__ == "EvaluationProfile"
    flat = " ".join(m.get("content", "") for m in eval_call[1]["messages"])
    assert "knowledge.history" in flat
    assert "knowledge.context" in flat
    # Anti-contamination: raw history body must not be dumped into Evaluator prompt.
    assert "prior-from-42-HISTORY-BODY" not in flat
    # Policy still null in F1 stubs — no accidental policy body dump.
    assert "SECRET-POLICY-BODY" not in flat


@pytest.mark.asyncio
async def test_director_forwards_essential_knowledge_to_evaluator() -> None:
    """The Evaluator receives the ESSENTIAL evidence blocks (policy/memory/profile)
    as fenced content — while the style-heavy history body stays out (cost cap)."""
    history = InMemoryMessageHistory(
        {42: [{"role": "vip", "text": "HISTORY-BODY-NOT-FORWARDED", "telegram_message_id": 1}]}
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(needs_history=True),
            _profile(),
        ],
        text_responses=["draft for vip"],
    )
    director, _, _ = make_director(llm, history_port=history)
    overrides = {
        "knowledge.history": "HISTORY-BODY-NOT-FORWARDED",
        "knowledge.policy": ["Trigger: promo | Rule: never offer discounts"],
        "knowledge.memory": ["[gustos] le gusta el café"],
    }
    await director.handle_turn(
        _turn(chat_id=42, text="¿hay promoción?"), knowledge_overrides=overrides
    )

    eval_call = llm.calls[2]
    assert eval_call[0] == "generate_structured"
    flat = " ".join(m.get("content", "") for m in eval_call[1]["messages"])
    # Essential evidence travels (fenced product data).
    assert "never offer discounts" in flat
    assert "le gusta el café" in flat
    # Style-heavy history is NOT duplicated into the Evaluator payload.
    assert "HISTORY-BODY-NOT-FORWARDED" not in flat
    assert "raw_llm_output" not in flat


@pytest.mark.asyncio
async def test_director_prompt_uses_built_context_current_turn_last() -> None:
    """Trace prompt_text is a string with Current VIP message after knowledge/comprehension."""
    history = InMemoryMessageHistory(
        {42: [{"role": "vip", "text": "prior-hist-line", "telegram_message_id": 1}]}
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(needs_history=True, needs_context=True),
            _profile(),
        ],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(llm, history_port=history)
    turn = _turn(chat_id=42, text="CURRENT-TURN-BODY")
    await director.handle_turn(turn)

    prompt = trace.get(turn.turn_id, "prompt_text")
    assert isinstance(prompt, str)
    headings = [line for line in prompt.splitlines() if line.startswith("## ")]
    assert headings[0] == "## Persona"
    assert headings[-1] == "## Current VIP message"
    assert "## Comprehension" in headings
    assert prompt.index("## Comprehension") < prompt.index("## Current VIP message")
    assert "CURRENT-TURN-BODY" in prompt


@pytest.mark.asyncio
async def test_director_context_exceeds_limit_no_decision() -> None:
    """Size fail aborts before Decision; typed error; no Generator text call."""
    from diana.cognitive.exceptions import ContextExceedsLimitError

    history = InMemoryMessageHistory(
        {
            42: [
                {
                    "role": "vip",
                    "text": "HUGE-HISTORY-" + ("X" * 500),
                    "telegram_message_id": 1,
                }
            ]
        }
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(needs_history=True, needs_context=True),
        ],
        text_responses=["should-not-be-used"],
    )
    sink = InMemoryTurnStatusSink()
    director, trace, _ = make_director(
        llm,
        history_port=history,
        status_sink=sink,
        max_prompt_chars=80,
    )
    turn = _turn(chat_id=42, text="now")
    with pytest.raises(ContextExceedsLimitError) as ei:
        await director.handle_turn(turn)
    assert str(ei.value) == "contexto_excede_limite"
    assert ei.value.reason == "contexto_excede_limite"
    keys = trace.keys_for(turn.turn_id)
    assert "decision" not in keys
    assert "generated_text" not in keys
    # Store happens only after successful build — no prompt_text on fail.
    assert "prompt_text" not in keys
    # Generator uses generate (text); size fail must not call it.
    assert not any(c[0] == "generate" for c in llm.calls)
    statuses = [s for _, s in sink.transitions]
    assert TurnStatus.BUILDING_CONTEXT.value in statuses
    assert TurnStatus.GENERATING.value not in statuses
    assert statuses[-1] == TurnStatus.FAILED.value


@pytest.mark.asyncio
async def test_director_evaluator_schema_fail_no_decision_trace() -> None:
    from diana.cognitive.exceptions import EvaluatorSchemaInvalidError

    incomplete = {d: 0.5 for d in _EVAL_DIMS if d != "empathy"}
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            incomplete,
            incomplete,
        ],
        text_responses=["draft text"],
    )
    sink = InMemoryTurnStatusSink()
    director, trace, _ = make_director(llm, status_sink=sink)
    turn = _turn()
    with pytest.raises(EvaluatorSchemaInvalidError) as ei:
        await director.handle_turn(turn)
    assert str(ei.value) == "evaluador_schema_invalido"
    keys = trace.keys_for(turn.turn_id)
    assert "decision" not in keys
    assert "evaluation" not in keys
    assert "generated_text" in keys
    statuses = [s for _, s in sink.transitions]
    assert TurnStatus.EVALUATING.value in statuses
    assert TurnStatus.DECIDING.value not in statuses
    assert statuses[-1] == TurnStatus.FAILED.value



@pytest.mark.asyncio
async def test_style_rules_reach_prompt_text() -> None:
    """J.1: Director passes style_rules into ContextBuilder persona section."""
    distinctive = "Preguntas: solo cierre '?', nunca abre con '¿'. Regla inquebrantable."
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(
        llm,
        persona="Eres Diana, 27 años.",
        style_rules=[distinctive, "Máximo 2-3 líneas por mensaje."],
    )
    turn = _turn(text="vip-style-check")
    await director.handle_turn(turn)
    prompt = trace.get(turn.turn_id, "prompt_text")
    assert isinstance(prompt, str)
    assert "Eres Diana, 27 años." in prompt
    assert distinctive in prompt
    assert "Máximo 2-3 líneas por mensaje." in prompt
    assert "vip-style-check" in prompt

# ── H4 pregunta_repetida early-exit ───────────────────────────────────


@pytest.mark.asyncio
async def test_repetition_early_exit_skips_generator_evaluator_planner() -> None:
    """3× same intent → escalate pregunta_repetida; Planner/Gen/Eval not called."""
    intents = InMemoryRecentIntents()
    intents.seed(42, ["precio", "precio"])  # 2 prior; current makes streak 3
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="precio", risk="bajo"),
            # Evaluator must NOT be called; if it is, structured queue empties
            _profile(safety=0.9),
        ],
        text_responses=["should-not-generate"],
    )
    director, trace, _ = make_director(
        llm,
        recent_intents=intents,
        repetition_guard=RepetitionGuard(threshold=3),
    )
    # Spy collaborators after construction
    director._planner.plan = MagicMock(side_effect=director._planner.plan)  # type: ignore[method-assign]
    director._generator.generate = AsyncMock(side_effect=director._generator.generate)  # type: ignore[method-assign]
    director._evaluator.evaluate = AsyncMock(side_effect=director._evaluator.evaluate)  # type: ignore[method-assign]

    turn = _turn(chat_id=42, text="otra vez el precio")
    decision = await director.handle_turn(turn)

    assert decision.action == "escalate"
    assert decision.reason == "pregunta_repetida"
    assert decision.draft_text is None
    assert trace.get(turn.turn_id, "comprehension") is not None
    assert trace.get(turn.turn_id, "decision") is not None
    assert trace.get(turn.turn_id, "plan") is None
    assert trace.get(turn.turn_id, "generated_text") is None
    director._planner.plan.assert_not_called()  # type: ignore[attr-defined]
    director._generator.generate.assert_not_called()  # type: ignore[attr-defined]
    director._evaluator.evaluate.assert_not_called()  # type: ignore[attr-defined]
    # Analyst only: one structured call
    methods = [name for name, _ in llm.calls]
    assert methods == ["generate_structured"]


@pytest.mark.asyncio
async def test_repetition_not_triggered_with_two_total() -> None:
    """1 prior same intent → full pipeline continues (approve path)."""
    intents = InMemoryRecentIntents()
    intents.seed(42, ["precio"])  # streak would be 2 < 3
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="precio", risk="bajo"),
            _profile(safety=0.9),
        ],
        text_responses=["Full path draft"],
    )
    director, trace, _ = make_director(
        llm,
        recent_intents=intents,
        repetition_guard=RepetitionGuard(threshold=3),
    )
    turn = _turn(chat_id=42, text="precio de nuevo")
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.draft_text == "Full path draft"
    assert trace.get(turn.turn_id, "plan") is not None
    assert trace.get(turn.turn_id, "generated_text") == "Full path draft"
    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]

@pytest.mark.asyncio
async def test_director_timings_include_persona_and_voice_buckets() -> None:
    """Retriever timing map always sets persona_facts_ms and voice_patterns_ms."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                needs_history=False,
                needs_context=False,
                needs_persona_facts=True,
                needs_voice_patterns=True,
            ),
            _profile(),
        ],
        text_responses=["draft"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    await director.handle_turn(turn)

    timings = trace.get(turn.turn_id, "timings")
    assert isinstance(timings, dict)
    assert "persona_facts_ms" in timings
    assert "voice_patterns_ms" in timings
    assert timings["persona_facts_ms"] >= 0.0
    assert timings["voice_patterns_ms"] >= 0.0
    # Capabilities planned should include both knowledge keys when needs_* true.
    plan = trace.get(turn.turn_id, "plan")
    assert "knowledge.persona_facts" in plan["capabilities"]
    assert "knowledge.voice_patterns" in plan["capabilities"]
    # Existing buckets still present when any retriever ran.
    assert "memory_retriever_ms" in timings
    assert "policy_retriever_ms" in timings
    assert "examples_retriever_ms" in timings


# --- Naturalness 1× redraft (Director pre-Decider MVP) ---


@pytest.mark.asyncio
async def test_naturalness_above_min_no_redraft() -> None:
    """High naturalness: TAC-01 three LLM calls; draft unchanged; no redraft."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.9),
        ],
        text_responses=["draft-a"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 3
    assert decision.draft_text == "draft-a"
    assert decision.action == "approve"
    timings = trace.get(turn.turn_id, "timings")
    assert isinstance(timings, dict)
    assert "naturalness_redraft" not in timings


@pytest.mark.asyncio
async def test_naturalness_below_min_redrafts_once() -> None:
    """Low naturalness → exactly one extra G+E; final draft/eval from second attempt."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.2),
            _profile(naturalness=0.9),
        ],
        text_responses=["draft-low", "draft-high"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 5
    assert decision.draft_text == "draft-high"
    assert decision.evaluation.naturalness == 0.9
    assert decision.action == "approve"

    assert trace.get(turn.turn_id, "generated_text") == "draft-high"
    evaluation = trace.get(turn.turn_id, "evaluation")
    assert isinstance(evaluation, dict)
    assert evaluation["naturalness"] == 0.9
    # Exactly one decision store (Decider once).
    decision_payload = trace.get(turn.turn_id, "decision")
    assert isinstance(decision_payload, dict)
    assert decision_payload["draft_text"] == "draft-high"

    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    assert len(generate_calls) == 2
    # Redraft must NOT use a byte-identical prompt (the old behavior re-rolled
    # the same robotic output at temperature=0.7). The second call must append
    # a `--- REDRAFT ---` remediation block.
    first_user = generate_calls[0][1]["messages"][1]["content"]
    second_user = generate_calls[1][1]["messages"][1]["content"]
    assert second_user != first_user
    assert second_user.startswith(first_user), (
        "redraft prompt must preserve the original prompt_final as a prefix"
    )
    assert "--- REDRAFT ---" in second_user
    assert "naturalness" in second_user.lower()
    # Spanish persona voice
    assert "Reescríbela" in second_user

    timings = trace.get(turn.turn_id, "timings")
    assert isinstance(timings, dict)
    assert timings.get("naturalness_redraft") == 1.0
    # Audit flag must not inflate total_ms (sum only *_ms duration keys).
    ms_sum = sum(
        v for k, v in timings.items() if k.endswith("_ms") and k != "total_ms"
    )
    assert timings["total_ms"] == pytest.approx(ms_sum)
    assert "generator_redraft_ms" in timings
    assert "evaluator_redraft_ms" in timings


@pytest.mark.asyncio
async def test_naturalness_redraft_forwards_knowledge_to_both_evaluations() -> None:
    """Both Evaluator calls (first + naturalness redraft) receive the essential
    knowledge evidence — a silent regression if the redraft drops it."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.2),  # below min → redraft
            _profile(naturalness=0.9),
        ],
        text_responses=["draft-low", "draft-high"],
    )
    director, _, _ = make_director(llm)
    overrides = {"knowledge.policy": ["Trigger: promo | Rule: never offer discounts"]}
    decision = await director.handle_turn(_turn(), knowledge_overrides=overrides)
    assert decision.action == "approve"

    # call order: analyst(0) gen(1) eval(2) gen_redraft(3) eval(4)
    eval_indexes = [i for i, c in enumerate(llm.calls) if c[0] == "generate_structured"]
    assert len(eval_indexes) == 3  # analyst + two evaluator calls
    for i in eval_indexes[1:]:
        flat = " ".join(m.get("content", "") for m in llm.calls[i][1]["messages"])
        assert "never offer discounts" in flat


@pytest.mark.asyncio
async def test_naturalness_equal_min_no_redraft() -> None:
    """Boundary: naturalness == min (0.5) does not redraft."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.5),
        ],
        text_responses=["draft-boundary"],
    )
    director, _, _ = make_director(llm)
    decision = await director.handle_turn(_turn())

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 3
    assert decision.draft_text == "draft-boundary"


@pytest.mark.asyncio
async def test_naturalness_redraft_never_third_generate() -> None:
    """Second naturalness still low → no third generate; decide on second draft."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.1),
            _profile(naturalness=0.1),
        ],
        text_responses=["a", "b"],
    )
    director, _, _ = make_director(llm)
    decision = await director.handle_turn(_turn())

    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    assert len(generate_calls) == 2
    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert decision.draft_text == "b"
    assert decision.evaluation.naturalness == 0.1
    assert decision.action == "approve"


@pytest.mark.asyncio
async def test_naturalness_redraft_then_decide_once() -> None:
    """After redraft, Decider runs once; single decision payload in trace."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.1),
            _profile(naturalness=0.95, safety=0.95),
        ],
        text_responses=["stiff", "natural"],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.reason == "ok_for_human_review"
    assert decision.draft_text == "natural"
    keys = trace.keys_for(turn.turn_id)
    assert "decision" in keys
    # Overwrite semantics: one decision key, final payload only.
    payload = trace.get(turn.turn_id, "decision")
    assert isinstance(payload, dict)
    assert payload["action"] == "approve"
    assert payload["draft_text"] == "natural"


# --- Redraft uses a variant prompt (not the same prompt_final) ---


@pytest.mark.asyncio
async def test_redraft_prompt_preserves_persona_and_current_message() -> None:
    """Redraft prompt keeps the original persona and VIP message as a prefix."""
    from diana.cognitive.context_builder import ContextBuilder
    from diana.cognitive.models import Comprehension

    builder = ContextBuilder()
    persona_text = "Eres Diana. Tono cálido."
    built = builder.build(
        _turn(text="hola VIP"),
        _comprehension(),
        knowledge={},
        persona=persona_text,
    )
    redraft = _build_redraft_prompt(built.prompt_final, 0.5)
    # Persona and current VIP message must be carried over
    assert persona_text in redraft
    assert "hola VIP" in redraft
    # And the redraft marker must be appended
    assert "--- REDRAFT ---" in redraft


@pytest.mark.asyncio
async def test_redraft_uses_distinct_user_message() -> None:
    """The two generate() calls in a redraft must send DIFFERENT user content."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.2),
            _profile(naturalness=0.9),
        ],
        text_responses=["first", "second"],
    )
    director, _, _ = make_director(llm)
    await director.handle_turn(_turn())

    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    assert len(generate_calls) == 2
    first = generate_calls[0][1]["messages"][1]["content"]
    second = generate_calls[1][1]["messages"][1]["content"]
    # They must not be byte-identical (the whole point of this fix)
    assert first != second
    # But second must extend first (preserves all original context)
    assert second.startswith(first)
    # And include a remediation hint
    assert "REDRAFT" in second or "REDRAFT" in second.upper()


@pytest.mark.asyncio
async def test_redraft_marker_includes_concrete_persona_guidance() -> None:
    """The redraft reminder should mention persona voice cues (muletillas, etc.)."""
    from diana.cognitive.director import _build_redraft_prompt

    redraft = _build_redraft_prompt("base", 0.5)
    # Concrete persona knobs the LLM can aim at
    assert "muletilla" in redraft.lower() or "muletillas" in redraft.lower()
    # Spanish-language reminder (matches the persona)
    assert "Reescríbela" in redraft or "reescribela" in redraft.lower()


def test_redraft_marker_includes_threshold_value() -> None:
    """The reminder interpolates the actual naturalness_min threshold so the LLM
    has a numeric anchor for the remediation.
    """
    r050 = _build_redraft_prompt("base", 0.5)
    r070 = _build_redraft_prompt("base", 0.7)
    # Different thresholds → different prompts
    assert r050 != r070
    # Numeric threshold is interpolated (e.g. "0.50", "0.70")
    assert "0.50" in r050
    assert "0.70" in r070
    # Generic phrase is replaced, not duplicated
    assert "naturalness baja" not in r050
    assert "naturalness baja" not in r070


@pytest.mark.asyncio
async def test_no_redraft_means_no_reminder_marker() -> None:
    """When naturalness is above threshold, the prompt sent to the LLM is
    NOT contaminated with the redraft marker.
    """
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.9),
        ],
        text_responses=["only-one"],
    )
    director, _, _ = make_director(llm)
    await director.handle_turn(_turn())

    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    assert len(generate_calls) == 1
    user_content = generate_calls[0][1]["messages"][1]["content"]
    assert "--- REDRAFT ---" not in user_content


@pytest.mark.asyncio
async def test_naturalness_second_generate_empty_fail_closed() -> None:
    """Second generate permanently empty → GeneratorEmptyOutputError; no decision."""
    from diana.cognitive.exceptions import GeneratorEmptyOutputError

    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.2),
            # Second eval must never be consumed.
            _profile(naturalness=0.9),
        ],
        # First G ok; second G: empty + retry empty → GeneratorEmptyOutputError.
        text_responses=["draft-low", "", "  "],
    )
    director, trace, _ = make_director(llm)
    turn = _turn()
    with pytest.raises(GeneratorEmptyOutputError) as ei:
        await director.handle_turn(turn)
    assert ei.value.reason == "generador_salida_vacia"

    keys = trace.keys_for(turn.turn_id)
    assert "decision" not in keys
    # First draft/eval may remain (overwrite of draft not completed on empty fail).
    assert "evaluation" in keys
    generate_calls = [c for c in llm.calls if c[0] == "generate"]
    # 1 success + 2 empty attempts on redraft
    assert len(generate_calls) == 3


@pytest.mark.asyncio
async def test_naturalness_custom_min_via_ctor() -> None:
    """Ctor naturalness_min overrides default 0.5 supervised constant."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(),
            _profile(naturalness=0.55),
            _profile(naturalness=0.9),
        ],
        text_responses=["mid", "better"],
    )
    director, _, _ = make_director(llm, naturalness_min=0.6)
    decision = await director.handle_turn(_turn())

    methods = [name for name, _ in llm.calls]
    assert methods == [
        "generate_structured",
        "generate",
        "generate_structured",
        "generate",
        "generate_structured",
    ]
    assert len(llm.calls) == 5
    assert decision.draft_text == "better"


# ── H6 post-Analyst pure saludo cut + IA TemplateGate ───────────────────


def _assert_zero_evaluation(evaluation: EvaluationProfile) -> None:
    assert evaluation.naturalness == 0.0
    assert evaluation.precision == 0.0
    assert evaluation.doctrine == 0.0
    assert evaluation.consistency == 0.0
    assert evaluation.safety == 0.0
    assert evaluation.coverage == 0.0
    assert evaluation.empathy == 0.0


def _wire_stage_spies(director: CognitiveDirector) -> None:
    director._analyst.analyze = AsyncMock(side_effect=director._analyst.analyze)  # type: ignore[method-assign]
    director._planner.plan = MagicMock(side_effect=director._planner.plan)  # type: ignore[method-assign]
    director._generator.generate = AsyncMock(side_effect=director._generator.generate)  # type: ignore[method-assign]
    director._evaluator.evaluate = AsyncMock(side_effect=director._evaluator.evaluate)  # type: ignore[method-assign]
    director._decider.decide = MagicMock(side_effect=director._decider.decide)  # type: ignore[method-assign]


@pytest.mark.asyncio
async def test_h6_short_hola_runs_full_pipeline_generated_greeting() -> None:
    """2026-11-25: pure greeting no longer uses the pool; the Generator writes it."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile()],
        text_responses=["Holaa amor 😊"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        saludo_rng=random.Random(0),
    )
    _wire_stage_spies(director)

    turn = _turn(text="Hola")
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.reason == "saludo_generado"
    assert decision.draft_text == "Holaa amor 😊"
    assert decision.draft_text not in SALUDO_POOL
    assert decision.mode_restriction_applied is None

    assert trace.get(turn.turn_id, "comprehension") is not None
    assert trace.get(turn.turn_id, "plan") is not None
    assert trace.get(turn.turn_id, "evaluation") is not None

    director._analyst.analyze.assert_called_once()  # type: ignore[attr-defined]
    director._planner.plan.assert_called_once()  # type: ignore[attr-defined]
    director._generator.generate.assert_called_once()  # type: ignore[attr-defined]
    director._decider.decide.assert_called_once()  # type: ignore[attr-defined]
    assert any(name == "generate" for name, _ in llm.calls)


@pytest.mark.asyncio
async def test_h6_saludo_cut_sends_when_phatic_auto_send() -> None:
    """Generated greeting is promoted to send when phatic_auto_send is True."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile()],
        text_responses=["Holaa amor 😊"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        saludo_rng=random.Random(0),
        phatic_auto_send=True,
    )
    turn = _turn(text="Hola")
    decision = await director.handle_turn(turn)

    assert decision.action == "send"
    assert decision.reason == "saludo_generado"
    assert decision.draft_text == "Holaa amor 😊"
    assert decision.mode_restriction_applied is None
    assert trace.get(turn.turn_id, "plan") is not None


@pytest.mark.asyncio
async def test_h6_long_hola_request_runs_full_pipeline_even_if_analyst_says_saludar() -> None:
    """A long Hola+request must not take the canned saludo pool."""
    long_text = "Hola, tengo una pregunta sobre el contenido"
    llm = FakeLLM(
        structured_responses=[
            _saludo_comprehension(),
            _profile(safety=0.5),
        ],
        text_responses=["Request path draft"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        phatic_auto_send=True,
    )
    turn = _turn(text=long_text)
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Request path draft"
    assert decision.draft_text not in SALUDO_POOL
    assert trace.get(turn.turn_id, "plan") is not None
    assert any(name == "generate" for name, _ in llm.calls)


@pytest.mark.asyncio
async def test_h6_mixed_saludo_with_emotional_load_runs_full_pipeline() -> None:
    """H6.6.2: ambiguous saludo+carga fails pure cut → full pipeline."""
    mixed_text = "Hola, es que no sé si contarte algo"
    llm = FakeLLM(
        structured_responses=[
            _saludo_comprehension(),
            _profile(safety=0.5),
        ],
        text_responses=["Mixed path draft"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
    )
    turn = _turn(text=mixed_text)
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Mixed path draft"
    assert trace.get(turn.turn_id, "comprehension") is not None
    assert trace.get(turn.turn_id, "plan") is not None
    methods = [name for name, _ in llm.calls]
    assert "generate_structured" in methods
    assert "generate" in methods


@pytest.mark.asyncio
async def test_h6_non_saludar_intent_runs_full_pipeline() -> None:
    """Greeting-like text with non-saludar intent never takes saludo pool cut."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="chat", risk="medio"),
            _profile(safety=0.5),
        ],
        text_responses=["Non-saludar draft"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
    )
    turn = _turn(text="Hola")
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Non-saludar draft"
    assert trace.get(turn.turn_id, "plan") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pool",
    [
        [],
        ["", "  "],
    ],
    ids=["empty_list", "whitespace_only"],
)
async def test_h6_empty_saludo_pool_fails_open_to_full_pipeline(pool: list[str]) -> None:
    """A5/Task2: empty or blank-only pool disables cut → full pipeline."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile(safety=0.5)],
        text_responses=["Empty pool draft"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(pool),
    )
    turn = _turn(text="Hola")
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Empty pool draft"
    assert trace.get(turn.turn_id, "comprehension") is not None
    assert trace.get(turn.turn_id, "plan") is not None
    assert any(name == "generate" for name, _ in llm.calls)


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_h6_checkin_question_does_not_take_saludo_pool() -> None:
    """Regression: 'Que tal como estas?' must not canned-reply Holis."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile(safety=0.5)],
        text_responses=["Real check-in reply"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        saludo_rng=random.Random(0),
        phatic_auto_send=True,
    )
    _wire_stage_spies(director)

    turn = _turn(text="Que tal como estas?")
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Real check-in reply"
    assert trace.get(turn.turn_id, "plan") is not None
    director._planner.plan.assert_called()  # type: ignore[attr-defined]
    director._generator.generate.assert_called()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_h6_generated_greeting_uses_generator_draft_not_pool() -> None:
    """Pure greetings carry whatever the Generator wrote (no fixed pool)."""
    pool = ["Holis 😁", "Holaa", "Hey", "Qué tal"]
    for draft in ("Hola guapo, qué tal tu noche?", "Holaa, por fin apareces 😏"):
        llm = FakeLLM(
            structured_responses=[_saludo_comprehension(), _profile()],
            text_responses=[draft],
        )
        director, _, _ = make_director(
            llm,
            template_gate=_h6_template_gate(),
            pure_greeting_cut=_pure_greeting_cut_using_tc(),
            saludo_response_pool=list(pool),
            saludo_rng=random.Random(0),
        )
        decision = await director.handle_turn(_turn(text="Hola"))
        assert decision.reason == "saludo_generado"
        assert decision.draft_text == draft
        assert decision.draft_text not in pool


@pytest.mark.asyncio
async def test_h6_saludo_con_afecto_carinosa_still_generated_greeting() -> None:
    """A1: saludo_con_afecto (emotion=cariñosa) still counts as a short greeting."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(emotion="cariñosa"), _profile()],
        text_responses=["Holaa amor 😊"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        saludo_rng=random.Random(0),
    )
    turn = _turn(text="Hola amor")
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.reason == "saludo_generado"
    assert decision.draft_text == "Holaa amor 😊"
    assert trace.get(turn.turn_id, "plan") is not None


@pytest.mark.asyncio
async def test_h6_texto_muy_corto_fails_open_to_full_pipeline() -> None:
    """A1: texto_muy_corto (len ≤2) is not confident → full pipeline."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile(safety=0.5)],
        text_responses=["Short text draft"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
    )
    turn = _turn(text="hi")  # len 2 → TC conf ≤0.5
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == "Short text draft"
    assert trace.get(turn.turn_id, "plan") is not None
    assert any(name == "generate" for name, _ in llm.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("intent", "text"),
    [
        ("agradecer", "gracias"),
        ("despedirse", "adiós"),
    ],
)
async def test_h6_phatic_non_saludo_intents_skip_saludo_pool_cut(
    intent: str, text: str
) -> None:
    """DoD: TC fático includes thanks/goodbye; saludo pool cut is saludar-only.

    Without intent==saludar gate, real TurnClassifier returns confident fático
    for these intents and would wrongly hit plantilla_saludo.
    """
    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                intent=intent,
                emotion="neutral",
                urgency="baja",
                risk="bajo",
                topics=["cierre"],
            ),
            _profile(safety=0.5),
        ],
        text_responses=[f"Pipeline draft for {intent}"],
    )
    director, trace, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
    )
    turn = _turn(text=text)
    decision = await director.handle_turn(turn)

    assert decision.reason != "plantilla_saludo"
    assert decision.draft_text == f"Pipeline draft for {intent}"
    assert decision.draft_text not in SALUDO_POOL
    assert trace.get(turn.turn_id, "plan") is not None
    assert any(name == "generate" for name, _ in llm.calls)


@pytest.mark.asyncio
async def test_h6_ia_probe_template_exact_draft() -> None:
    """H6.6.3: IA probe → exact template draft + plantilla_deteccion_ia; 0 pipeline."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["should-not-run"],
    )
    director, trace, _ = make_director(llm, template_gate=_h6_template_gate())
    _wire_stage_spies(director)

    turn = _turn(text="eres una ia?")
    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert decision.reason == "plantilla_deteccion_ia"
    assert decision.draft_text == IA_TEMPLATE
    _assert_zero_evaluation(decision.evaluation)
    assert llm.calls == []
    assert trace.get(turn.turn_id, "decision") is not None
    assert trace.get(turn.turn_id, "generated_text") == IA_TEMPLATE
    assert trace.get(turn.turn_id, "comprehension") is None
    director._analyst.analyze.assert_not_called()  # type: ignore[attr-defined]
    director._planner.plan.assert_not_called()  # type: ignore[attr-defined]
    director._generator.generate.assert_not_called()  # type: ignore[attr-defined]
    director._evaluator.evaluate.assert_not_called()  # type: ignore[attr-defined]
    director._decider.decide.assert_not_called()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_h6_template_decision_never_send_or_escalate() -> None:
    """H6.6.4: phatic_auto_send off → greeting and IA templates stay approve only."""
    llm = FakeLLM(
        structured_responses=[_saludo_comprehension(), _profile()],
        text_responses=["Holaa amor 😊"],
    )
    director, _, _ = make_director(
        llm,
        template_gate=_h6_template_gate(),
        pure_greeting_cut=_pure_greeting_cut_using_tc(),
        saludo_response_pool=list(SALUDO_POOL),
        saludo_rng=random.Random(0),
    )

    hola = await director.handle_turn(_turn(text="Hola"))
    assert hola.action == "approve"
    assert hola.reason == "saludo_generado"
    assert hola.draft_text == "Holaa amor 😊"

    for text in ("eres una ia?", "hola eres una ia"):
        decision = await director.handle_turn(_turn(text=text))
        assert decision.action == "approve"
        assert decision.action not in ("send", "escalate")
        assert decision.draft_text
        assert decision.evaluation is not None
        _assert_zero_evaluation(decision.evaluation)
        assert decision.reason == "plantilla_deteccion_ia"


@pytest.mark.asyncio
async def test_h6_default_gate_none_does_not_false_fire_hola_diana() -> None:
    """Without cut injectables, fixture 'hola Diana' stays on full pipeline."""
    llm = FakeLLM(
        structured_responses=[_comprehension(risk="medio"), _profile(safety=0.5)],
        text_responses=["Fixture path draft"],
    )
    director, _, _ = make_director(llm)  # no template_gate / pure_greeting_cut
    decision = await director.handle_turn(_turn(text="hola Diana"))
    assert decision.draft_text == "Fixture path draft"
    assert decision.reason != "plantilla_saludo"
    assert any(name == "generate" for name, _ in llm.calls)




class _FakePersonaProvider:
    """Minimal PersonaCatalogProvider double with a mutable catalog."""

    def __init__(self, catalog) -> None:
        self.catalog = catalog
        self.requested_channels: list[str] = []

    async def get_catalog(self, channel_type: str = "vip"):
        self.requested_channels.append(channel_type)
        return self.catalog


async def test_persona_provider_overrides_persona_in_prompt() -> None:
    """Live catalog persona + style rules reach the generated prompt (hot-reload)."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider(
        {
            "voz_configurada": {
                "persona": "DB persona viva",
                "reglas_estilo": ["db rule uno", "db rule dos"],
            }
        }
    )
    director, trace, _ = make_director(
        llm, persona_catalog_provider=provider
    )
    turn = _turn()
    await director.handle_turn(turn)

    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "DB persona viva" in prompt
    assert "db rule uno" in prompt
    assert "db rule dos" in prompt
    assert "You are Diana." not in prompt


async def test_persona_provider_resolves_turn_channel() -> None:
    """Director propagates turn.channel_type to the provider (channel-scoped persona)."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider(
        {
            "voz_configurada": {
                "persona": "Persona atencion",
                "reglas_estilo": ["r atencion"],
            }
        }
    )
    director, trace, _ = make_director(
        llm, persona="Boot persona", persona_catalog_provider=provider
    )
    turn = _turn()
    turn.channel_type = "atencion"
    await director.handle_turn(turn)

    # Analyst catalog temas + persona resolve: every read scoped to the turn channel.
    assert provider.requested_channels and set(provider.requested_channels) == {"atencion"}
    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "Persona atencion" in prompt
    assert "r atencion" in prompt


async def test_persona_provider_none_falls_back_to_constructor() -> None:
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider(None)
    director, trace, _ = make_director(
        llm, persona="You are Diana.", style_rules=["static rule"],
        persona_catalog_provider=provider,
    )
    turn = _turn()
    await director.handle_turn(turn)

    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "You are Diana." in prompt
    assert "static rule" in prompt


async def test_persona_provider_hot_swap_between_turns() -> None:
    """The SAME director picks up a new persona on the next turn (hot-reload)."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile(), _comprehension(), _profile()],
        text_responses=["draft", "draft"],
    )
    provider = _FakePersonaProvider(
        {"voz_configurada": {"persona": "Persona turno 1", "reglas_estilo": ["r1"]}}
    )
    director, trace, _ = make_director(
        llm, persona="Static fallback", persona_catalog_provider=provider
    )

    first = _turn()
    await director.handle_turn(first)
    assert "Persona turno 1" in trace.get(first.turn_id, "prompt_text")

    provider.catalog = {
        "voz_configurada": {"persona": "Persona turno 2", "reglas_estilo": ["r2"]}
    }
    second = _turn()
    await director.handle_turn(second)
    prompt2 = trace.get(second.turn_id, "prompt_text")
    assert "Persona turno 2" in prompt2
    assert "Persona turno 1" not in prompt2
    assert "r2" in prompt2
    assert "r1" not in prompt2


async def test_persona_provider_empty_voz_falls_back() -> None:
    """Empty/absent voz_configurada keeps the boot-time persona + style rules."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider({"voz_configurada": {}})
    director, trace, _ = make_director(
        llm, persona="You are Diana.", style_rules=["static rule"],
        persona_catalog_provider=provider,
    )
    turn = _turn()
    await director.handle_turn(turn)
    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "You are Diana." in prompt
    assert "static rule" in prompt


async def test_persona_provider_non_list_rules_falls_back() -> None:
    """reglas_estilo that is not a list falls back to boot-time rules."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider(
        {"voz_configurada": {"persona": "Live persona", "reglas_estilo": "no-lista"}}
    )
    director, trace, _ = make_director(
        llm, persona="Boot persona", style_rules=["static rule"],
        persona_catalog_provider=provider,
    )
    turn = _turn()
    await director.handle_turn(turn)
    prompt = trace.get(turn.turn_id, "prompt_text")
    assert "Live persona" in prompt
    assert "static rule" in prompt


@pytest.mark.asyncio
async def test_atencion_fallback_never_resolves_vip_persona() -> None:
    """FIX-R2-7: with the catalog unavailable, an atencion turn resolves the
    neutral service persona — never the boot VIP voice — while a VIP turn keeps
    resolving the boot persona."""
    class _NoneProvider:
        async def get_catalog(self, channel_type: str = "vip") -> None:
            return None

    def _build() -> tuple[object, object]:
        llm = FakeLLM(
            structured_responses=[_comprehension(), _profile()],
            text_responses=["draft"],
        )
        director, trace, _ = make_director(
            llm,
            persona="PERSONA-MARKER-ABC",
            persona_catalog_provider=_NoneProvider(),
        )
        return director, trace

    director, trace = _build()
    atencion_turn = _turn(text="atencion-text-here")
    atencion_turn.channel_type = "atencion"
    await director.handle_turn(atencion_turn)
    prompt = trace.get(atencion_turn.turn_id, "prompt_text")
    assert "PERSONA-MARKER-ABC" not in prompt
    assert "atención al cliente" in prompt

    director, trace = _build()
    vip_turn = _turn(text="vip-text-here")
    await director.handle_turn(vip_turn)
    prompt = trace.get(vip_turn.turn_id, "prompt_text")
    assert "PERSONA-MARKER-ABC" in prompt


@pytest.mark.asyncio
async def test_director_collapses_owner_album_into_one_line() -> None:
    """A 6-photo album is 6 rows in the DB but ONE line for the Analyst.

    Rows stay one-per-member in storage (the raw timestamps matter elsewhere),
    but the model's short history window must not be flooded: without the
    collapse these 6 near-identical lines would crowd out the conversation.
    """
    album = [
        {
            "role": "owner",
            "text": "[imagen parte de álbum]",
            "timestamp": f"2026-01-01T09:0{i}:00Z",
        }
        for i in range(6)
    ]
    # Ends with the owner so the open VIP burst is empty (see the limit test).
    history = InMemoryMessageHistory({42: album})
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, history_port=history)
    await director.handle_turn(_turn(chat_id=42, text="current-msg"))

    flat = " ".join(
        m.get("content", "") for m in llm.calls[0][1]["messages"]
    )
    assert flat.count("parte de álbum") == 1, "the album must collapse to one line"
    assert "parte de álbum ×6" in flat


async def test_analyst_receives_active_catalog_temas_for_turn_channel() -> None:
    """fix/persona-facts-matching: owner-added temas reach the Analyst prompt."""
    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _FakePersonaProvider(
        {
            "persona_facts": [
                {"id": "gato", "tema": ["Mascota", "gatos"], "hecho": "Tengo un gato"},
            ],
            "voz_configurada": {"persona": "P", "reglas_estilo": ["r"]},
        }
    )
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=provider)
    turn = _turn()
    turn.channel_type = "atencion"
    await director.handle_turn(turn)

    analyst_call = next(c for c in llm.calls if c[0] == "generate_structured")
    system = analyst_call[1]["messages"][0]["content"]
    assert "CHANNEL: atencion" in system
    assert "Active catalog temas (channel atencion): mascota, gatos" in system
    assert set(provider.requested_channels) == {"atencion"}


async def test_analyst_catalog_temas_fail_soft_on_provider_error() -> None:
    class _Boom:
        def __init__(self) -> None:
            self.calls = 0

        async def get_catalog(self, channel_type: str = "vip"):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("db down")
            return None

    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=_Boom())
    await director.handle_turn(_turn())
    analyst_call = next(c for c in llm.calls if c[0] == "generate_structured")
    from diana.cognitive import analyst as analyst_mod

    assert analyst_call[1]["messages"][0]["content"] == analyst_mod._SYSTEM


class _ByChannelPersonaProvider:
    """PersonaCatalogProvider double: one catalog per channel, records reads."""

    def __init__(self, by_channel: dict) -> None:
        self.by_channel = by_channel
        self.requested_channels: list[str] = []

    async def get_catalog(self, channel_type: str = "vip"):
        self.requested_channels.append(channel_type)
        return self.by_channel.get(channel_type)


_VOCAB_VIP_CATALOG = {
    "persona_facts": [{"id": "gato", "tema": ["Mascota"], "hecho": "Tengo un gato"}],
    "policies": [{"id": "nv", "tema": ["Dinámica novia virtual"], "regla": "R"}],
    "voice_patterns": [{"id": "mb", "tags": ["Momento bonito"], "patron": "P", "uso": "U"}],
    "voz_configurada": {"persona": "P", "reglas_estilo": ["r"]},
}
_VOCAB_ATENCION_CATALOG = {
    "persona_facts": [{"id": "pago", "tema": ["Pago"], "hecho": "Por transferencia"}],
    "policies": [{"id": "pe", "tema": ["Precios especiales"], "regla": "R"}],
    "voice_patterns": [{"id": "dc", "tags": ["Despedida"], "patron": "P", "uso": "U"}],
    "voz_configurada": {"persona": "P", "reglas_estilo": ["r"]},
}


async def test_catalog_vocabulary_single_read_per_channel() -> None:
    """Ítem 1: los tres vocabularios salen de UNA llamada get_catalog(canal)."""
    provider = _ByChannelPersonaProvider(
        {"vip": _VOCAB_VIP_CATALOG, "atencion": _VOCAB_ATENCION_CATALOG}
    )
    llm = FakeLLM(structured_responses=[], text_responses=[])
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=provider)

    vocab = await director._catalog_vocabulary("atencion")
    assert vocab == (["pago"], ["precios_especiales"], ["despedida"])
    assert provider.requested_channels == ["atencion"]

    vocab = await director._catalog_vocabulary("vip")
    assert vocab == (["mascota"], ["dinamica_novia_virtual"], ["momento_bonito"])
    assert provider.requested_channels == ["atencion", "vip"]


async def test_catalog_vocabulary_fail_soft_and_no_provider() -> None:
    class _Boom:
        async def get_catalog(self, channel_type: str = "vip"):
            raise RuntimeError("db down")

    llm = FakeLLM(structured_responses=[], text_responses=[])
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=_Boom())
    assert await director._catalog_vocabulary("vip") == ([], [], [])
    director_np, _, _ = make_director(llm, persona="Boot")
    assert await director_np._catalog_vocabulary("atencion") == ([], [], [])


async def test_analyst_receives_policy_and_voice_vocabulary_of_turn_channel() -> None:
    """Aislamiento VIP/atención en el prompt real del Analyst (turno de atención)."""
    from diana.cognitive import analyst as analyst_mod

    llm = FakeLLM(
        structured_responses=[_comprehension(), _profile()],
        text_responses=["draft"],
    )
    provider = _ByChannelPersonaProvider(
        {"vip": _VOCAB_VIP_CATALOG, "atencion": _VOCAB_ATENCION_CATALOG}
    )
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=provider)
    turn = _turn()
    turn.channel_type = "atencion"
    await director.handle_turn(turn)

    analyst_call = next(c for c in llm.calls if c[0] == "generate_structured")
    system = analyst_call[1]["messages"][0]["content"]
    assert system.startswith(analyst_mod._SYSTEM)
    addendum = system[len(analyst_mod._SYSTEM):]
    assert "Active policy temas (channel atencion): precios_especiales." in addendum
    assert "Active voice pattern tags (channel atencion): despedida." in addendum
    assert "does not apply here" in addendum
    assert "dinamica_novia_virtual" not in addendum
    assert "momento_bonito" not in addendum
    assert set(provider.requested_channels) == {"atencion"}


async def test_catalog_vocabulary_is_uncapped_budget_lives_in_analyst() -> None:
    """El Director entrega tamaños reales; el reparto de 60 lo hace el Analyst."""
    big = {
        "persona_facts": [{"id": "x", "tema": [f"t{i}" for i in range(70)], "hecho": "h"}],
        "policies": [{"id": "p", "tema": [f"p{i}" for i in range(70)], "regla": "r"}],
        "voice_patterns": [{"id": "v", "tags": [f"v{i}" for i in range(70)], "patron": "P", "uso": "U"}],
    }
    provider = _ByChannelPersonaProvider({"vip": big})
    llm = FakeLLM(structured_responses=[], text_responses=[])
    director, _, _ = make_director(llm, persona="Boot", persona_catalog_provider=provider)
    facts, pols, voz = await director._catalog_vocabulary("vip")
    assert (len(facts), len(pols), len(voz)) == (70, 70, 70)



# ---------------------------------------------------------------------------
# E1 (hardener/persona-reglas ítem 3): semantic shadow hook
# ---------------------------------------------------------------------------


class _SpyShadow:
    def __init__(self, *, boom: bool = False) -> None:
        self.snapshots: list[Any] = []
        self._boom = boom

    def schedule(self, snapshot: Any) -> bool:
        if self._boom:
            raise RuntimeError("shadow exploded")
        self.snapshots.append(snapshot)
        return True


def _shadow_llm() -> FakeLLM:
    return FakeLLM(
        structured_responses=[
            _comprehension(risk="medio", needs_history=True),
            _profile(safety=0.5),
        ],
        text_responses=["Draft reply for VIP"],
    )


def _decision_dump(decision: Decision) -> dict:
    return decision.model_dump(mode="json")


async def _run_shadow_turn(shadow: Any | None, text: str = "hola Diana, ¿cómo va todo?"):
    llm = _shadow_llm()
    director, trace, _ = make_director(llm, persona_semantic_shadow=shadow)
    turn = IncomingTurn(
        turn_id=UUID("00000000-0000-0000-0000-000000000042"), chat_id=42, text=text
    )
    decision = await director.handle_turn(turn)
    return director, trace, turn, decision, llm


@pytest.mark.asyncio
async def test_shadow_off_by_default_no_schedule() -> None:
    director, *_ = make_director(_shadow_llm())
    assert director._persona_semantic_shadow is None  # noqa: SLF001
    _, trace, turn, decision, _ = await _run_shadow_turn(None)
    assert decision.action == "approve"


@pytest.mark.asyncio
async def test_prompt_and_decision_byte_identical_with_shadow_on() -> None:
    _, trace_off, turn_off, dec_off, llm_off = await _run_shadow_turn(None)
    spy = _SpyShadow()
    _, trace_on, turn_on, dec_on, llm_on = await _run_shadow_turn(spy)
    assert len(spy.snapshots) == 1  # the hook ran
    p_off = trace_off.get(turn_off.turn_id, "prompt_text").encode()
    p_on = trace_on.get(turn_on.turn_id, "prompt_text").encode()
    assert p_off == p_on
    assert _decision_dump(dec_off) == _decision_dump(dec_on)
    assert [c[1].get("messages") for c in llm_off.calls] == [
        c[1].get("messages") for c in llm_on.calls
    ]
    assert trace_off.get(turn_off.turn_id, "retrieved") == trace_on.get(turn_on.turn_id, "retrieved")


@pytest.mark.asyncio
async def test_shadow_schedule_exception_does_not_change_turn(caplog) -> None:
    _, _, _, dec_off, _ = await _run_shadow_turn(None)
    with caplog.at_level("WARNING", logger="diana.cognitive"):
        _, _, _, dec_on, _ = await _run_shadow_turn(_SpyShadow(boom=True))
    assert _decision_dump(dec_off) == _decision_dump(dec_on)
    assert any(r.getMessage() == "persona_semantic_shadow_schedule_failed" for r in caplog.records)


@pytest.mark.asyncio
async def test_shadow_not_scheduled_on_early_exits() -> None:
    # 2026-11-25: saludo / check-in are no longer early exits (they run the full
    # pipeline with a generated reply), so only H4 remains as an early exit here.
    spy = _SpyShadow()
    intents = InMemoryRecentIntents()
    intents.seed(42, ["precio", "precio"])
    llm = FakeLLM(structured_responses=[_comprehension(intent="precio")], text_responses=[])
    director, *_ = make_director(
        llm, recent_intents=intents, repetition_guard=RepetitionGuard(threshold=3),
        persona_semantic_shadow=spy,
    )
    decision = await director.handle_turn(_turn(text="otra vez el precio"))
    assert decision.reason == "pregunta_repetida"
    assert spy.snapshots == []


@pytest.mark.asyncio
async def test_shadow_hook_overhead_under_10ms(monkeypatch) -> None:
    import time as _time

    from diana.cognitive import director as director_mod
    from diana.cognitive.persona_semantic import PersonaSemanticShadow

    class _Emb:
        model_name = "fake-mini"
        is_loaded = True

        async def embed(self, text):
            return [1.0, 0.0, 0.0]

    class _Prov:
        async def get_catalog(self, channel):
            return None

    shadow = PersonaSemanticShadow(_Emb(), _Prov())
    elapsed: list[float] = []
    real_build = director_mod.build_shadow_snapshot
    real_schedule = shadow.schedule

    def timed_build(*args, **kwargs):
        timed_build.t0 = _time.perf_counter()
        return real_build(*args, **kwargs)

    def timed_schedule(snapshot):
        try:
            return real_schedule(snapshot)
        finally:
            elapsed.append((_time.perf_counter() - timed_build.t0) * 1000)

    monkeypatch.setattr(director_mod, "build_shadow_snapshot", timed_build)
    shadow.schedule = timed_schedule  # type: ignore[method-assign]
    await _run_shadow_turn(shadow)
    await asyncio.gather(*shadow._tasks.values())  # noqa: SLF001
    assert len(elapsed) == 1
    assert elapsed[0] < 10.0


# ---------------------------------------------------------------------------
# Review round 1 (R3-1, R3-2): real PersonaSemanticShadow + live catalog
# ---------------------------------------------------------------------------


class _HashEmbedder:
    """Loaded, deterministic 8-dim embedder (optionally gated on an Event)."""

    model_name = "fake-hash"
    is_loaded = True

    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.gate = gate
        self.calls = 0

    async def embed(self, text: str) -> list[float]:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        import hashlib

        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return [b / 255.0 for b in digest[:8]]


class _ChannelCatalogProvider:
    def __init__(self, catalogs: dict[str, dict]) -> None:
        self.catalogs = catalogs

    async def get_catalog(self, channel_type: str = "vip"):
        return self.catalogs.get(channel_type)


def _shadow_catalogs() -> dict[str, dict]:
    import copy

    from diana.cognitive.persona_catalog import get_persona_atencion_catalog, get_persona_catalog

    vip = copy.deepcopy(get_persona_catalog())
    vip["operacion"] = [{"id": "lucien", "alias": ["Lucien"],
                         "hecho": "Lucien es el bot administrador del canal VIP."}]
    atn = copy.deepcopy(get_persona_atencion_catalog())
    atn["operacion"] = [{"id": "pagos_bot", "alias": ["Pagobot"],
                         "hecho": "Pagobot confirma los pagos."}]
    return {"vip": vip, "atencion": atn}


_SHADOW_CASES = {
    "vip": (
        "¿Lucien sabe algo de tu familia y tus estudios de psicología?",
        ["familia", "estudios", "psicologia"],
    ),
    "atencion": ("¿Pagobot me dice los precios del contenido?", ["precios", "contenido"]),
}


def _catalog_director(llm: FakeLLM, provider: Any, shadow: Any | None):
    """Director whose persona_facts / policy / operacion retrievers read ``provider``.

    Review round 2 (R2-4): the catalog content must really reach the prompt so
    the byte-identity check can catch a shadow that alters what feeds it.
    """
    history = InMemoryMessageHistory()
    trace = InMemoryTraceStore()
    kwargs: dict = {}
    if shadow is not None:
        kwargs["persona_semantic_shadow"] = shadow
    director = CognitiveDirector(
        analyst=Analyst(llm),
        planner=Planner(),
        registry=build_default_registry(history, persona_catalog_provider=provider),
        context_builder=ContextBuilder(),
        generator=Generator(llm),
        evaluator=Evaluator(llm),
        decider=Decider(),
        trace=trace,
        persona="You are Diana.",
        history=history,
        persona_catalog_provider=provider,
        feature_persona_operacion_enabled=True,
        **kwargs,
    )
    return director, trace


async def _run_catalog_turn(channel: str, shadow: Any | None, provider: Any):
    text, topics = _SHADOW_CASES[channel]
    llm = FakeLLM(
        structured_responses=[
            _comprehension(topics=topics, needs_policy=True, needs_persona_facts=True,
                           risk="medio"),
            _profile(safety=0.5),
        ],
        text_responses=["Draft reply"],
    )
    director, trace = _catalog_director(llm, provider, shadow)
    turn = IncomingTurn(
        turn_id=UUID("00000000-0000-0000-0000-000000000077"),
        chat_id=42, text=text, channel_type=channel,
    )
    decision = await director.handle_turn(turn)
    return trace, turn, decision, llm


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["vip", "atencion"])
async def test_prompt_byte_identical_with_real_shadow_and_catalog(channel, caplog) -> None:
    from diana.cognitive.persona_semantic import PersonaSemanticShadow

    provider = _ChannelCatalogProvider(_shadow_catalogs())
    trace_off, turn_off, dec_off, llm_off = await _run_catalog_turn(channel, None, provider)
    embedder = _HashEmbedder()
    shadow = PersonaSemanticShadow(embedder, provider)
    with caplog.at_level("INFO"):
        trace_on, turn_on, dec_on, llm_on = await _run_catalog_turn(channel, shadow, provider)
        await asyncio.gather(*shadow._tasks.values())  # noqa: SLF001
    # the real shadow ran against this channel's catalog
    assert channel in shadow._tasks and embedder.calls > 1  # noqa: SLF001
    assert any(r.getMessage() == "persona_semantic_shadow" and r.channel_type == channel
               for r in caplog.records)
    retrieved_off = trace_off.get(turn_off.turn_id, "retrieved")
    # R2-4: real catalog content of THIS channel feeds the prompt
    catalogs = _shadow_catalogs()
    cat, other = catalogs[channel], catalogs["atencion" if channel == "vip" else "vip"]
    prompt_off = trace_off.get(turn_off.turn_id, "prompt_text")
    assert retrieved_off.get("knowledge.persona_facts")
    assert retrieved_off.get("knowledge.policy")
    assert retrieved_off.get("knowledge.operacion")
    assert any(f["hecho"] in prompt_off for f in cat["persona_facts"])
    assert any(p["regla"] in prompt_off for p in cat["policies"])
    assert cat["operacion"][0]["hecho"] in prompt_off
    assert other["operacion"][0]["hecho"] not in prompt_off
    p_off = prompt_off.encode()
    p_on = trace_on.get(turn_on.turn_id, "prompt_text").encode()
    assert p_off == p_on
    assert [c[1].get("messages") for c in llm_off.calls] == [
        c[1].get("messages") for c in llm_on.calls
    ]
    assert retrieved_off == trace_on.get(turn_on.turn_id, "retrieved")
    assert _decision_dump(dec_off) == _decision_dump(dec_on)


@pytest.mark.asyncio
async def test_turn_returns_before_shadow_task_finishes() -> None:
    from diana.cognitive.persona_semantic import PersonaSemanticShadow

    provider = _ChannelCatalogProvider(_shadow_catalogs())
    gate = asyncio.Event()
    shadow = PersonaSemanticShadow(_HashEmbedder(gate), provider)
    _, _, decision, _ = await asyncio.wait_for(
        _run_catalog_turn("vip", shadow, provider), timeout=1.0
    )
    assert decision.action == "approve"
    task = shadow._tasks["vip"]  # noqa: SLF001
    assert not task.done()  # the shadow is still waiting on the embedder
    gate.set()
    await asyncio.wait_for(task, 1.0)
    assert task.done() and task.exception() is None


# ---------------------------------------------------------------------------
# AGENTS §4.26 — closing gate (silent_close)
# ---------------------------------------------------------------------------

_FAREWELL = "bye"
_OWNER_FAREWELL = "Igualmente amor, descansa 😘"


def _closed_history(
    text: str = _OWNER_FAREWELL, *, hours_ago: float = 0.0
) -> InMemoryMessageHistory:
    """History whose last owner line is Diana's own farewell (2026-11-25 gate)."""
    from datetime import UTC, datetime, timedelta

    history = InMemoryMessageHistory()
    ts = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
    history.seed(42, [{"role": "owner", "text": text, "timestamp": ts}])
    return history


def test_decision_log_labels_cover_silent_close() -> None:
    """El log de decisión nunca imprime el token crudo (§4.26)."""
    from diana.cognitive.director import _DECISION_EMOJI, _DECISION_VERB

    assert _DECISION_EMOJI["silent_close"] == "🤐"
    assert _DECISION_VERB["silent_close"] == "cerró sin responder"


@pytest.mark.asyncio
async def test_closing_gate_emits_silent_close_for_farewell() -> None:
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, trace, _ = make_director(
        llm, history_port=_closed_history(), silent_close=True
    )
    turn = _turn(text=_FAREWELL)

    decision = await director.handle_turn(turn)

    assert decision.action == "silent_close"
    assert decision.reason == "cierre_sin_respuesta"
    # The draft still exists: the supervised path shows it next to the button.
    assert decision.draft_text == "Que descanses, amor"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is True
    assert trace.get(turn.turn_id, "closing_gate")["is_closing"] is True


@pytest.mark.asyncio
async def test_emoji_only_closes_even_with_an_open_conversation() -> None:
    """2026-12-05: solo emojis no se contesta con texto, sin esperar cierre."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Qué lindo, amor"],
    )
    director, trace, _ = make_director(
        llm,
        silent_close=True,
        emoji_only_silent_close=True,
        # Sin historial: Diana no se despidió antes. El emoji cierra igual.
    )
    turn = _turn(text="😍")

    decision = await director.handle_turn(turn)

    assert decision.action == "silent_close"
    assert decision.closing_kind == "emoji"
    comprehension = trace.get(turn.turn_id, "comprehension")
    assert comprehension["closing_without_reply"] is True
    assert comprehension["closing_kind"] == "emoji"
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "emoji_only"


@pytest.mark.asyncio
async def test_emoji_only_flag_off_keeps_the_normal_flow() -> None:
    """Kill-switch: con la bandera apagada el emoji vuelve al pipeline."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Qué lindo, amor"],
    )
    director, trace, _ = make_director(
        llm, silent_close=True, emoji_only_silent_close=False
    )
    turn = _turn(text="😍")

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert decision.closing_kind is None
    comprehension = trace.get(turn.turn_id, "comprehension")
    assert comprehension["closing_without_reply"] is False
    assert comprehension["closing_kind"] is None


@pytest.mark.asyncio
async def test_sticker_only_closes_even_with_an_open_conversation() -> None:
    """2026-12-09: solo stickers no se contesta — el modelo no ve el sticker."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Qué lindo, amor"],
    )
    director, trace, _ = make_director(
        llm,
        silent_close=True,
        sticker_only_silent_close=True,
    )
    # El handler marca la media como no vista; el cierre no escribe texto, así
    # que esa puerta no aplica.
    turn = _turn(text="[sticker]", media_unverified=True)

    decision = await director.handle_turn(turn)

    assert decision.action == "silent_close"
    assert decision.closing_kind == "sticker"
    comprehension = trace.get(turn.turn_id, "comprehension")
    assert comprehension["closing_without_reply"] is True
    assert comprehension["closing_kind"] == "sticker"
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "sticker_only"


@pytest.mark.asyncio
async def test_sticker_only_flag_off_keeps_the_normal_flow() -> None:
    """Kill-switch: con la bandera apagada el sticker vuelve al pipeline."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Qué lindo, amor"],
    )
    director, trace, _ = make_director(
        llm, silent_close=True, sticker_only_silent_close=False
    )
    turn = _turn(text="[sticker]", media_unverified=True)

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert decision.closing_kind is None
    comprehension = trace.get(turn.turn_id, "comprehension")
    assert comprehension["closing_without_reply"] is False


@pytest.mark.asyncio
async def test_first_farewell_without_owner_farewell_is_answered() -> None:
    """2026-11-25: the VIP's first farewell gets a farewell back (no silence)."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, trace, _ = make_director(llm, silent_close=True)
    turn = _turn(text=_FAREWELL)

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert decision.draft_text == "Que descanses, amor"
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "conversation_open"


@pytest.mark.asyncio
async def test_owner_farewell_older_than_window_is_not_silent() -> None:
    """Diana's farewell >6h ago no longer closes the chat: reply normally."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, trace, _ = make_director(
        llm, history_port=_closed_history(hours_ago=7), silent_close=True
    )
    turn = _turn(text=_FAREWELL)

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "conversation_open"


@pytest.mark.asyncio
async def test_closing_gate_flag_off_keeps_supervised_approve() -> None:
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, trace, _ = make_director(llm, silent_close=False)
    turn = _turn(text=_FAREWELL)

    decision = await director.handle_turn(turn)

    assert decision.action == "approve"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is False


@pytest.mark.asyncio
async def test_closing_gate_never_beats_safety_or_risk() -> None:
    """Un cierre con riesgo alto escala: la seguridad manda sobre el silencio."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", risk="alto"),
            _profile(safety=0.9),
        ],
        text_responses=["Mejor hablamos mañana"],
    )
    director, trace, _ = make_director(llm, silent_close=True)
    turn = _turn(text=_FAREWELL)

    decision = await director.handle_turn(turn)

    assert decision.action == "escalate"
    assert decision.reason == "risk_high"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is False


@pytest.mark.asyncio
async def test_analyst_no_reply_signal_closes_a_phrase_no_list_reaches() -> None:
    """Camino 2 (2026-11-10): la lectura del Analyst cierra lo que la lista no ve.

    "No te preocupes" no está en ninguna lista y el bot lo contestaba; el
    Analista ya leyó el turno, así que su señal basta — con las puertas del
    candado intactas.
    """
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", suggested_no_reply=True),
            _profile(safety=0.9),
        ],
        text_responses=["Ay, gracias amor"],
    )
    director, trace, _ = make_director(
        llm, history_port=_closed_history(), silent_close=True
    )
    turn = _turn(text="No te preocupes")

    decision = await director.handle_turn(turn)

    assert decision.action == "silent_close"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is True
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "model"


@pytest.mark.asyncio
async def test_analyst_no_reply_signal_never_beats_an_explicit_request() -> None:
    """La señal del Analista no puede saltarse el intent que pide algo."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="solicitar_contenido", suggested_no_reply=True),
            _profile(safety=0.9),
        ],
        text_responses=["Ya te mando algo, amor"],
    )
    director, trace, _ = make_director(llm, silent_close=True)
    turn = _turn(text="No te preocupes")

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is False


@pytest.mark.asyncio
async def test_analyst_no_reply_signal_never_closes_money() -> None:
    """Dinero siempre merece respuesta, aunque el Analista diga que no."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro", suggested_no_reply=True),
            _profile(safety=0.9),
        ],
        text_responses=["Gracias amor"],
    )
    director, trace, _ = make_director(llm, silent_close=True)
    turn = _turn(text="No te preocupes por la transferencia")

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is False


@pytest.mark.asyncio
async def test_ack_answering_an_open_question_keeps_the_normal_flow() -> None:
    history = InMemoryMessageHistory()
    history.seed(
        42,
        [
            {
                "role": "owner",
                "text": "¿Te mando el video o lo dejas para mañana?",
                "timestamp": "2026-10-30T10:00:00+00:00",
            }
        ],
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="otro"),
            _profile(safety=0.9),
        ],
        text_responses=["Va, te lo mando"],
    )
    director, trace, _ = make_director(llm, history_port=history, silent_close=True)
    turn = _turn(text="ok")

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    # An outbound that ends asking never closed the conversation (2026-11-25).
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "conversation_open"


@pytest.mark.asyncio
async def test_ack_without_open_question_closes() -> None:
    history = InMemoryMessageHistory()
    history.seed(
        42,
        [
            {
                "role": "owner",
                "text": _OWNER_FAREWELL,
                "timestamp": __import__("datetime").datetime.now(
                    __import__("datetime").UTC
                ).isoformat(),
            }
        ],
    )
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="agradecer", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Igualmente, amor"],
    )
    director, _, _ = make_director(llm, history_port=history, silent_close=True)

    decision = await director.handle_turn(_turn(text="gracias"))

    assert decision.action == "silent_close"


@pytest.mark.asyncio
async def test_ack_with_substance_keeps_the_normal_flow() -> None:
    """"gracias, y otra cosa…" no coincide exacto: flujo normal."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="agradecer"),
            _profile(safety=0.9),
        ],
        text_responses=["Cuéntame, ¿qué pasó?"],
    )
    director, _, _ = make_director(llm, silent_close=True)

    decision = await director.handle_turn(
        _turn(text="gracias, y otra cosa, ¿me ayudas con el pago?")
    )

    assert decision.action == "approve"


@pytest.mark.asyncio
async def test_unreviewed_media_never_closes() -> None:
    """Una foto que nadie vio cae a la cola: el modelo respondería a ciegas."""
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, trace, _ = make_director(llm, silent_close=True)
    turn = _turn(text="bye", media_unverified=True)

    decision = await director.handle_turn(turn)

    assert decision.action != "silent_close"
    assert trace.get(turn.turn_id, "comprehension")["closing_without_reply"] is False
    assert trace.get(turn.turn_id, "closing_gate")["reason"] == "media_unverified"


@pytest.mark.asyncio
async def test_repeated_farewells_are_not_reported_as_repetition() -> None:
    """Tres despedidas seguidas no son una pregunta repetida (H4)."""
    intents = InMemoryRecentIntents()
    intents.seed(42, ["despedirse", "despedirse"])  # la actual hace racha 3
    llm = FakeLLM(
        structured_responses=[
            _comprehension(intent="despedirse", emotion="positiva"),
            _profile(safety=0.9),
        ],
        text_responses=["Que descanses, amor"],
    )
    director, _, _ = make_director(
        llm,
        recent_intents=intents,
        repetition_guard=RepetitionGuard(threshold=3),
        silent_close=True,
        history_port=_closed_history(),
    )

    decision = await director.handle_turn(_turn(text="bye"))

    assert decision.action == "silent_close"
    assert decision.reason != "pregunta_repetida"


@pytest.mark.asyncio
async def test_always_include_schedule_context_forces_both_when_analyst_false() -> None:
    """When enabled, day/time and Diana's current activity always reach the prompt."""
    from datetime import datetime, timezone
    from diana.cognitive.context_builder import EVALUATOR_KNOWLEDGE_BLOCKS
    from diana.cognitive.retrievers.schedule import ScheduleRetriever

    class _FixedClock:
        def now(self) -> datetime:
            # Tuesday 17:30 CDMX = 23:30 UTC
            return datetime(2026, 12, 15, 23, 30, tzinfo=timezone.utc)

    history = InMemoryMessageHistory()
    registry = build_default_registry(history, clock=_FixedClock())
    registry.register(
        "knowledge.schedule",
        ScheduleRetriever(
            bloques=[
                {
                    "dias": ["martes"],
                    "inicio": "16:00",
                    "fin": "21:00",
                    "actividad": "en las prácticas profesionales, en una casa hogar",
                }
            ],
            default_responses=["Aquí ando."],
            tz="America/Mexico_City",
            clock=_FixedClock(),
        ),
    )

    llm = FakeLLM(
        structured_responses=[
            _comprehension(
                intent="saludar",
                needs_history=False,
                needs_context=False,
                needs_memory=False,
                needs_policy=False,
                needs_examples=False,
                needs_schedule=False,
            ),
            _profile(safety=0.9),
        ],
        text_responses=["Hola amor, ahorita saliendo de prácticas"],
    )
    trace = InMemoryTraceStore()
    director = CognitiveDirector(
        analyst=Analyst(llm),
        planner=Planner(),
        registry=registry,
        context_builder=ContextBuilder(),
        generator=Generator(llm),
        evaluator=Evaluator(llm),
        decider=Decider(),
        trace=trace,
        persona="You are Diana.",
        history=history,
        always_include_schedule_context=True,
    )
    turn = _turn(text="hola hermosa, ¿cómo va tu tarde?")
    await director.handle_turn(turn)

    plan = trace.get(turn.turn_id, "plan")
    assert "knowledge.context" in plan["capabilities"]
    assert "knowledge.schedule" in plan["capabilities"]

    retrieved = trace.get(turn.turn_id, "retrieved")
    assert retrieved["knowledge.context"]["dia_semana"] == "martes"
    assert retrieved["knowledge.context"]["hora_actual"] == "17:30"
    assert retrieved["knowledge.schedule"]["tipo"] == "actividad"
    assert "prácticas profesionales" in retrieved["knowledge.schedule"]["actividad"]

    prompt_text = trace.get(turn.turn_id, "prompt_text")
    assert "## Knowledge: knowledge.context" in prompt_text
    assert "## Knowledge: knowledge.schedule" in prompt_text
    assert "en las prácticas profesionales, en una casa hogar" in prompt_text
    assert "knowledge.schedule" in EVALUATOR_KNOWLEDGE_BLOCKS


@pytest.mark.asyncio
async def test_build_analyst_input_keeps_closed_no_reply_row_with_marker() -> None:
    """Closed VIP rows stay in historial_reciente with marker; closing_gate ignores marker."""
    from diana.cognitive.history_watermark import CLOSED_REACTION_MARKER

    owner_ts = "2026-12-20T10:00:00+00:00"
    closed_ts = "2026-12-20T10:05:00+00:00"
    history = InMemoryMessageHistory(
        {
            42: [
                {"role": "owner", "text": "descansa amor", "timestamp": owner_ts},
                {
                    "role": "vip",
                    "text": "gracias linda",
                    "telegram_message_id": 101,
                    "timestamp": closed_ts,
                },
                {
                    "role": "vip",
                    "text": "oye te pregunto algo",
                    "telegram_message_id": 102,
                    "timestamp": "2026-12-20T10:30:00+00:00",
                },
            ]
        }
    )
    llm = FakeLLM(structured_responses=[], text_responses=[])
    director = CognitiveDirector(
        analyst=Analyst(llm),
        planner=Planner(),
        registry=build_default_registry(history),
        context_builder=ContextBuilder(),
        generator=Generator(llm),
        evaluator=Evaluator(llm),
        decider=Decider(),
        trace=InMemoryTraceStore(),
        persona="You are Diana.",
        history=history,
    )
    turn = IncomingTurn(
        turn_id=uuid4(),
        chat_id=42,
        text="oye te pregunto algo",
        telegram_message_id=102,
        closed_no_reply_message_id=101,
    )

    analyst_input, last_out_text, last_out_ts = await director._build_analyst_input(  # noqa: SLF001
        turn
    )

    assert [(m.autor, m.texto) for m in analyst_input.historial_reciente] == [
        ("dueña", "descansa amor"),
        ("vip", "gracias linda"),
        ("dueña", CLOSED_REACTION_MARKER),
    ]
    assert analyst_input.turno_actual == "oye te pregunto algo"
    assert last_out_text == "descansa amor"
    assert last_out_ts == owner_ts
