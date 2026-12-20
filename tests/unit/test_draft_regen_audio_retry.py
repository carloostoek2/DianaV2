"""Unit tests for retrying audio transcription on draft regeneration."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from diana.application.audio_transcription_service import AudioTranscriptionResult
from diana.application.draft_variants import DraftVariantService, _merge_retried_transcript
from diana.application.ports import ApprovalRecord
from diana.application.media_text import compose_audio_text


def test_merge_retried_transcript_preserves_captions_and_video_desc() -> None:
    res = AudioTranscriptionResult(enabled=True, transcript="hola mundo", backend="colab")
    assert _merge_retried_transcript("[voz]", "voice", res, compose_audio_text) == '[voz: "hola mundo"]'
    assert (
        _merge_retried_transcript("[voz] escucha", "voice", res, compose_audio_text)
        == '[voz: "hola mundo"] escucha'
    )
    assert (
        _merge_retried_transcript("[audio] nota", "audio", res, compose_audio_text)
        == '[audio: "hola mundo"] nota'
    )
    assert (
        _merge_retried_transcript("[video: persona saludando]", "video_note", res, compose_audio_text)
        == '[video: persona saludando | audio: "hola mundo"]'
    )
    assert (
        _merge_retried_transcript("[video]", "video_note", res, compose_audio_text)
        == '[video: audio: "hola mundo"]'
    )


def _make_service(
    *,
    approval: ApprovalRecord,
    audio_svc: AsyncMock | None,
    downloader: AsyncMock | None,
):
    turn_id = approval.turn_id
    turn = SimpleNamespace(
        id=turn_id,
        status="pending_approval",
        channel_type="vip",
        chat_id=approval.chat_id,
        vip_id=approval.vip_id,
        trigger_message_id=approval.trigger_message_id,
    )
    approvals = AsyncMock()
    approvals.get_by_turn = AsyncMock(return_value=approval)
    approvals.update_evaluation = AsyncMock(return_value=approval)
    approvals.update_draft = AsyncMock(side_effect=lambda *a, **kw: approval.model_copy(
        update={"draft_text": kw["draft_text"], "evaluation": kw["evaluation"]}
    ))
    turns = AsyncMock()
    turns.get = AsyncMock(return_value=turn)
    turns.transition = AsyncMock(return_value=turn)
    director = AsyncMock()
    director.handle_turn = AsyncMock(
        return_value=SimpleNamespace(
            draft_text="ya te escuché!",
            reason="ok",
            evaluation=None,
        )
    )
    notifier = AsyncMock()
    notifier.edit_draft = AsyncMock()
    history = AsyncMock()
    history.upsert_vip_message = AsyncMock(return_value="updated")

    svc = DraftVariantService(
        approvals=approvals,
        turns=turns,
        director=director,
        notifier=notifier,
        owner_telegram_id=999,
        history=history,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    return svc, director, approvals, history


@pytest.mark.asyncio
async def test_regenerate_retries_missing_voice_transcription_and_updates_history() -> None:
    turn_id = uuid4()
    approval = ApprovalRecord(
        id=uuid4(),
        turn_id=turn_id,
        chat_id=42,
        business_connection_id="bc-1",
        draft_text="borrador viejo",
        status="waiting",
        owner_message_id=50,
        trigger_message_id=101,
        audio_file_id="voice-101",
        audio_kind="voice",
        evaluation={"_draft_versions": {"items": [{"text": "borrador viejo", "reason": "media"}], "selected": 0, "regenerating": False, "vip_text": "[voz]"}},
    )
    audio_svc = AsyncMock()
    audio_svc.enabled = True
    audio_svc.transcribe = AsyncMock(
        return_value=AudioTranscriptionResult(enabled=True, transcript="hola ya pagué", backend="colab")
    )
    downloader = AsyncMock(return_value=b"ogg-bytes")
    svc, director, approvals, history = _make_service(
        approval=approval, audio_svc=audio_svc, downloader=downloader
    )
    res = await svc.regenerate(turn_id, actor_id=999)
    assert res.ok is True
    downloader.assert_awaited_once_with("voice-101")
    audio_svc.transcribe.assert_awaited_once()
    ctx = director.handle_turn.call_args.args[0]
    assert ctx.text == '[voz: "hola ya pagué"]'
    history.upsert_vip_message.assert_awaited_once_with(
        42, text='[voz: "hola ya pagué"]', telegram_message_id=101
    )
    saved_eval = approvals.update_draft.call_args.kwargs["evaluation"]
    assert saved_eval["_draft_versions"]["vip_text"] == '[voz: "hola ya pagué"]'


@pytest.mark.asyncio
async def test_regenerate_skips_redownload_when_already_transcribed() -> None:
    turn_id = uuid4()
    approval = ApprovalRecord(
        id=uuid4(),
        turn_id=turn_id,
        chat_id=42,
        business_connection_id="bc-1",
        draft_text="borrador",
        status="waiting",
        owner_message_id=50,
        trigger_message_id=102,
        audio_file_id="voice-102",
        audio_kind="voice",
        evaluation={"_draft_versions": {"items": [{"text": "borrador", "reason": "ok"}], "selected": 0, "regenerating": False, "vip_text": '[voz: "ya transcrito"]'}},
    )
    audio_svc = AsyncMock()
    audio_svc.enabled = True
    downloader = AsyncMock()
    svc, _, _, history = _make_service(
        approval=approval, audio_svc=audio_svc, downloader=downloader
    )
    res = await svc.regenerate(turn_id, actor_id=999)
    assert res.ok is True
    downloader.assert_not_awaited()
    history.upsert_vip_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_regenerate_audio_retry_failure_keeps_original_text() -> None:
    turn_id = uuid4()
    approval = ApprovalRecord(
        id=uuid4(),
        turn_id=turn_id,
        chat_id=42,
        business_connection_id="bc-1",
        draft_text="borrador",
        status="waiting",
        owner_message_id=50,
        trigger_message_id=103,
        audio_file_id="voice-103",
        audio_kind="voice",
        evaluation={"_draft_versions": {"items": [{"text": "borrador", "reason": "media"}], "selected": 0, "regenerating": False, "vip_text": "[voz]"}},
    )
    audio_svc = AsyncMock()
    audio_svc.enabled = True
    audio_svc.transcribe = AsyncMock(side_effect=RuntimeError("colab down"))
    downloader = AsyncMock(return_value=b"ogg-bytes")
    svc, director, _, history = _make_service(
        approval=approval, audio_svc=audio_svc, downloader=downloader
    )
    res = await svc.regenerate(turn_id, actor_id=999)
    assert res.ok is True
    ctx = director.handle_turn.call_args.args[0]
    assert ctx.text == "[voz]"
    history.upsert_vip_message.assert_not_awaited()
