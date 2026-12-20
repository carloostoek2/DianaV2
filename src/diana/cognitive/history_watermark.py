"""Read-only watermark helpers for ``closed_no_reply`` turns (AGENTS §4.26).

A turn closed with only a reaction never writes a synthetic ``owner`` row to
``message_history``. When the next VIP message arrives, the cognitive layer
uses the chat's ``closed_no_reply`` watermark to:

- keep those closed VIP rows inside resolved history instead of coalescing them
  into the new open message block (``turno_actual`` / ``## Current VIP message``);
- insert a single read-only ``[cerrado con reacción]`` marker between the
  closed VIP run and the new open VIP row inside prompt history.

Pure module — never imports ``telegram/``, ``behavior/``, or ``application/``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

CLOSED_REACTION_MARKER = "[cerrado con reacción]"


def _parse_utc(value: Any) -> datetime | None:
    """Parse a datetime or ISO-8601 string into a UTC-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=UTC)
            if value.tzinfo is None
            else value.astimezone(UTC)
        )
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return (
            parsed.replace(tzinfo=UTC)
            if parsed.tzinfo is None
            else parsed.astimezone(UTC)
        )
    return None


def _is_real_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_at_or_before_watermark(
    row: dict,
    *,
    max_message_id: int | None,
    max_created_at: datetime | None,
) -> bool:
    """True when ``row`` is at or before the closed-turn watermark.

    Compares ``telegram_message_id <= max_message_id`` when both are non-bool
    ints; otherwise falls back to UTC-normalized ``timestamp <= max_created_at``.
    Returns ``False`` when neither comparison is possible.
    """
    if not isinstance(row, dict):
        return False
    mid = row.get("telegram_message_id")
    if _is_real_int(mid) and _is_real_int(max_message_id):
        return mid <= max_message_id  # type: ignore[operator]
    if max_created_at is not None:
        cutoff = _parse_utc(max_created_at)
        ts = _parse_utc(row.get("timestamp"))
        if cutoff is not None and ts is not None:
            return ts <= cutoff
    return False


def annotate_closed_no_reply_rows(
    rows: list[dict],
    *,
    max_message_id: int | None,
    max_created_at: datetime | None,
) -> list[dict]:
    """Insert a read-only reaction marker between closed and open VIP rows.

    Copies into a new list and never mutates input dicts. Rows flagged
    ``linked_account`` are passed through without resetting or triggering the
    local closed-VIP run tracker.
    """
    if (max_message_id is None and max_created_at is None) or not rows:
        return list(rows)

    out: list[dict] = []
    saw_closed_vip = False
    last_closed_ts: Any = ""

    for row in rows:
        if not isinstance(row, dict) or row.get("linked_account"):
            out.append(row)
            continue
        role = row.get("role")
        if role == "owner":
            saw_closed_vip = False
            last_closed_ts = ""
            out.append(row)
            continue
        if role == "vip":
            if is_at_or_before_watermark(
                row,
                max_message_id=max_message_id,
                max_created_at=max_created_at,
            ):
                saw_closed_vip = True
                last_closed_ts = row.get("timestamp") or ""
                out.append(row)
                continue
            if saw_closed_vip:
                out.append(
                    {
                        "role": "owner",
                        "text": CLOSED_REACTION_MARKER,
                        "timestamp": last_closed_ts,
                    }
                )
                saw_closed_vip = False
                last_closed_ts = ""
            out.append(row)
            continue
        out.append(row)

    return out


__all__ = [
    "CLOSED_REACTION_MARKER",
    "annotate_closed_no_reply_rows",
    "is_at_or_before_watermark",
]
