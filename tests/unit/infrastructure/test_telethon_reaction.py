"""TelethonReactionSender: builds the reaction request and always disconnects."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from diana.infrastructure.telethon.entities import resolve_entity
from diana.infrastructure.telethon.reaction_sender import TelethonReactionSender


class _FakeClient:
    def __init__(self, *, authorized: bool = True) -> None:
        self.requests: list[object] = []
        self.connected = False
        self.disconnected = False
        self._authorized = authorized

    async def connect(self) -> None:
        self.connected = True

    async def is_user_authorized(self) -> bool:
        return self._authorized

    async def get_entity(self, spec: object) -> tuple[str, object]:
        return ("peer", spec)

    async def get_input_entity(self, chat_id: int) -> tuple[str, int]:
        return ("peer", chat_id)

    async def __call__(self, request: object) -> None:
        self.requests.append(request)

    async def disconnect(self) -> None:
        self.disconnected = True


def _sender(client: _FakeClient, *, emoji: str = "❤") -> TelethonReactionSender:
    return TelethonReactionSender(
        api_id=1,
        api_hash="hash",
        session_path="/tmp/diana_test_session.session",
        emoji=emoji,
        client_factory=lambda *_args: client,
    )


@pytest.mark.asyncio
async def test_reaction_sender_builds_the_reaction_and_disconnects() -> None:
    client = _FakeClient()
    sender = _sender(client, emoji="❤")

    await sender.react(12345, 678)

    assert client.connected is True
    assert client.disconnected is True
    assert len(client.requests) == 1
    request = client.requests[0]
    assert request.msg_id == 678  # type: ignore[attr-defined]
    assert request.peer == ("peer", 12345)  # type: ignore[attr-defined]
    assert request.reaction[0].emoticon == "❤"  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_reaction_sender_refuses_an_unauthorized_session() -> None:
    client = _FakeClient(authorized=False)
    sender = _sender(client)

    with pytest.raises(RuntimeError, match="not authorized"):
        await sender.react(12345, 678)

    assert client.requests == []
    assert client.disconnected is True


@pytest.mark.asyncio
async def test_resolve_entity_falls_back_to_the_dialog_list() -> None:
    """Un id sin access hash en caché se resuelve recorriendo los diálogos."""
    entity = SimpleNamespace(id=12345)

    class _Client:
        async def get_entity(self, spec: object) -> object:
            raise ValueError("not cached")

        async def iter_dialogs(self):
            yield SimpleNamespace(entity=entity)

    assert await resolve_entity(_Client(), 12345) is entity
