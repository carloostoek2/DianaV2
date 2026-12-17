"""Barrido de apertura del horario de atencion (AGENTS §4.27).

Al abrir la ventana se retoma lo que quedo pendiente: un turno normal con la
rafaga del VIP. Nunca se cuela un chat congelado, pausado, ocupado o una rafaga
con palabra prohibida.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from diana.application.admin_service import AdminService
from diana.application.horario_apertura_service import (
    HorarioAperturaService,
    filtrar_ya_atendidos,
    rafaga_pendiente,
    trae_media_sin_ver,
)
from diana.application.memory import (
    FakeOwnerNotifier,
    InMemoryEscalationStore,
    InMemoryPendingApprovalStore,
    InMemoryPendingDeliveryStore,
    InMemoryTraceReaderWriter,
    InMemoryTurnStore,
)
from diana.application.ports import (
    ApprovalRecord,
    BusinessConnectionRecord,
    TurnRecord,
    VipRecord,
)
from diana.application.recovery_startup import run_startup_recovery
from diana.application.turn_coordinator import TurnCoordinator
from diana.cognitive.models import TurnStatus

AHORA = datetime(2026, 11, 7, 15, 0, tzinfo=UTC)  # 09:00 en CDMX
CHAT = 8617981684


def _vip(**extra) -> VipRecord:
    base = {
        "id": uuid4(),
        "telegram_user_id": CHAT,
        "display_name": "Adan Olmos",
    }
    base.update(extra)
    return VipRecord(**base)


def _fila(rol: str, texto: str, *, minutos: int = 0, mid: int = 1) -> dict:
    return {
        "role": rol,
        "text": texto,
        "telegram_message_id": mid,
        "timestamp": (AHORA - timedelta(minutes=minutos)).isoformat(),
    }


class _Horario:
    def __init__(self, abierto: bool) -> None:
        self.abierto = abierto

    async def esta_abierto(self, ahora):
        return self.abierto


class _Runner:
    def __init__(self) -> None:
        self.llamadas = []

    async def handle_vip_message(self, incoming):
        self.llamadas.append(incoming)
        return uuid4()


class _History:
    def __init__(self, filas) -> None:
        self.filas = filas

    async def get_recent(self, chat_id, *, limit=20):
        return list(self.filas)


class _Vips:
    def __init__(self, vips) -> None:
        self.vips = vips

    async def list_active(self):
        return list(self.vips)


class _Conexiones:
    async def get_active(self):
        return BusinessConnectionRecord(
            business_connection_id="bc-1",
            user_id=1,
            user_chat_id=1,
            date=AHORA,
            can_reply=True,
            is_enabled=True,
        )


class _SinConexion:
    async def get_active(self):
        return None


class _Coordinator:
    def __init__(self, vivos=None) -> None:
        self.vivos = vivos or []

    async def list_non_terminal(self, chat_id):
        return list(self.vivos)


def _servicio(
    *,
    abierto=True,
    vips=None,
    filas=None,
    vivos=None,
    conexiones=None,
    matcher=None,
    turns=None,
    coordinator=None,
):
    runner = _Runner()
    servicio = HorarioAperturaService(
        horario=_Horario(abierto),
        runner=runner,
        history=_History(filas or []),
        vips=_Vips(vips if vips is not None else [_vip()]),
        connections=conexiones or _Conexiones(),
        coordinator=coordinator if coordinator is not None else _Coordinator(vivos),
        turns=turns,
        matcher_prohibidas=matcher,
        clock=lambda: AHORA,
    )
    return servicio, runner


# --------------------------------------------------------------------------
# Helpers puros
# --------------------------------------------------------------------------


def test_rafaga_pendiente_toma_solo_lo_del_vip_al_final():
    filas = [
        _fila("vip", "viejo", minutos=90, mid=1),
        _fila("owner", "ya te contesto", minutos=80, mid=2),
        _fila("vip", "hola?", minutos=70, mid=3),
        _fila("vip", "sigues ahi?", minutos=60, mid=4),
    ]
    pendientes = rafaga_pendiente(filas, ahora=AHORA)
    assert [r["text"] for r in pendientes] == ["hola?", "sigues ahi?"]


def test_rafaga_pendiente_descarta_lo_mas_viejo_que_24h():
    filas = [
        _fila("vip", "de la semana pasada", minutos=60 * 48, mid=1),
        _fila("vip", "de anoche", minutos=600, mid=2),
    ]
    pendientes = rafaga_pendiente(filas, ahora=AHORA)
    assert [r["text"] for r in pendientes] == ["de anoche"]


def test_rafaga_pendiente_vacia_si_la_ultima_fila_es_de_la_duena():
    filas = [
        _fila("vip", "hola", minutos=60, mid=1),
        _fila("owner", "hola, dime", minutos=50, mid=2),
    ]
    assert rafaga_pendiente(filas, ahora=AHORA) == []


@pytest.mark.parametrize(
    "textos, esperado",
    [
        (["[imagen]"], True),
        (["[imagen] mira esto"], True),
        (["[imagen parte de álbum]"], True),
        (["[video]"], True),
        (["[imagen: una foto de la playa]"], False),
        (["hola"], False),
    ],
)
def test_trae_media_sin_ver(textos, esperado):
    assert trae_media_sin_ver(textos) is esperado


# --------------------------------------------------------------------------
# Barrido
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_con_la_ventana_cerrada_no_hace_nada():
    servicio, runner = _servicio(
        abierto=False, filas=[_fila("vip", "hola", minutos=30)]
    )
    resultado = await servicio.barrer()
    assert resultado.cerrado is True
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_retoma_la_rafaga_pendiente_con_un_solo_turno():
    filas = [
        _fila("vip", "hola", minutos=90, mid=3),
        _fila("vip", "sigues ahi?", minutos=80, mid=4),
    ]
    servicio, runner = _servicio(filas=filas)
    resultado = await servicio.barrer()
    assert resultado.abiertos == 1
    assert len(runner.llamadas) == 1
    incoming = runner.llamadas[0]
    assert "sigues ahi?" in incoming.text
    # El id real permite que el historial se actualice en vez de duplicarse.
    assert incoming.telegram_message_id == 4
    assert incoming.skip_coalesce is False


@pytest.mark.asyncio
async def test_sin_mensajes_pendientes_no_arranca_nada():
    servicio, runner = _servicio(filas=[_fila("owner", "te escribo yo", minutos=10)])
    resultado = await servicio.barrer()
    assert resultado.abiertos == 0
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_chat_con_turno_vivo_se_salta():
    servicio, runner = _servicio(
        filas=[_fila("vip", "hola", minutos=30)], vivos=[object()]
    )
    resultado = await servicio.barrer()
    assert resultado.abiertos == 0
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_vip_congelado_o_pausado_se_salta():
    congelado = _vip(frozen_until=AHORA + timedelta(hours=2))
    servicio, runner = _servicio(
        vips=[congelado], filas=[_fila("vip", "hola", minutos=30)]
    )
    assert (await servicio.barrer()).abiertos == 0
    assert runner.llamadas == []

    pausado = _vip(paused_until=AHORA + timedelta(hours=2))
    servicio, runner = _servicio(
        vips=[pausado], filas=[_fila("vip", "hola", minutos=30)]
    )
    assert (await servicio.barrer()).abiertos == 0
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_pausa_vencida_no_bloquea():
    vencido = _vip(paused_until=AHORA - timedelta(hours=2))
    servicio, runner = _servicio(
        vips=[vencido], filas=[_fila("vip", "hola", minutos=30)]
    )
    assert (await servicio.barrer()).abiertos == 1
    assert len(runner.llamadas) == 1


@pytest.mark.asyncio
async def test_sin_conexion_de_negocios_no_arranca():
    servicio, runner = _servicio(
        filas=[_fila("vip", "hola", minutos=30)], conexiones=_SinConexion()
    )
    assert (await servicio.barrer()).abiertos == 0
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_media_sin_ver_queda_marcada_para_la_cola_de_la_duena():
    servicio, runner = _servicio(filas=[_fila("vip", "[imagen]", minutos=30)])
    await servicio.barrer()
    assert runner.llamadas[0].media_unverified is True


@pytest.mark.asyncio
async def test_palabra_prohibida_no_se_contesta_por_el_pipeline_normal():
    servicio, runner = _servicio(
        filas=[_fila("vip", "cuanto cuesta", minutos=30)],
        matcher=lambda texto: ["cuesta"] if "cuesta" in texto else [],
    )
    assert (await servicio.barrer()).abiertos == 0
    assert runner.llamadas == []


# --------------------------------------------------------------------------
# Regresión: turnos ya atendidos sin respuesta (cerrar sin responder, escalar)
# --------------------------------------------------------------------------


def test_filtrar_ya_atendidos_descarta_por_message_id_y_conserva_los_nuevos():
    filas = [
        _fila("vip", "gracias", minutos=60, mid=100),
        _fila("vip", "oye otra duda", minutos=10, mid=101),
    ]
    restantes = filtrar_ya_atendidos(
        filas, ultimo_message_id=100, ultimo_turno_creado_en=AHORA - timedelta(minutes=59)
    )
    assert [r["telegram_message_id"] for r in restantes] == [101]


def test_filtrar_ya_atendidos_resiste_timestamp_refrescado_por_upsert():
    """Aunque el historial tenga un timestamp más nuevo, el mismo message_id ya fue atendido."""
    filas = [_fila("vip", "ok listo", minutos=1, mid=500)]
    restantes = filtrar_ya_atendidos(
        filas,
        ultimo_message_id=500,
        ultimo_turno_creado_en=AHORA - timedelta(hours=2),
    )
    assert restantes == []


def test_filtrar_ya_atendidos_cae_a_fecha_cuando_falta_message_id():
    filas = [
        {
            "role": "vip",
            "text": "ya atendido sin id",
            "telegram_message_id": None,
            "timestamp": (AHORA - timedelta(minutes=30)).isoformat(),
        },
        {
            "role": "vip",
            "text": "nuevo sin id",
            "telegram_message_id": None,
            "timestamp": (AHORA - timedelta(minutes=5)).isoformat(),
        },
    ]
    restantes = filtrar_ya_atendidos(
        filas,
        ultimo_message_id=None,
        ultimo_turno_creado_en=AHORA - timedelta(minutes=20),
    )
    assert [r["text"] for r in restantes] == ["nuevo sin id"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status_terminal",
    [
        TurnStatus.CLOSED_NO_REPLY.value,
        TurnStatus.ESCALATED.value,
        TurnStatus.FAILED.value,
    ],
)
async def test_no_reabre_mensaje_que_ya_tuvo_turno_terminal_sin_respuesta(
    status_terminal: str,
):
    turns = InMemoryTurnStore()
    await turns.create(
        TurnRecord(
            id=uuid4(),
            chat_id=CHAT,
            status=status_terminal,
            trigger_message_id=42,
            created_at=AHORA - timedelta(minutes=29),
        )
    )
    servicio, runner = _servicio(
        filas=[_fila("vip", "gracias linda", minutos=30, mid=42)],
        turns=turns,
    )
    resultado = await servicio.barrer()
    assert resultado.abiertos == 0
    assert resultado.saltados == 0
    assert runner.llamadas == []


@pytest.mark.asyncio
async def test_tras_cerrar_sin_responder_solo_retoma_mensajes_nuevos_fuera_de_horario():
    turns = InMemoryTurnStore()
    await turns.create(
        TurnRecord(
            id=uuid4(),
            chat_id=CHAT,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=100,
            created_at=AHORA - timedelta(hours=10),
        )
    )
    filas = [
        _fila("vip", "buenas noches", minutos=600, mid=100),
        _fila("vip", "oye una pregunta", minutos=120, mid=101),
        _fila("vip", "tienes lugar hoy?", minutos=119, mid=102),
    ]
    servicio, runner = _servicio(filas=filas, turns=turns)
    resultado = await servicio.barrer()
    assert resultado.abiertos == 1
    assert len(runner.llamadas) == 1
    incoming = runner.llamadas[0]
    assert "buenas noches" not in incoming.text
    assert "oye una pregunta" in incoming.text
    assert "tienes lugar hoy?" in incoming.text
    assert incoming.telegram_message_id == 102


@pytest.mark.asyncio
async def test_turno_sandbox_no_oculta_mensajes_reales_pendientes():
    turns = InMemoryTurnStore()
    await turns.create(
        TurnRecord(
            id=uuid4(),
            chat_id=CHAT,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=999,
            is_sandbox=True,
            created_at=AHORA,
        )
    )
    servicio, runner = _servicio(
        filas=[_fila("vip", "hola real", minutos=30, mid=50)],
        turns=turns,
    )
    resultado = await servicio.barrer()
    assert resultado.abiertos == 1
    assert len(runner.llamadas) == 1


@pytest.mark.asyncio
async def test_cerrar_sin_responder_manual_no_reaparece_en_barrido_ni_al_reiniciar():
    """Flujo completo: borrador -> cerrar sin responder -> barrido + reinicio = 0 pendientes."""
    class _NoopBehavior:
        async def cancel_pending(self, chat_id: int, *, reason: str = "") -> int:
            return 0

    owner_id = 999
    vip = _vip()
    turns = InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    behavior = _NoopBehavior()
    notifier = FakeOwnerNotifier()
    coordinator = TurnCoordinator(turns, approvals, behavior)

    turn = await coordinator.begin_turn(
        chat_id=CHAT,
        trigger_message_id=77,
        vip_id=vip.id,
        channel_type="vip",
    )
    await coordinator.transition(turn.id, TurnStatus.PENDING_APPROVAL)
    await approvals.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=turn.id,
            chat_id=CHAT,
            business_connection_id="bc-1",
            draft_text="Borrador sugerido",
            status="waiting",
            vip_id=vip.id,
            trigger_message_id=77,
        )
    )

    admin = AdminService(
        turns=turns,
        approvals=approvals,
        escalations=InMemoryEscalationStore(),
        traces=InMemoryTraceReaderWriter(),
        behavior=behavior,
        coordinator=coordinator,
        notifier=notifier,
        owner_telegram_id=owner_id,
        feature_silent_close_enabled=True,
    )

    closed = await admin.handle_close_without_reply(turn.id, actor_id=owner_id)
    assert closed is True
    stored_turn = await turns.get(turn.id)
    assert stored_turn is not None
    assert stored_turn.status == TurnStatus.CLOSED_NO_REPLY.value
    assert await approvals.list_waiting() == []

    # El barrido periódico (vía coordinator o vía turns) NO vuelve a abrir el borrador.
    servicio, runner = _servicio(
        vips=[vip],
        filas=[_fila("vip", "gracias", minutos=5, mid=77)],
        coordinator=coordinator,
        turns=turns,
    )
    resultado = await servicio.barrer()
    assert resultado.abiertos == 0
    assert runner.llamadas == []

    # Tampoco reaparece al reiniciar en la recuperación de pendientes.
    class _Clock:
        def now(self) -> datetime:
            return AHORA

        async def sleep(self, seconds: float) -> None:
            return None

    report = await run_startup_recovery(
        deliveries=deliveries,
        approvals=approvals,
        notifier=notifier,
        clock=_Clock(),
        turns=turns,
        feature_silent_close_enabled=True,
    )
    assert report.re_notified_approvals == 0
    assert notifier.drafts == []

    # Y si el VIP vuelve a escribir después (fuera de horario), ese nuevo mensaje sí entra.
    servicio_nuevo, runner_nuevo = _servicio(
        vips=[vip],
        filas=[
            _fila("vip", "gracias", minutos=120, mid=77),
            _fila("vip", "hola de nuevo", minutos=15, mid=78),
        ],
        coordinator=coordinator,
        turns=turns,
    )
    resultado_nuevo = await servicio_nuevo.barrer()
    assert resultado_nuevo.abiertos == 1
    assert len(runner_nuevo.llamadas) == 1
    assert runner_nuevo.llamadas[0].telegram_message_id == 78
    assert runner_nuevo.llamadas[0].text == "hola de nuevo"
