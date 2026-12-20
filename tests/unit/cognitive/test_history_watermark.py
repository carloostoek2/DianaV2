"""Unit tests for read-only closed_no_reply history watermark helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from diana.cognitive.history_watermark import (
    CLOSED_REACTION_MARKER,
    annotate_closed_no_reply_rows,
    is_at_or_before_watermark,
)


def test_is_at_or_before_watermark_compares_message_ids() -> None:
    assert is_at_or_before_watermark(
        {"telegram_message_id": 100},
        max_message_id=101,
        max_created_at=None,
    )
    assert is_at_or_before_watermark(
        {"telegram_message_id": 101},
        max_message_id=101,
        max_created_at=None,
    )
    assert not is_at_or_before_watermark(
        {"telegram_message_id": 102},
        max_message_id=101,
        max_created_at=None,
    )


def test_is_at_or_before_watermark_ignores_booleans_and_falls_back_to_timestamp() -> None:
    cutoff = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    assert not is_at_or_before_watermark(
        {"telegram_message_id": True},
        max_message_id=10,
        max_created_at=None,
    )
    assert not is_at_or_before_watermark(
        {"telegram_message_id": 1},
        max_message_id=True,
        max_created_at=None,
    )
    # Bool mid falls back to UTC timestamp comparison when max_created_at is set.
    assert is_at_or_before_watermark(
        {"telegram_message_id": True, "timestamp": "2026-12-20T12:00:00Z"},
        max_message_id=10,
        max_created_at=cutoff,
    )
    assert is_at_or_before_watermark(
        {"timestamp": datetime(2026, 12, 20, 11, 59)},  # naive -> UTC
        max_message_id=None,
        max_created_at=cutoff,
    )
    tz_minus_6 = timezone(timedelta(hours=-6))
    # 06:00 -06:00 == 12:00 UTC -> at watermark.
    assert is_at_or_before_watermark(
        {"timestamp": datetime(2026, 12, 20, 6, 0, tzinfo=tz_minus_6)},
        max_message_id=None,
        max_created_at=cutoff,
    )
    assert not is_at_or_before_watermark(
        {"timestamp": "2026-12-20T12:00:01Z"},
        max_message_id=None,
        max_created_at=cutoff,
    )
    assert not is_at_or_before_watermark(
        {"timestamp": "not-a-timestamp"},
        max_message_id=None,
        max_created_at=cutoff,
    )
    assert not is_at_or_before_watermark(
        {"text": "no id no ts"},
        max_message_id=None,
        max_created_at=cutoff,
    )


def test_annotate_single_closed_msg_followed_by_new_msg() -> None:
    rows = [
        {"role": "owner", "text": "descansa", "timestamp": "2026-12-20T10:00:00+00:00"},
        {"role": "vip", "text": "gracias!", "telegram_message_id": 101, "timestamp": "2026-12-20T10:01:00+00:00"},
        {"role": "vip", "text": "oye pregunta", "telegram_message_id": 102, "timestamp": "2026-12-20T10:05:00+00:00"},
    ]
    out = annotate_closed_no_reply_rows(rows, max_message_id=101, max_created_at=None)
    assert len(rows) == 3  # input list untouched
    assert out == [
        rows[0],
        rows[1],
        {
            "role": "owner",
            "text": CLOSED_REACTION_MARKER,
            "timestamp": "2026-12-20T10:01:00+00:00",
        },
        rows[2],
    ]


def test_annotate_two_msg_closed_burst_inserts_single_marker() -> None:
    rows = [
        {"role": "vip", "text": "grax", "telegram_message_id": 101, "timestamp": "t1"},
        {"role": "vip", "text": "❤", "telegram_message_id": 102, "timestamp": "t2"},
        {"role": "vip", "text": "nuevo tema", "telegram_message_id": 103, "timestamp": "t3"},
    ]
    out = annotate_closed_no_reply_rows(rows, max_message_id=102, max_created_at=None)
    assert len(out) == 4
    assert out[2] == {
        "role": "owner",
        "text": CLOSED_REACTION_MARKER,
        "timestamp": "t2",
    }
    assert out[3] == rows[2]


def test_annotate_closed_followed_by_real_owner_inserts_no_marker() -> None:
    rows = [
        {"role": "vip", "text": "grax", "telegram_message_id": 101, "timestamp": "t1"},
        {"role": "owner", "text": "de nada", "timestamp": "t2"},
        {"role": "vip", "text": "nuevo", "telegram_message_id": 102, "timestamp": "t3"},
    ]
    out = annotate_closed_no_reply_rows(rows, max_message_id=101, max_created_at=None)
    assert out == rows


def test_annotate_skips_linked_account_rows() -> None:
    rows = [
        {"role": "vip", "text": "grax", "telegram_message_id": 101, "timestamp": "t1"},
        {
            "role": "owner",
            "text": "from alt",
            "linked_account": True,
            "timestamp": "t1b",
        },
        {
            "role": "vip",
            "text": "open on alt",
            "telegram_message_id": 999,
            "linked_account": True,
            "timestamp": "t1c",
        },
        {"role": "vip", "text": "nuevo", "telegram_message_id": 102, "timestamp": "t2"},
    ]
    out = annotate_closed_no_reply_rows(rows, max_message_id=101, max_created_at=None)
    assert len(out) == 5
    assert out[3] == {
        "role": "owner",
        "text": CLOSED_REACTION_MARKER,
        "timestamp": "t1",
    }
    assert out[4] == rows[3]


def test_annotate_without_watermark_returns_unchanged_copy() -> None:
    rows = [
        {"role": "vip", "text": "hola", "telegram_message_id": 101, "timestamp": "t1"},
        {"role": "vip", "text": "todo bien", "telegram_message_id": 102, "timestamp": "t2"},
    ]
    out = annotate_closed_no_reply_rows(rows, max_message_id=None, max_created_at=None)
    assert out == rows
    assert out is not rows
