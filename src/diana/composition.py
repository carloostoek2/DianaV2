"""Composition root — wire Settings → stores → Director → Telegram.

May import all layers. Cognitive/application/behavior purity is unchanged.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable

from aiogram import Bot, Dispatcher
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from diana.application.admin_metrics_service import AdminMetricsService
from diana.application.admin_shadow_service import AdminShadowService, ShadowThresholds
from diana.application.admin_service import AdminService
from diana.application.admin_trace_service import AdminTraceService
from diana.application.autonomy_readiness_service import AutonomyReadinessService
from diana.application.autonomy_switch import AutonomySwitch
from diana.application.outcome_log_service import OutcomeLogService
from diana.application.reaction_signal import ReactionSignalClassifier
from diana.application.text_quality_heuristics import TextQualityScorer
from diana.application.profile_admin_service import ProfileAdminService
from diana.application.autonomous_mode_service import AutonomousModeService
from diana.application.calibration_service import CalibrationService
from diana.application.ephemeral_event_service import EphemeralEventService
from diana.application.ephemeral_knowledge import (
    CompositeKnowledgeAugmenter,
    EphemeralKnowledgeAugmenter,
)
from diana.application.gray_zone_proposal_service import GrayZoneProposalService
from diana.application.gray_zone_service import GrayZoneService
from diana.application.link import LinkCoordinator
from diana.application.metrics_service import MetricsAggregationService
from diana.application.memory_backfill_queue import MemoryBackfillQueue
from diana.application.mood_engine import MoodEngine
from diana.application.persona_admin_service import PersonaAdminService
from diana.application.persona_catalog_provider import PersonaCatalogProvider
from diana.application.persona_rule_drafter import PersonaRuleDrafter
from diana.application.promo_service import PromoService
from diana.application.recontact_personalizer import RecontactPersonalizer
from diana.application.recontact_service import (
    ApprovalsDeliveriesRouteResolver,
    RecontactService,
)
from diana.cognitive.runtime_thresholds import RuntimeThresholds
from diana.infrastructure.db.repositories.owner_marks import SqlOwnerMarkStore
from diana.application.recovery_startup import (
    DEFAULT_STALE_AFTER,
    run_startup_recovery,
)
from diana.application.sandbox import SandboxService
from diana.application.sandbox_knowledge import SandboxKnowledgeAugmenter
from diana.application.staging_service import StagingService
from diana.application.turn_classifier import (
    TurnClassifier,
    make_checkin_cut,
    make_pure_greeting_cut,
)
from diana.application.turn_coordinator import TurnCoordinator
from diana.application.turn_orchestrator import TurnOrchestrator
from diana.application.trust_budget_service import (
    DEFAULT_TRUST_BUDGET_DECREMENT_BY_SEVERITY,
    TrustBudgetService,
)
from diana.application.emotional_signal_detector import EmotionalSignalDetector
from diana.application.profile_synthesis_service import ProfileSynthesisService
from diana.application.profile_synthesis_trigger_service import (
    ProfileSynthesisTriggerService,
)
from diana.application.ports import TurnStore
from diana.behavior.engine import BehaviorEngine
from diana.behavior.ports import DelayPolicy
from diana.cognitive.analyst import Analyst
from diana.cognitive.context_builder import ContextBuilder
from diana.cognitive.decider import Decider
from diana.cognitive.director import ANALYST_HISTORY_LIMIT, CognitiveDirector
from diana.cognitive.persona_semantic import PersonaSemanticShadow
from diana.cognitive.repetition_guard import RepetitionGuard
from diana.cognitive.template_gate import (
    PhaticLightContext,
    TemplateGate,
    TemplateRule,
)
from diana.cognitive.embedding import EmbeddingService
from diana.application.j4_triggers import IA_TEMPLATE

from diana.cognitive.evaluator import Evaluator
from diana.cognitive.generator import Generator
from diana.cognitive.planner import Planner
from diana.cognitive.policy_distiller import PolicyDistiller
from diana.cognitive.persona_catalog import get_persona_catalog
from diana.cognitive.registry import build_default_registry
from diana.cognitive.thresholds import (
    DEFAULT_AUTONOMOUS_THRESHOLDS,
    DEFAULT_SUPERVISED_THRESHOLDS,
)
from diana.config import Settings
from diana.infrastructure.db.repositories.calibration_data import (
    SqlCalibrationDataSource,
)
from diana.infrastructure.db.repositories.gray_zone import GrayZoneQueryRepo
from diana.infrastructure.db.repositories.learning_metrics import (
    SqlLearningMetricsRepo,
)
from diana.infrastructure.db.repositories.metrics_data import SqlMetricsDataSource
from diana.infrastructure.db.repositories.staging import StagingCandidateRepo
from diana.infrastructure.db.repositories.synthesis_queue import (
    SqlProfileSynthesisQueueRepo,
)
from diana.infrastructure.db.repositories.approvals import SqlPendingApprovalStore
from diana.infrastructure.db.repositories.deliveries import SqlPendingDeliveryStore
from diana.infrastructure.db.repositories.escalations import SqlEscalationStore
from diana.infrastructure.db.repositories.history import SqlMessageHistoryRepo
from diana.infrastructure.db.repositories.link_events import SqlLinkEventStore
from diana.infrastructure.db.repositories.promo_executions import PromoExecutionRepo
from diana.infrastructure.db.repositories.promo_triggers import PromoTriggerRepo
from diana.infrastructure.db.repositories.business_connections import SqlBusinessConnectionStore
from diana.infrastructure.db.repositories.runtime_timers import SqlRuntimeTimerStore
from diana.infrastructure.db.repositories.recontact_schedules import (
    RecontactScheduleRepo,
)
from diana.infrastructure.db.repositories.system_config import SqlSystemConfigStore
from diana.infrastructure.db.repositories.contexts import ContextsRepo
from diana.infrastructure.db.repositories.persona_versions import PersonaVersionRepo
from diana.infrastructure.db.repositories.daily_message_limits import (
    SqlDailyMessageLimitStore,
)
from diana.infrastructure.db.repositories.atencion_cycles import SqlAtencionCycleStore
from diana.infrastructure.db.repositories.ephemeral_events import EphemeralEventRepo
from diana.infrastructure.db.repositories.emotional_signal import (
    SqlEmotionalSignalLogRepo,
)
from diana.infrastructure.db.repositories.turn_category import (
    SqlTurnCategoryLogRepo,
)
from diana.infrastructure.db.repositories.vip_mood_state import SqlVipMoodStateRepo
from diana.infrastructure.db.repositories.vip_profile import SqlVipProfileRepo
from diana.infrastructure.db.repositories.vip_profile_history import (
    SqlVipProfileHistoryRepo,
)
from diana.infrastructure.db.repositories.vip_trust_budget import (
    SqlVipTrustBudgetRepo,
)
from diana.infrastructure.db.repositories.turn_outcome import SqlTurnOutcomeLogRepo
from diana.infrastructure.db.repositories.traces import SqlTraceStore
from diana.infrastructure.db.repositories.turns import SqlTurnStore
from diana.infrastructure.db.repositories.vips import SqlVipStore
from diana.infrastructure.db.session import create_engine, create_session_factory
from diana.infrastructure.db.repositories.examples import ExamplesRepo
from diana.infrastructure.db.repositories.memories import MemoriesRepo
from diana.infrastructure.db.repositories.policies import PoliciesRepo
from diana.infrastructure.db.repositories.profiles import ProfilesRepo
from diana.infrastructure.vision.ocr import OcrEngine
from diana.infrastructure.vision.video_frames import FfmpegFrameExtractor
from diana.learning.post_turn import LearningService
from diana.llm.deepseek import DeepSeekProvider
from diana.llm.fake import FakeLLM
from diana.llm.gemini_vision import GeminiVisionProvider
from diana.llm.hot_swap import LLM_CONFIG_KEY, HotSwapLLMProvider
from diana.cognitive.image_vision import ImageDescriber
from diana.cognitive.video_vision import VideoDescriber
from diana.application.audio_transcription_service import (
    AudioTranscriptionService,
    audio_activity_snapshot,
)
from diana.application.image_vision_service import (
    ImageVisionService,
    vision_activity_snapshot,
)
from diana.application.video_vision_service import VideoVisionService
from diana.infrastructure.audio import (
    ColabWhisperClient,
    FfmpegAudioExtractor,
    ReplicateWhisperClient,
)
from diana.application.vip_opening import VipOpeningService
from diana.telegram.actuator import AiogramTelegramActuator
from diana.telegram.handlers.business import download_media_bytes
from diana.telegram.handlers.callbacks import CorrectSessionStore
from diana.telegram.handlers.doctrine import (
    DoctrineSessionStore,
    build_doctrine_router,
)
from diana.telegram.notifier import AiogramOwnerNotifier
from diana.telegram.setup import TelegramWiring, build_dispatcher

logger = logging.getLogger("diana.composition")

# Production persona from Anexo J.1 static catalog (lazy — no import-time I/O).
def _default_persona() -> str:
    return str(get_persona_catalog()["voz_configurada"]["persona"])


def __getattr__(name: str):
    """Lazy DEFAULT_PERSONA export without module-level catalog load."""
    if name == "DEFAULT_PERSONA":
        return _default_persona()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        import asyncio

        await asyncio.sleep(seconds)


def _build_vip_history_seed(
    settings: Settings,
    *,
    history: Any,
    notifier: Any = None,
    image_vision: Any = None,
    video_vision: Any = None,
    opening: Any = None,
) -> Any:
    """Arma el importador de historial del alta de VIP.

    La puerta es ``feature_vip_history_seed_enabled``: con la bandera apagada el
    servicio se construye igual (los puntos de alta no cambian) pero sin
    ``fetcher``, así que registrar un VIP nunca abre la sesión personal de
    Telegram. Cada intento de alta queda registrado con su motivo; configurar
    credenciales no alcanza para que el importador funcione.
    """
    from diana.application.vip_history_seed import VipHistorySeedService

    api_id = settings.telethon_api_id
    api_hash = settings.telethon_api_hash.get_secret_value().strip()
    session_path = (settings.telethon_session_path or "").strip()
    credentials_ready = bool(api_id and api_hash and session_path)
    fetcher = None
    disabled_reason: str | None = None
    if not settings.feature_vip_history_seed_enabled:
        disabled_reason = "flag_off"
        logger.info(
            "vip_history_seed_disabled_by_flag",
            extra={
                "session_path": session_path,
                "telethon_configured": credentials_ready,
                "reason": "feature_vip_history_seed_enabled=false",
            },
        )
    elif credentials_ready:
        from diana.infrastructure.telethon.vip_history_fetcher import (
            TelethonVipHistoryFetcher,
        )

        fetcher = TelethonVipHistoryFetcher(
            api_id=int(api_id),
            api_hash=api_hash,
            session_path=session_path,
            media_limit=settings.vip_history_media_limit,
        )
        logger.info(
            "vip_history_seed_enabled",
            extra={
                "session_path": session_path,
                "limit": settings.vip_history_seed_limit,
            },
        )
    else:
        disabled_reason = "missing_telethon_config"
        logger.info("vip_history_seed_disabled_missing_telethon_config")
    return VipHistorySeedService(
        history=history,
        fetcher=fetcher,
        limit=settings.vip_history_seed_limit,
        notifier=notifier,
        disabled_reason=disabled_reason,
        image_vision=image_vision,
        video_vision=video_vision,
        opening=opening,
    )


def _build_vision_health(
    settings: Settings,
    *,
    image_ready: bool,
    video_ready: bool,
    captioner_ready: bool,
    audio_ready: bool = False,
    audio_backend_ready: bool = False,
    audio_colab_ready: bool = False,
    audio_replicate_ready: bool = False,
) -> dict[str, Any]:
    """Estado real de la visión y audio para ``/health`` (sin secretos).

    Responde dos preguntas que antes solo vivían en un log de arranque:
    ¿la bandera está encendida pero falta la clave? ¿está armada y no ha
    analizado nada? ``ok`` es ``False`` solo cuando una bandera encendida no
    puede operar; ``activity`` es informativo.
    """
    activity = vision_activity_snapshot()
    image_activity = activity.get("image", {})
    video_activity = activity.get("video", {})
    audio_activity = audio_activity_snapshot()

    def _block(flag: bool, ready: bool, counters: dict[str, int]) -> dict[str, Any]:
        problems: list[str] = []
        if flag and not captioner_ready:
            problems.append("missing_gemini_api_key")
        elif flag and not ready:
            problems.append("not_ready")
        return {
            "flag": bool(flag),
            "ready": bool(ready),
            "key_configured": bool(captioner_ready),
            **counters,
            "activity": "active" if counters.get("analyzed", 0) else "none",
            "ok": not problems,
            "problems": problems,
        }

    audio_problems: list[str] = []
    if settings.feature_audio_transcription_enabled and not audio_backend_ready:
        audio_problems.append("no_audio_backend")
    elif settings.feature_audio_transcription_enabled and not audio_ready:
        audio_problems.append("not_ready")
    audio_block: dict[str, Any] = {
        "flag": bool(settings.feature_audio_transcription_enabled),
        "ready": bool(audio_ready),
        "backend": settings.audio_transcription_backend,
        "colab_configured": bool(audio_colab_ready),
        "replicate_configured": bool(audio_replicate_ready),
        **audio_activity,
        "activity": "active" if audio_activity.get("analyzed", 0) else "none",
        "ok": not audio_problems,
        "problems": audio_problems,
    }

    image_block = _block(
        settings.feature_image_vision_enabled, image_ready, image_activity
    )
    video_block = _block(
        settings.feature_video_vision_enabled, video_ready, video_activity
    )
    return {
        "ok": image_block["ok"] and video_block["ok"] and audio_block["ok"],
        "image": image_block,
        "video": video_block,
        "audio": audio_block,
    }


class RandomDelayPolicy(DelayPolicy):
    """Mode-aware human-like delays (REQ-HUM-01/04).

    Supervised default: fixed 120s. Autonomous: uniform 180–480s.
    Typing duration scales with text length (8 chars/sec, 2–15s clamped).

    Micro-delays match human typing cadence: pre-read pause, post-read
    reaction time, and inter-message gap (diana v1 parity).

    REQ-NFR-01: all range mins must be > 0 (FixedDelayPolicy free for tests).
    """

    def __init__(
        self,
        *,
        supervised_min: float = 120.0,
        supervised_max: float = 120.0,
        autonomous_min: float = 180.0,
        autonomous_max: float = 480.0,
        typing_per_char: float = 0.125,
        typing_min: float = 2.0,
        typing_max: float = 15.0,
        pre_read_min: float = 0.3,
        pre_read_max: float = 1.0,
        post_read_min: float = 1.5,
        post_read_max: float = 4.0,
        inter_gap_min: float = 1.5,
        inter_gap_max: float = 3.0,
        rng: random.Random | None = None,
    ) -> None:
        for label, lo, hi in (
            ("supervised", supervised_min, supervised_max),
            ("autonomous", autonomous_min, autonomous_max),
        ):
            if lo <= 0:
                raise ValueError(f"{label}_min must be > 0 (REQ-NFR-01)")
            if hi < lo:
                raise ValueError(f"{label}_max must be >= {label}_min")
        self._supervised_min = supervised_min
        self._supervised_max = supervised_max
        self._autonomous_min = autonomous_min
        self._autonomous_max = autonomous_max
        self._per_char = typing_per_char
        self._typing_min = typing_min
        self._typing_max = typing_max
        self._pre_read_min = pre_read_min
        self._pre_read_max = pre_read_max
        self._post_read_min = post_read_min
        self._post_read_max = post_read_max
        self._inter_gap_min = inter_gap_min
        self._inter_gap_max = inter_gap_max
        self._rng = rng or random.Random()

    def initial_delay_seconds(self, mode: str = "supervised") -> float:
        if mode == "autonomous":
            return self._rng.uniform(self._autonomous_min, self._autonomous_max)
        # supervised and fake_delivery share the supervised (owner-visible) wait
        return self._rng.uniform(self._supervised_min, self._supervised_max)

    def typing_duration_seconds(self, text: str) -> float:
        raw = len(text or "") * self._per_char
        return min(max(raw, self._typing_min), self._typing_max)

    def pre_read_delay_seconds(self) -> float:
        return self._rng.uniform(self._pre_read_min, self._pre_read_max)

    def post_read_delay_seconds(self) -> float:
        return self._rng.uniform(self._post_read_min, self._post_read_max)

    def inter_message_gap_seconds(self) -> float:
        return self._rng.uniform(self._inter_gap_min, self._inter_gap_max)


class TurnStoreStatusReader:
    """Thin adapter: TurnStore → behavior TurnStatusReader (no cognitive imports)."""

    def __init__(self, turns: TurnStore) -> None:
        self._turns = turns

    async def get_status(self, turn_id: Any) -> str | None:
        row = await self._turns.get(turn_id)
        return None if row is None else row.status


@dataclass
class AppContainer:
    """Fully wired F1 application graph."""

    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    bot: Bot
    dispatcher: Dispatcher
    orchestrator: TurnOrchestrator
    admin: AdminService
    behavior: BehaviorEngine
    coordinator: TurnCoordinator
    vips: SqlVipStore
    deliveries: SqlPendingDeliveryStore
    approvals: SqlPendingApprovalStore
    notifier: AiogramOwnerNotifier
    correct_sessions: CorrectSessionStore
    forbidden_keywords: list[str]
    clock: SystemClock
    wiring: TelegramWiring
    gray_zone: GrayZoneService | None = None
    sandbox: SandboxService | None = None
    admin_trace: AdminTraceService | None = None
    trace_store: SqlTraceStore | None = None
    recontact: RecontactService | None = None
    promo: PromoService | None = None
    calibration: CalibrationService | None = None
    metrics: MetricsAggregationService | None = None
    metrics_data: SqlMetricsDataSource | None = None
    admin_metrics: AdminMetricsService | None = None
    shadow_admin: AdminShadowService | None = None
    profile_admin: ProfileAdminService | None = None
    # Fila 4 (SPEC-AUTONOMIA-CALIBRACION): outcome ledger + readiness panel.
    outcome_log: OutcomeLogService | None = None
    autonomy_readiness: AutonomyReadinessService | None = None
    # Interruptor de autonomía general (AGENTS §4.28): vivo en proceso, persistido.
    general_autonomy: AutonomySwitch | None = None
    turn_outcome_repo: SqlTurnOutcomeLogRepo | None = None
    # Message history (C3 reaction job reads the VIP follow-up window).
    history: Any | None = None
    runtime_thresholds: RuntimeThresholds | None = None
    turns: SqlTurnStore | None = None
    runtime_timers: SqlRuntimeTimerStore | None = None
    business_connections: SqlBusinessConnectionStore | None = None
    persona_admin: PersonaAdminService | None = None
    ephemeral_event_service: EphemeralEventService | None = None
    backfill_queue: MemoryBackfillQueue | None = None
    backfill_wake: asyncio.Event | None = None
    # Scheduled history re-import for existing VIPs (None when flag off).
    history_reimport: object | None = None
    # REQ-MEM-06: interpreted context store (repo always built; writer gated).
    contexts_repo: ContextsRepo | None = None
    # Evo-Agente Fase 0: shadow emotional detector (None when flag off).
    emotional_detector: EmotionalSignalDetector | None = None
    # Evo-Agente Fase 1: profile-synthesis trigger + service (None when flag off).
    profile_synthesis_trigger: ProfileSynthesisTriggerService | None = None
    profile_synthesis_service: ProfileSynthesisService | None = None
    # Evo-Agente Fase 0 repos exposed for the AgentDataPurgeJob (TTL by table).
    vip_profile_history_repo: SqlVipProfileHistoryRepo | None = None
    turn_category_log_repo: SqlTurnCategoryLogRepo | None = None
    emotional_signal_log_repo: SqlEmotionalSignalLogRepo | None = None
    # Evo-Agente Fase 2/3: pure classifier + mood engine (None when flag off);
    # vip_mood_state_repo exposed for the mood hook + future Fase 5 readers.
    turn_classifier: object | None = None
    mood_engine: object | None = None
    vip_mood_state_repo: SqlVipMoodStateRepo | None = None
    # Evo-Agente Fase 5: trust-budget service (built ALWAYS — consumed by
    # admin/profile_admin/thresholds even when the flag is off) + its repo.
    # ``trust_budget_wired`` mirrors ``settings.feature_trust_budget`` so the
    # boot hydrate (load_runtime_thresholds) can tell the flag apart from the
    # always-built service object (review round 2 nit).
    trust_budget: object | None = None
    trust_budget_wired: bool = False
    vip_trust_budget_repo: SqlVipTrustBudgetRepo | None = None
    # Horario de atención (AGENTS §4.27): servicio de la ventana + barrido de
    # apertura. Ambos quedan en None cuando la bandera está apagada.
    horario_atencion: Any | None = None
    horario_apertura: Any | None = None
    # Fase 6 (vínculo Lucien→Diana): link coordinator (built ALWAYS — consumed
    # via dispatcher gated by feature_link_enabled).
    link_coordinator: LinkCoordinator | None = None
    # hardener/persona-reglas ítem 3 (D1/D2): shared embedder (boot warmup job)
    # and policies repo (zero-vector repair) exposed for main.py.
    embedding_svc: Any | None = None
    policies_repo: Any | None = None
    # Visión de media: generador del bloque de estado para /health (main.py).
    # Es una función, no un dict, para que los contadores de actividad se lean
    # en cada consulta y no queden congelados en el arranque.
    vision_health: Callable[[], dict[str, Any]] | None = None


def build_app(
    settings: Settings,
    *,
    bot: Bot | None = None,
    llm: Any | None = None,
    use_fake_llm: bool = False,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    engine: AsyncEngine | None = None,
    delay_policy: DelayPolicy | None = None,
) -> AppContainer:
    """Wire SQL repos → Director → Orchestrator → Admin → Dispatcher."""
    eng = engine or create_engine(settings.database_url.get_secret_value())
    sf = session_factory or create_session_factory(eng)

    turns = SqlTurnStore(sf)
    approvals = SqlPendingApprovalStore(sf)
    deliveries = SqlPendingDeliveryStore(sf)
    escalations = SqlEscalationStore(sf)
    history = SqlMessageHistoryRepo(sf)
    traces = SqlTraceStore(sf, ttl_days=settings.trace_ttl_days)
    admin_trace = AdminTraceService(traces=traces, trace_ttl_days=settings.trace_ttl_days)
    vips = SqlVipStore(sf)
    config_store = SqlSystemConfigStore(sf)
    # Interruptor de autonomía general (AGENTS §4.28): estado durable que la
    # dueña cambia desde Telegram. El valor de entorno sigue siendo el
    # kill-switch; ``load_general_autonomy`` carga el estado guardado al arrancar.
    general_autonomy = AutonomySwitch(
        store=config_store,
        env_master_on=settings.feature_autonomous_mode,
    )
    # Horario de atencion (AGENTS §4.27): ventana configurable desde el panel.
    # Bandera apagada ⇒ servicio inerte; el horario nace `activo=false` (24 h).
    from diana.application.horario_atencion import HorarioAtencionService

    horario_atencion = HorarioAtencionService(
        config_store,
        enabled=settings.feature_business_hours_enabled,
    )

    # Evo-Agente Fase 0: repos for the agent-evolution tables (schema-first).
    # Wired here because the detector (shadow writer) and the purge job need them.
    vip_profile_repo = SqlVipProfileRepo(sf)
    vip_profile_history_repo = SqlVipProfileHistoryRepo(sf)
    vip_mood_state_repo = SqlVipMoodStateRepo(sf)
    vip_trust_budget_repo = SqlVipTrustBudgetRepo(sf)
    turn_category_log_repo = SqlTurnCategoryLogRepo(sf)
    emotional_signal_repo = SqlEmotionalSignalLogRepo(sf)
    # Fila 4: outcome ledger repo (reads existing tables + turn_outcome_log).
    turn_outcome_repo = SqlTurnOutcomeLogRepo(sf)
    # Forbidden keywords: the boot-loaded mutable list (load_forbidden_keywords
    # mutates this exact object at startup) — the H1 scorer sees live updates.
    forbidden_keywords: list[str] = []

    token = settings.telegram_bot_token.get_secret_value()
    bot_inst = bot or Bot(token=token)
    actuator = AiogramTelegramActuator(bot_inst)
    notifier = AiogramOwnerNotifier(
        bot_inst, owner_telegram_id=settings.owner_telegram_id
    )
    # Cuentas vinculadas (FEATURE_LINKED_ACCOUNTS_ENABLED, migración 039): la
    # dueña declara que dos cuentas VIP son la misma persona. El resolver es
    # fail-open (sin vínculo legible = cuenta aislada, comportamiento previo).
    from diana.application.linked_accounts import (
        LinkedAccountResolver,
        LinkedHistoryPort,
        LinkedMemoryRepo,
        LinkedPrimaryFirstReader,
        VipLinkService,
    )
    from diana.infrastructure.db.repositories.vip_links import SqlVipLinksRepo

    vip_links_repo = SqlVipLinksRepo(sf)
    linked_accounts = LinkedAccountResolver(
        vip_links_repo, enabled=settings.feature_linked_accounts_enabled
    )
    vip_link_service = (
        VipLinkService(
            store=vip_links_repo,
            vips=vips,
            resolver=linked_accounts,
            enabled=True,
        )
        if settings.feature_linked_accounts_enabled
        else None
    )
    if settings.feature_linked_accounts_enabled:
        notifier.set_linked_label_resolver(linked_accounts.owner_label)
    # Person-level history: only for the cognitive reads (Analyst window +
    # knowledge.history/context). Orchestrator/bursts/delivery stay per chat.
    cognitive_history = (
        LinkedHistoryPort(history, linked_accounts)
        if settings.feature_linked_accounts_enabled
        else history
    )
    # Visión de media (FEATURE_IMAGE_VISION_ENABLED / FEATURE_VIDEO_VISION_ENABLED):
    # filtro local de privacidad (OCR sobre la foto, OCR sobre fotogramas del
    # video) + descripción con Gemini. Se arma SIEMPRE: la bandera gobierna el
    # comportamiento y una GEMINI_API_KEY vacía deja sin describer, así que el
    # cableado queda declarativo y con la bandera apagada nada cambia.
    image_ocr = OcrEngine()
    vision_provider = (
        GeminiVisionProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_vision_model,
            timeout=settings.gemini_vision_timeout_s,
            video_timeout=settings.gemini_video_timeout_s,
        )
        if settings.gemini_api_key.get_secret_value().strip()
        else None
    )
    image_describer = (
        ImageDescriber(vision=vision_provider) if vision_provider else None
    )
    image_vision = ImageVisionService(
        ocr=image_ocr,
        describer=image_describer,
        enabled=settings.feature_image_vision_enabled,
    )
    video_describer = (
        VideoDescriber(vision=vision_provider) if vision_provider else None
    )
    video_vision = VideoVisionService(
        frames=FfmpegFrameExtractor(max_frames=settings.video_vision_max_frames),
        ocr=image_ocr,
        describer=video_describer,
        enabled=settings.feature_video_vision_enabled,
        send_max_bytes=settings.video_vision_send_max_bytes,
        frames_to_send=settings.video_vision_frames_sent,
    )
    # Transcripción de audio (FEATURE_AUDIO_TRANSCRIPTION_ENABLED): Colab Whisper
    # bajo demanda (comparte GPU con Multibot 2) y respaldo Replicate opcional.
    colab_whisper = ColabWhisperClient(
        url_file=settings.audio_colab_url_file,
        api_key_file=settings.audio_colab_api_key_file,
        start_request_file=settings.audio_colab_start_request_file,
        state_file=settings.audio_colab_state_file,
        start_wait_s=settings.audio_colab_start_wait_s,
        max_start_wait_s=settings.audio_colab_start_max_wait_s,
        poll_interval_s=settings.audio_colab_poll_interval_s,
        down_grace_s=settings.audio_colab_down_grace_s,
        health_timeout_s=settings.audio_colab_health_timeout_s,
        http_timeout_s=settings.audio_colab_http_timeout_s,
    )
    replicate_whisper = ReplicateWhisperClient(
        api_token=settings.replicate_api_token,
        version=settings.replicate_whisper_version,
        timeout_s=settings.replicate_whisper_timeout_s,
    )
    audio_transcription = AudioTranscriptionService(
        colab=colab_whisper,
        replicate=replicate_whisper,
        extractor=FfmpegAudioExtractor(),
        enabled=settings.feature_audio_transcription_enabled,
        backend=settings.audio_transcription_backend,
        language=settings.audio_transcription_language,
    )
    media_downloader = (
        functools.partial(download_media_bytes, bot_inst)
        if (
            (
                settings.feature_image_vision_enabled
                or settings.feature_video_vision_enabled
            )
            and vision_provider is not None
        )
        or audio_transcription.enabled
        else None
    )
    # Estado explícito al arrancar: una función apagada no debe parecer un
    # "no había nada que analizar".
    logger.info(
        "media_vision_wired",
        extra={
            "image_enabled": settings.feature_image_vision_enabled,
            "video_enabled": settings.feature_video_vision_enabled,
            "video_max_frames": settings.video_vision_max_frames,
            "captioner": vision_provider is not None,
            "audio_enabled": settings.feature_audio_transcription_enabled,
            "audio_ready": audio_transcription.enabled,
            "audio_backend": settings.audio_transcription_backend,
            "audio_colab_ready": colab_whisper.is_configured(),
            "audio_replicate_ready": replicate_whisper.is_configured(),
        },
    )
    vision_health = functools.partial(
        _build_vision_health,
        settings,
        image_ready=image_vision.enabled,
        video_ready=video_vision.enabled,
        captioner_ready=vision_provider is not None,
        audio_ready=audio_transcription.enabled,
        audio_backend_ready=audio_transcription.backend_ready,
        audio_colab_ready=colab_whisper.is_configured(),
        audio_replicate_ready=replicate_whisper.is_configured(),
    )
    clock = SystemClock()
    # Fase 6 (vínculo Lucien→Diana): built ALWAYS (trust_budget pattern) — the
    # dispatcher gates the link callback router + middleware via feature flag.
    link_events_store = SqlLinkEventStore(sf)
    link_coordinator = LinkCoordinator(
        vips=vips,
        links=link_events_store,
        notifier=notifier,
        owner_telegram_id=settings.owner_telegram_id,
        clock=clock.now,
        disable_frozen_until=settings.link_disable_frozen_until,
        enabled=settings.feature_link_enabled,
    )
    # Evo-Agente Fase 5: the trust-budget service is built ALWAYS — admin
    # (correction event), profile_admin (ficha) and load_runtime_thresholds
    # consume it even when ``feature_trust_budget`` is off (the consumers gate
    # the wiring themselves with ``... if settings.feature_trust_budget else None``).
    trust_budget_service = TrustBudgetService(
        store=vip_trust_budget_repo,
        turn_category_log=turn_category_log_repo,
        clock=clock.now,
        initial=settings.trust_budget_initial,
        increment=settings.trust_budget_increment,
        decrement=settings.trust_budget_decrement,
        threshold=settings.trust_budget_threshold,
        dispersion_high=settings.trust_dispersion_high,
        trend_window_days=settings.trust_trend_window_days,
        # SPEC-EA-07: severity-graded decrement. The flag lives ONLY here (the
        # math), never in AdminService — which just threads severity as metadata.
        decrement_by_severity=DEFAULT_TRUST_BUDGET_DECREMENT_BY_SEVERITY,
        severity_decrement_enabled=(
            settings.feature_severity_trust_decrement_enabled
        ),
    )
    policy = delay_policy or RandomDelayPolicy(
        supervised_min=settings.delivery_supervised_delay_min,
        supervised_max=settings.delivery_supervised_delay_max,
        autonomous_min=settings.delivery_autonomous_delay_min,
        autonomous_max=settings.delivery_autonomous_delay_max,
        typing_per_char=settings.delivery_typing_per_char,
        typing_min=settings.delivery_typing_min_seconds,
        typing_max=settings.delivery_typing_max_seconds,
        pre_read_min=settings.delivery_pre_read_delay_min,
        pre_read_max=settings.delivery_pre_read_delay_max,
        post_read_min=settings.delivery_post_read_delay_min,
        post_read_max=settings.delivery_post_read_delay_max,
        inter_gap_min=settings.delivery_inter_message_gap_min,
        inter_gap_max=settings.delivery_inter_message_gap_max,
    )
    runtime_timers_store = SqlRuntimeTimerStore(sf)
    bc_store = SqlBusinessConnectionStore(sf)
    feature_advanced_behavior = settings.feature_advanced_behavior
    # Silent-close reaction (2026-12-05): the visible half of "I saw it, I am
    # not writing". Optional — without the flag or Telethon credentials the
    # engine simply marks read, byte-identical to the pre-feature behavior.
    reaction_sender = None
    if (
        settings.feature_silent_close_reaction_enabled
        and settings.feature_silent_close_enabled
    ):
        _reaction_api_id = settings.telethon_api_id
        _reaction_api_hash = settings.telethon_api_hash.get_secret_value().strip()
        _reaction_session = (settings.telethon_session_path or "").strip()
        if _reaction_api_id and _reaction_api_hash and _reaction_session:
            from diana.infrastructure.telethon.reaction_sender import (
                TelethonReactionSender,
            )

            reaction_sender = TelethonReactionSender(
                api_id=int(_reaction_api_id),
                api_hash=_reaction_api_hash,
                session_path=_reaction_session,
                emoji=settings.silent_close_reaction_emoji,
            )
            logger.info(
                "silent_close_reaction_enabled",
                extra={"session_path": _reaction_session},
            )
        else:
            logger.info(
                "silent_close_reaction_disabled_missing_telethon_config"
            )
    # Marcar audios/videos circulares como escuchados (cuenta personal Telethon):
    # la Bot API solo marca leído (doble palomita); quitar el puntito requiere
    # messages.readMessageContents. Best-effort solo cuando sí hubo transcripción.
    content_reader = None
    if settings.feature_audio_transcription_enabled:
        _cr_api_id = settings.telethon_api_id
        _cr_api_hash = settings.telethon_api_hash.get_secret_value().strip()
        _cr_session = (settings.telethon_session_path or "").strip()
        if _cr_api_id and _cr_api_hash and _cr_session:
            from diana.infrastructure.telethon.content_reader import (
                TelethonContentReader,
            )

            content_reader = TelethonContentReader(
                api_id=int(_cr_api_id),
                api_hash=_cr_api_hash,
                session_path=_cr_session,
            )
            logger.info(
                "audio_content_reader_enabled",
                extra={"session_path": _cr_session},
            )
        else:
            logger.info("audio_content_reader_disabled_missing_telethon_config")
    behavior = BehaviorEngine(
        actuator,
        deliveries,
        clock=clock,
        delay_policy=policy,
        turn_status=TurnStoreStatusReader(turns),
        max_send_attempts=settings.delivery_max_send_attempts,
        retry_backoff_seconds=settings.delivery_retry_backoff_seconds,
        feature_advanced_behavior=feature_advanced_behavior,
        quirk_probability=0.20 if feature_advanced_behavior else 0.0,
        runtime_timer_store=runtime_timers_store,
        reaction_sender=reaction_sender,
        content_reader=content_reader,
    )

    if llm is not None:
        provider = llm
    elif use_fake_llm or not settings.deepseek_api_key.get_secret_value().strip():
        provider = FakeLLM()
        logger.warning("using FakeLLM — set DEEPSEEK_API_KEY for production")
    else:
        base = DeepSeekProvider(
            api_key=settings.deepseek_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            thinking_enabled=settings.llm_thinking_enabled,
            thinking_effort=settings.llm_thinking_effort,
            pii_masking=settings.feature_pii_masking_enabled,
        )
        # ADM-03: hot-swap the model/base_url at runtime via system_config
        # key "llm" (admin surface) without a restart. No overrides → the
        # wrapper delegates to the base provider untouched.
        provider = HotSwapLLMProvider(
            base=base,
            api_key=settings.deepseek_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            thinking_enabled=settings.llm_thinking_enabled,
            thinking_effort=settings.llm_thinking_effort,
            config_source=lambda: config_store.get(LLM_CONFIG_KEY),
        )

    # F2 knowledge services (Item 1)
    # Loaded in background at boot (EmbeddingWarmupJob, main.py); embed() still
    # lazy-loads if the warmup has not finished or failed.
    embedding_svc = EmbeddingService()
    memories_repo = MemoriesRepo(sf)
    policies_repo = PoliciesRepo(sf)
    examples_repo = ExamplesRepo(sf)
    profiles_repo = ProfilesRepo(sf, embedder=embedding_svc)
    # REQ-MEM-06: interpreted temporal context store (table created in
    # migration 003, left unwired until now). Repo is always built; the
    # registry and the post-turn writer are gated on the context flag below.
    contexts_repo = ContextsRepo(sf)

    # ---- F2 Item 3: feature flags, gray zone, sandbox ----
    # Feature flags come from Settings (source of truth). DB-side overrides
    # are not implemented in F2 (load_feature_flags removed per review).
    feature_gray_zone_enabled = settings.feature_gray_zone_enabled
    feature_sandbox_enabled = settings.feature_sandbox_enabled
    feature_autonomous_mode = settings.feature_autonomous_mode
    feature_staging_enabled = settings.feature_staging_enabled
    feature_general_mode_enabled = settings.feature_general_mode_enabled
    # AGENTS §4.26: closing gate. Same value for the live and the shadow
    # Decider so the shadow re-decision stays comparable.
    feature_silent_close_enabled = settings.feature_silent_close_enabled

    # GrayZoneService — created only when the feature is enabled.
    # When disabled, TurnOrchestrator receives None (dead-code guard).
    # staging_repo is shared with StagingService when both flags are on.
    gray_zone_repo: GrayZoneQueryRepo | None = None
    staging_repo: StagingCandidateRepo | None = None
    if feature_gray_zone_enabled:
        staging_repo = StagingCandidateRepo(sf)
        gray_zone_repo = GrayZoneQueryRepo(sf)
        policy_distiller = PolicyDistiller()
        gray_zone = GrayZoneService(
            query_repo=gray_zone_repo,
            vip_store=vips,
            staging_repo=staging_repo,
            distiller=policy_distiller,
            policies_repo=policies_repo,
            embedder=embedding_svc,
        )
    else:
        gray_zone = None

    # SandboxService — v1 session model + package fixture catalog (not insert_sandbox)
    sandbox = SandboxService() if feature_sandbox_enabled else None
    sandbox_augmenter = (
        SandboxKnowledgeAugmenter(sandbox) if sandbox is not None else None
    )

    # H7: StagingService for owner corrections — only when feature_staging_enabled.
    if feature_staging_enabled:
        if staging_repo is None:
            staging_repo = StagingCandidateRepo(sf)
        staging = StagingService(
            staging_repo=staging_repo,
            examples_repo=examples_repo,
            policies_repo=policies_repo,
            sandbox=sandbox,
            embedder=embedding_svc,
        )
    else:
        staging = None

    # Shared runtime thresholds: calibration updates mins live for Decider (R2).
    runtime_thresholds = RuntimeThresholds(
        autonomous=dict(DEFAULT_AUTONOMOUS_THRESHOLDS),
    )

    # Decider with gray zone + autonomous flags (must be before Director).
    # Defaults false → F2 parity; L3 send only when flag true and dims meet mins.
    decider = Decider(
        feature_gray_zone_enabled=feature_gray_zone_enabled,
        # Live master switch: the owner turns general autonomy on/off from
        # Telegram without a restart; env flag remains the kill-switch.
        feature_autonomous_mode=general_autonomy.is_active,
        feature_silent_close_enabled=feature_silent_close_enabled,
        runtime_thresholds=runtime_thresholds,
    )

    # Shadow simulation decider: same matrix, autonomy switch ON — used ONLY by
    # the owner consult surface (modo sombra) to re-decide stored turns and
    # show what WOULD have happened under full autonomy. Never decides live.
    shadow_decider = Decider(
        feature_gray_zone_enabled=feature_gray_zone_enabled,
        feature_autonomous_mode=True,
        feature_silent_close_enabled=feature_silent_close_enabled,
        runtime_thresholds=runtime_thresholds,
    )

    # Fila 4 (SPEC-AUTONOMIA-CALIBRACION): the outcome ledger service. Built
    # ALWAYS (shadow_admin pattern) — the orchestrator/admin/reaction hooks are
    # wired only when the quality flag is on; the readiness panel reads the
    # on-the-fly comparativas regardless.
    outcome_log = OutcomeLogService(
        decider=shadow_decider,
        store=turn_outcome_repo,
        source=turn_outcome_repo,
        scorer=(
            TextQualityScorer(forbidden_keywords=forbidden_keywords)
            if settings.feature_autonomy_quality_enabled
            else None
        ),
        vips=vips,
        trust_budget=trust_budget_service,
        reaction_classifier=(
            ReactionSignalClassifier()
            if settings.feature_autonomy_quality_enabled
            else None
        ),
        enabled=settings.feature_autonomy_quality_enabled,
        reaction_window_hours=settings.outcome_reaction_window_hours,
    )

    # Fila 4 — Camino a la autonomía (C5/C6). Built ALWAYS (the menu renders
    # "sin datos" when nothing is measured); the recommendation/activation is
    # gated by feature_autonomy_recommendation_enabled. Constructed here (before
    # AdminService) so the owner draft DM can embed the Autonomía snapshot.
    # Mins are read live from the shared decider (calibration-aware).
    autonomy_readiness = AutonomyReadinessService(
        outcome=outcome_log,
        trust=vip_trust_budget_repo,
        vips=vips,
        window_days=settings.autonomy_window_days,
        confidence_min=settings.autonomy_confidence_min,
        match_rate_min=settings.autonomy_match_rate_min,
        recommendation_enabled=settings.feature_autonomy_recommendation_enabled,
        autonomous_mins=decider.autonomous_mins,
    )

    # AMS L2 gate — always constructed; with L1 false is_autonomous_enabled → False.
    ams = AutonomousModeService(
        feature_autonomous_mode=feature_autonomous_mode,
        global_mode=settings.global_mode,
        vip_store=vips,
        notifier=notifier,
        autonomous_thresholds=dict(DEFAULT_AUTONOMOUS_THRESHOLDS),
        autonomy_switch=general_autonomy,
    )

    # F3 recontact — always construct; methods no-op when flag false.
    # Built before TurnCoordinator so BR-07 cancel hook can be injected.
    feature_recontact_enabled = settings.feature_recontact_enabled
    recontact_schedules_repo = RecontactScheduleRepo(sf)
    route_resolver = ApprovalsDeliveriesRouteResolver(approvals, deliveries)

    async def _has_open_gray_zone(vip_id: Any) -> bool:
        if gray_zone_repo is None:
            return False
        open_rows = await gray_zone_repo.list_open()
        return any(q.vip_id == vip_id for q in open_rows)

    async def _is_sandbox_vip(vip_id: Any) -> bool:
        """True when VIP's private chat_id has an active sandbox session.

        Sandbox sessions are keyed by Telegram chat_id; for private VIP
        chats that equals ``telegram_user_id``.
        """
        if sandbox is None:
            return False
        vip = await vips.get_by_id(vip_id)
        if vip is None:
            return False
        return sandbox.is_active(vip.telegram_user_id)

    # Reduced-pipeline recontact personalization (REE-02/COG-15): LLM +
    # VIP memory/profile/policies; fail-soft to the fixed templates.
    recontact_personalizer = RecontactPersonalizer(
        llm=provider,
        memories=memories_repo,
        policies=policies_repo,
        profiles=vip_profile_repo,
    )

    recontact = RecontactService(
        feature_recontact_enabled=feature_recontact_enabled,
        schedules=recontact_schedules_repo,
        vips=vips,
        config=config_store,
        approvals=approvals,
        ams=ams,
        behavior=behavior,
        turns=turns,
        route_resolver=route_resolver,
        notifier=notifier,
        clock=clock,
        delivery_mode=settings.global_mode,
        has_open_gray_zone=(
            _has_open_gray_zone if feature_gray_zone_enabled else None
        ),
        is_sandbox_vip=_is_sandbox_vip if sandbox is not None else None,
        history=history,
        sandbox=sandbox,
        personalizer=recontact_personalizer,
        linked_accounts=(
            linked_accounts if settings.feature_linked_accounts_enabled else None
        ),
    )

    from diana.application.approval_ui import ApprovalDraftVoider

    coordinator = TurnCoordinator(
        turns,
        approvals,
        behavior,
        recontact=recontact,
        feature_recontact_enabled=feature_recontact_enabled,
        approval_ui=ApprovalDraftVoider(notifier, vips=vips),
        runtime_timers=runtime_timers_store,
        gray_zone=gray_zone,
        sandbox=sandbox,
    )
    owner_marks = SqlOwnerMarkStore(sf)
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,
        traces=traces,
        turns=turns,
        owner_telegram_id=settings.owner_telegram_id,
        delivery_mode=settings.global_mode,
        feature_advanced_behavior=feature_advanced_behavior,
        vip_store=vips,
        fp_marks=owner_marks,
        sandbox=sandbox,
        staging=staging,
        history=history,
        trust_budget=(
            trust_budget_service if settings.feature_trust_budget else None
        ),
        feature_quality_feedback_enabled=settings.feature_quality_feedback_enabled,
        # Fila 4: owner-resolution half of the outcome ledger (flag-gated).
        outcome=(
            outcome_log if settings.feature_autonomy_quality_enabled else None
        ),
        feature_autonomy_readiness_enabled=settings.feature_autonomy_readiness_enabled,
        gray_zone=gray_zone,
        # Draft DM "Autonomía" section only when the panel/activation feature is on.
        autonomy_readiness=(
            autonomy_readiness
            if settings.feature_autonomy_recommendation_enabled
            else None
        ),
        # False-positive resume: marking an escalation as FP continues the flow
        # with a draft DM (AGENTS §4.21). Trace reading reuses the injected
        # trace store (SqlTraceStore implements TraceReader).
        feature_escalation_fp_draft_enabled=(
            settings.feature_escalation_fp_draft_enabled
        ),
        # §4.26 (2026-12-09): con el carril de cierre vivo, TODO borrador
        # ofrece "Cerrar sin responder" (solo reacción).
        feature_silent_close_enabled=settings.feature_silent_close_enabled,
    )

    catalog = get_persona_catalog()
    voz = catalog["voz_configurada"]

    # Item 2 — live persona catalog (hot-reload): the owner-admin service is
    # always wired; its runtime read (get_current_persona) is flag-gated, so
    # with the flag off the provider falls back to the static catalog and the
    # pipeline behaves exactly as before.
    persona_version_repo = PersonaVersionRepo(sf)
    daily_message_limit_repo = SqlDailyMessageLimitStore(sf)
    atencion_cycles = SqlAtencionCycleStore(sf)
    persona_admin_service = PersonaAdminService(
        payload_store=persona_version_repo,
        feature_persona_admin_enabled=settings.feature_persona_admin_enabled,
        owner_telegram_id=settings.owner_telegram_id,
        clock=clock.now,
        # hardener/persona-reglas ítem 3 (C2): plain-text → item draft for the
        # panel (no flag; deterministic fallback when the LLM fails/times out).
        rule_drafter=PersonaRuleDrafter(llm=provider),
    )
    persona_catalog_provider = PersonaCatalogProvider(
        persona_admin_service=persona_admin_service,
    )
    persona_admin_service.set_on_change(persona_catalog_provider.invalidate)
    # FEATURE_PERSONA_SEMANTIC_SHADOW (SHADOW — only measures, never changes the
    # prompt): off → no shadow object at all (Director hook is a no-op).
    persona_semantic_shadow = (
        PersonaSemanticShadow(embedding_svc, persona_catalog_provider)
        if settings.feature_persona_semantic_shadow
        else None
    )

    # FEATURE_GRAY_ZONE_PROPOSAL_ENABLED: system-generated RULE proposal for
    # gray-zone consults. Built whenever the gray-zone feature is on; the
    # orchestrator gates the actual generation on its own flag + service
    # injection (fail-open → current owner-writes-rule behavior).
    feature_gray_zone_proposal_enabled = (
        settings.feature_gray_zone_proposal_enabled
    )
    gray_zone_proposal: GrayZoneProposalService | None = None
    if feature_gray_zone_enabled and feature_gray_zone_proposal_enabled:
        gray_zone_proposal = GrayZoneProposalService(
            llm=provider,
            policies_reader=policies_repo,
            gold_reader=examples_repo,
            persona_facts=catalog["persona_facts"],
            voice_patterns=catalog["voice_patterns"],
            # Live, channel-scoped persona slices (panel edits apply). The
            # static VIP lists above are only the vip fallback on read failure.
            persona_catalog_provider=persona_catalog_provider,
        )

    # Ephemeral events (eventos temporales): owner-injected time-bounded context.
    # The augmenter is ALWAYS active (independent + additive, never overwrites
    # knowledge.profile); when sandbox is enabled both run, sandbox first.
    ephemeral_event_repo = EphemeralEventRepo(sf)
    ephemeral_event_service = EphemeralEventService(
        store=ephemeral_event_repo,
        owner_telegram_id=settings.owner_telegram_id,
        clock=clock.now,
    )
    ephemeral_augmenter = EphemeralKnowledgeAugmenter(ephemeral_event_repo, clock.now)
    if sandbox_augmenter is not None:
        knowledge_augmenter = CompositeKnowledgeAugmenter(
            [sandbox_augmenter, ephemeral_augmenter]
        )
    else:
        knowledge_augmenter = ephemeral_augmenter

    # F2 Item 3: gate memory retrieval on the feature flag so the
    # ``feature_memory_enabled`` switch actually controls something.
    # Without this gate, the flag is a dead stub (see ROADMAP item 4.6).
    effective_memory_repo = (
        memories_repo if settings.feature_memory_enabled else None
    )
    if not settings.feature_memory_enabled:
        logger.info(
            "memory_feature_disabled",
            extra={"feature_memory_enabled": False},
        )
    # REQ-MEM-06: the context repo is injected only when the context flag is
    # on — flag OFF → ContextRetriever keeps deriving from history (byte-
    # identical to the pre-F2 behavior).
    effective_context_repo = (
        contexts_repo if settings.feature_context_enabled else None
    )
    if settings.feature_linked_accounts_enabled and effective_memory_repo is not None:
        effective_memory_repo = LinkedMemoryRepo(  # type: ignore[assignment]
            effective_memory_repo, linked_accounts
        )
    registry = build_default_registry(
        cognitive_history,
        memory_repo=effective_memory_repo,
        context_repo=effective_context_repo,
        policy_repo=policies_repo,
        examples_repo=examples_repo,
        profile_repo=profiles_repo
        if not settings.feature_linked_accounts_enabled
        else LinkedPrimaryFirstReader(
            profiles_repo, linked_accounts, method="get_by_vip_id"
        ),
        profile_synthesis_repo=vip_profile_repo
        if not settings.feature_linked_accounts_enabled
        else LinkedPrimaryFirstReader(
            vip_profile_repo, linked_accounts, method="get_by_vip"
        ),
        embedding_service=embedding_svc,
        persona_facts=catalog["persona_facts"],
        voice_patterns=catalog["voice_patterns"],
        static_policies=catalog["policies"],
        schedule=catalog["schedule"],
        clock=clock,
        persona_catalog_provider=persona_catalog_provider,
        persona_facts_max=settings.persona_facts_max_per_turn,
        operacion_max=settings.persona_operacion_max_per_turn,
        feature_topic_match_enabled=settings.feature_doctrine_topic_match_enabled,
    )
    # Single TurnClassifier instance (Director pure-greeting cut + orchestrator shadow).
    classifier = TurnClassifier(confidence_min=settings.classifier_confidence_min)
    pure_greeting_cut = make_pure_greeting_cut(classifier)
    checkin_cut = make_checkin_cut(classifier)

    # H6: IA-only pre-pipeline TemplateGate; pure saludo is post-Analyst cut.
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
    # Small rotating pool (español). Director picks with saludo_rng;
    # keep entries short/phatic-only — this path can auto-send without AMS.
    saludo_response_pool = [
        "Holis 😁",
        "Holaa",
        "Hey",
        "Holis",
        "Hola 😊",
        "Qué tal",
    ]
    # Check-in phatic lane: light context (mood / recent_trend / 1 safe fact).
    # Fail-soft — any miss/error → empty PhaticLightContext (plain pool RNG).
    class _PhaticContextAdapter:
        async def get(self, turn):  # type: ignore[no-untyped-def]
            mood_low = None
            recent_trend = None
            safe_fact = None
            try:
                vip_id = getattr(turn, "vip_id", None)
                if vip_id is None:
                    return PhaticLightContext()
                if vip_mood_state_repo is not None:
                    try:
                        mood_row = await vip_mood_state_repo.get_by_vip(vip_id)
                    except Exception:
                        mood_row = None
                    if mood_row is not None:
                        warm = float(
                            getattr(mood_row, "axis_warm_distant", 0.0) or 0.0
                        )
                        energy = float(
                            getattr(mood_row, "axis_energy", 0.0) or 0.0
                        )
                        mood_low = bool(warm < -0.25 or energy < -0.25)
                if vip_profile_repo is not None:
                    try:
                        prof = await vip_profile_repo.get_by_vip(vip_id)
                    except Exception:
                        prof = None
                    if prof is not None:
                        sensitive = {
                            str(s).strip().lower()
                            for s in (getattr(prof, "sensitivities", None) or [])
                            if s is not None and str(s).strip()
                        }
                        trend = getattr(prof, "recent_trend", None) or {}
                        if isinstance(trend, dict) and trend:
                            # Pick a short non-sensitive stringish value as hint.
                            for key, val in trend.items():
                                label = str(key).strip().lower()
                                if label in sensitive:
                                    continue
                                text = (
                                    val
                                    if isinstance(val, str)
                                    else (
                                        val.get("label")
                                        if isinstance(val, dict)
                                        else str(val)
                                    )
                                )
                                text_s = str(text or "").strip()
                                if text_s and len(text_s) <= 40:
                                    recent_trend = text_s
                                    break
                        traits = getattr(prof, "stable_traits", None) or {}
                        if isinstance(traits, dict) and traits:
                            for key, val in traits.items():
                                label = str(key).strip().lower()
                                if label in sensitive:
                                    continue
                                if any(
                                    bad in label
                                    for bad in (
                                        "salud",
                                        "dinero",
                                        "ex",
                                        "familia",
                                        "trauma",
                                        "documento",
                                        "direccion",
                                        "dirección",
                                    )
                                ):
                                    continue
                                text = (
                                    val
                                    if isinstance(val, str)
                                    else (
                                        val.get("label") or val.get("value")
                                        if isinstance(val, dict)
                                        else None
                                    )
                                )
                                text_s = str(text or "").strip()
                                if text_s and 2 <= len(text_s) <= 40:
                                    safe_fact = text_s
                                    break
            except Exception:
                return PhaticLightContext()
            return PhaticLightContext(
                mood_low=mood_low,
                recent_trend=recent_trend,
                safe_memory_fact=safe_fact,
            )

    phatic_context_provider = _PhaticContextAdapter()

    template_gate = TemplateGate(rules=[deteccion_ia])
    director = CognitiveDirector(
        analyst=Analyst(provider),
        planner=Planner(),
        registry=registry,
        context_builder=ContextBuilder(),
        generator=Generator(provider),
        evaluator=Evaluator(provider),
        decider=decider,
        trace=traces,
        persona=str(voz["persona"]),
        style_rules=list(voz["reglas_estilo"]),
        # Same history port as registry — Analyst window is chat-scoped (R1),
        # widened to the person's linked accounts only when the owner linked them.
        history=cognitive_history,
        analyst_history_limit=ANALYST_HISTORY_LIMIT,
        # TurnStatusSink protocol: object with .transition(...).
        # Must inject the coordinator itself, not the unbound method.
        status_sink=coordinator,
        # H4: prior intents + pure guard for pregunta_repetida early-exit.
        # DECISION DE PRODUCTO (2026-08-05): la escalación por preguntas
        # repetidas está DESACTIVADA — el bot responde siempre por el flujo
        # normal; el guard queda sin conexión (None) para reactivarlo basta
        # reponer RepetitionGuard(threshold=3).
        recent_intents=traces,
        repetition_guard=None,
        template_gate=template_gate,
        pure_greeting_cut=pure_greeting_cut,
        saludo_response_pool=saludo_response_pool,
        # Real plantilla_saludo auto-delivery kill-switch (not phatic shadow).
        phatic_auto_send=settings.feature_phatic_auto_send,
        checkin_cut=checkin_cut,
        phatic_context_provider=phatic_context_provider,
        # Supervised naturalness redraft min (Director pre-Decider; not send gate).
        naturalness_min=float(DEFAULT_SUPERVISED_THRESHOLDS["naturalness_min"]),
        knowledge_augmenter=knowledge_augmenter,
        persona_catalog_provider=persona_catalog_provider,
        # Option A: OR needs_profile when VIP has non-empty owner notes.
        force_profile_when_notes=settings.feature_force_profile_when_notes,
        profiles_repo=profiles_repo,
        feature_persona_operacion_enabled=settings.feature_persona_operacion_enabled,
        always_include_schedule_context=(
            settings.feature_always_schedule_context_enabled
        ),
        persona_semantic_shadow=persona_semantic_shadow,
        # AGENTS §4.26: deterministic closing gate (farewell / bare ack).
        feature_silent_close_enabled=feature_silent_close_enabled,
        silent_close_max_words=settings.silent_close_max_words,
        # 2026-12-05: a burst of only emojis always closes (no coherent text).
        feature_emoji_only_silent_close_enabled=(
            settings.feature_emoji_only_silent_close_enabled
        ),
        # 2026-12-09: a burst of only stickers (or stickers + emojis) always
        # closes — the model cannot see what a sticker depicts.
        feature_sticker_only_silent_close_enabled=(
            settings.feature_sticker_only_silent_close_enabled
        ),
    )

    learning = LearningService(traces)

    # F5 Pool 3 (F5-04): post-turn incremental extraction — built ALWAYS
    # (pattern Pool 2), injected into the orchestrator only when the flag is
    # ON. Flag OFF → memory_extraction=None → _maybe_post_turn no-op (A8).
    from diana.application.memory_extraction_service import MemoryExtractionService

    memory_extraction = MemoryExtractionService(
        feature_memory_enabled=settings.feature_memory_enabled,
        llm=provider,
        embedder=embedding_svc,
        history=history,
        turns=turns,
        memories=memories_repo,
        vips=vips,
        notifier=notifier,
        dedup_threshold=settings.backfill_dedup_threshold,
    )
    # REQ-MEM-06: post-turn interpreted-context writer — built ALWAYS (same
    # pattern), injected into the orchestrator only when the context flag is
    # ON. Flag OFF → context_store=None → post-turn hook no-op (A8).
    from diana.application.context_store_service import ContextStoreService

    context_store = ContextStoreService(
        feature_context_enabled=settings.feature_context_enabled,
        embedder=embedding_svc,
        history=history,
        contexts=contexts_repo,
        turns=turns,
        ttl_hours=settings.context_ttl_hours,
    )
    # Evo-Agente Fase 0: build the detector ALWAYS (pure constants); flag OFF
    # → emotional_detector=None → the orchestrator hook is a no-op (A8).
    detector = EmotionalSignalDetector()
    # Evo-Agente Fase 2/3: mood engine built ALWAYS (A8); classifier built above
    # and reused for Director pure-greeting cut + orchestrator injection.
    mood = MoodEngine(
        return_rate=settings.mood_return_rate,
        signal_weight=settings.mood_signal_weight,
        axis_weights=settings.mood_axis_weights,
        noise=settings.mood_noise,
    )
    # Evo-Agente Fase 1 (A8): build the synthesis trigger + service ONLY when
    # the flag is on — flag OFF → both None → orchestrator hook and job no-op
    # (byte-identical to Fase 0). The staging repo is built here when the
    # synthesis flag is on but no staging/gray-zone feature created it (the
    # Fase 1 corrections source needs it).
    profile_synthesis_trigger: ProfileSynthesisTriggerService | None = None
    profile_synthesis_service: ProfileSynthesisService | None = None
    if settings.feature_profile_synthesis_enabled:
        # S9: trigger condition (d) — the emotional signal — requires the
        # emotional DETECTOR to be on. With it OFF the synthesis trigger still
        # evaluates volume / strong-signal / session_close, but the immediate
        # emotional path is inert. Logged (not silently coupled) so a shadow
        # run with the detector off is a documented partial trigger.
        if not settings.feature_emotional_detector_enabled:
            logger.info(
                "profile_synthesis_emotional_signal_source_unavailable",
                extra={
                    "reason": "feature_emotional_detector_enabled is False",
                    "effect": "condition (d) never fires; volume/strong-signal/"
                    "session_close still trigger",
                },
            )
        if staging_repo is None:
            staging_repo = StagingCandidateRepo(sf)
        profile_synthesis_service = ProfileSynthesisService(
            llm=provider,
            profile_store=vip_profile_repo,
            memories=memories_repo,
            corrections=staging_repo,
            confidence_min=settings.profile_synthesis_confidence_min,
        )
        profile_synthesis_trigger = ProfileSynthesisTriggerService(
            profile_reader=vip_profile_repo,
            activity=turns,
            volume_threshold=settings.profile_synthesis_volume_threshold,
            inactivity_minutes=settings.profile_synthesis_inactivity_minutes,
            # Fila 4 C4: durable queue (migration 031) — pending resynthesis
            # survives restarts. Enabled whenever synthesis itself is on.
            queue=SqlProfileSynthesisQueueRepo(sf),
        )
    orchestrator = TurnOrchestrator(
        coordinator=coordinator,
        director=director,
        admin=admin,
        learning=learning,
        history=history,
        horario=horario_atencion,
        gray_zone=gray_zone,
        feature_gray_zone_enabled=feature_gray_zone_enabled,
        feature_gray_zone_proposal_enabled=feature_gray_zone_proposal_enabled,
        gray_zone_proposal=gray_zone_proposal,
        feature_general_mode_enabled=feature_general_mode_enabled,
        behavior=behavior,
        autonomous_mode=ams,
        vip_store=vips,
        traces=traces,
        delivery_mode=settings.global_mode,
        feature_advanced_behavior=feature_advanced_behavior,
        feature_phatic_auto_send=settings.feature_phatic_auto_send,
        feature_sandbox_auto_send=settings.feature_sandbox_auto_send,
        sandbox=sandbox,
        delay_policy=policy,
        runtime_timers=runtime_timers_store,
        clock=clock,
        daily_message_limit_store=daily_message_limit_repo,
        turns=turns,
        persona_catalog_provider=persona_catalog_provider,
        trace_reader=traces,
        atencion_cycles=atencion_cycles,
        memory_extraction=(
            memory_extraction if settings.feature_memory_enabled else None
        ),
        context_store=(
            context_store if settings.feature_context_enabled else None
        ),
        emotional_detector=(
            detector if settings.feature_emotional_detector_enabled else None
        ),
        emotional_signal_log=emotional_signal_repo,
        profile_synthesis_trigger=(
            profile_synthesis_trigger
            if settings.feature_profile_synthesis_enabled
            else None
        ),
        turn_classifier=(
            classifier if settings.feature_phatic_autonomy else None
        ),
        turn_category_log=turn_category_log_repo,
        mood_engine=(mood if settings.feature_mood_engine else None),
        vip_mood_state=vip_mood_state_repo,
        trust_budget=(
            trust_budget_service if settings.feature_trust_budget else None
        ),
        # Fila 4: post-turn outcome hook + C3 reaction hook (flag-gated; None
        # → both hooks no-op, byte-identical) + the readiness kill for the
        # shadow trust increment (readiness ON → outcome-driven trust only).
        outcome_log=(
            outcome_log if settings.feature_autonomy_quality_enabled else None
        ),
        feature_autonomy_readiness_enabled=settings.feature_autonomy_readiness_enabled,
    )

    # Evo-Agente Fase 5 (review round 1, S1): surface the inert combo — the
    # trust-budget hook consumes ``turn_category_log`` rows that ONLY the phatic
    # classifier produces (``feature_phatic_autonomy``). With the classifier OFF
    # the whole trust mechanics can never fire; a silent build plus a
    # ``trust_budget_thresholds_loaded`` log would be a false impression.
    if settings.feature_trust_budget and not settings.feature_phatic_autonomy:
        logger.warning(
            "trust_budget_inert",
            extra={
                "reason": (
                    "feature_trust_budget on but feature_phatic_autonomy off — "
                    "the trust hook never receives a classification; mechanics inert"
                )
            },
        )

    # REQ-MEM-07: supervised-approved turns must run the SAME post-turn
    # learning + memory extraction as the autonomous path. AdminService is
    # built BEFORE the orchestrator (line ~503), so the hook is injected via a
    # setter now that the orchestrator exists. ``_maybe_post_turn`` is wired
    # unconditionally — it internally skips sandbox, runs the learning hook and
    # no-ops the memory extraction when the flag is OFF (memory_extraction=None,
    # A8), matching the autonomous-path behaviour byte-for-byte.
    admin.set_post_turn_hook(orchestrator._maybe_post_turn)
    admin.set_director(director)
    # FP resume → consult_doctrine opens gray zone with the same optional RULE
    # proposal the orchestrator uses (FEATURE_GRAY_ZONE_PROPOSAL_ENABLED).
    admin.set_gray_zone_proposal(
        gray_zone_proposal,
        enabled=feature_gray_zone_proposal_enabled,
    )

    # Forbidden keywords loaded at boot (async load deferred to startup helper;
    # the list object was created above so the H1 scorer sees live updates).
    sessions = CorrectSessionStore()
    # Free-text doctrine sessions (dr: flow) — shared between the doctrine
    # router (opens the session) and the admin router (captures the text).
    doctrine_sessions = DoctrineSessionStore()

    # Doctrine router — only wired when gray zone feature is enabled.
    doctrine_router = (
        build_doctrine_router(
            gray_zone=gray_zone,
            coordinator=coordinator,
            owner_telegram_id=settings.owner_telegram_id,
            admin=admin,
            doctrine_sessions=doctrine_sessions,
        )
        if gray_zone is not None
        else None
    )

    # F3 promo (non-VIP) — always construct; feature flag gates execute/match path.
    feature_promo_enabled = settings.feature_promo_enabled
    promo = PromoService(
        feature_promo_enabled=feature_promo_enabled,
        triggers=PromoTriggerRepo(sf),
        executions=PromoExecutionRepo(sf),
        config=config_store,
        behavior=behavior,
        turns=turns,
        clock=clock,
        delivery_mode=settings.global_mode,
        feature_general_mode_enabled=feature_general_mode_enabled,
        history=history,
    )

    # F3 Pool 3 — calibration / metrics / admin dashboard (glue only).
    # calibrate_thresholds is flag-gated inside CalibrationService; detect_drift
    # remains readable so MetricsAggregationService can score style_drift.
    feature_calibration_enabled = settings.feature_calibration_enabled
    cal_data = SqlCalibrationDataSource(sf)
    learning_metrics = SqlLearningMetricsRepo(sf)
    metrics_data = SqlMetricsDataSource(sf)
    calibration = CalibrationService(
        feature_calibration_enabled=feature_calibration_enabled,
        traces=cal_data,
        config=config_store,
        embeddings=embedding_svc,
        drift_texts=cal_data,
        notifier=notifier if feature_calibration_enabled else None,
        runtime=runtime_thresholds,
    )
    metrics = MetricsAggregationService(
        traces=metrics_data,
        sides=metrics_data,
        store=learning_metrics,
        drift=calibration,
        fp_marks=owner_marks,
    )
    admin_metrics = AdminMetricsService(store=learning_metrics)
    # Modo sombra — consulta de la dueña (read-only): resumen, confianza por
    # VIP vs. umbral y borradores que habría enviado. Built ALWAYS (the menu
    # renders "no hay datos" when the shadow tables are empty).
    shadow_admin = AdminShadowService(
        turn_categories=turn_category_log_repo,
        trust_budget=vip_trust_budget_repo,
        vips=vips,
        decider=shadow_decider,
        autonomous_master_on=general_autonomy.is_active,
        thresholds=ShadowThresholds(
            trust_min=settings.trust_budget_threshold,
            classifier_confidence_min=settings.classifier_confidence_min,
        ),
    )
    profile_admin = ProfileAdminService(
        profiles=profiles_repo,
        vips=vips,
        owner_telegram_id=settings.owner_telegram_id,
        # F5 Pool 4 (F5-06): semantic memory section of the ficha — only
        # wired with the flag ON (flag OFF → None → no query, byte-identical).
        memories=(memories_repo if settings.feature_memory_enabled else None),
        # Evo-Agente Fase 5 (EA-06): 🔐 Confianza section of the ficha — only
        # wired with the flag ON (flag OFF → None → no query, byte-identical).
        trust_budget=(
            trust_budget_service if settings.feature_trust_budget else None
        ),
        # Evo-Agente Fase 5 (EA-06): 📚 Historial de versiones section of the
        # ficha — only wired with the synthesis flag ON (flag OFF → None → no
        # query, byte-identical).
        profile_history=(
            vip_profile_history_repo
            if settings.feature_profile_synthesis_enabled
            else None
        ),
        # SPEC-EA-07: severity distribution of the VIP's corrections — only
        # wired with quality ON (the turn_outcome_log ledger exists then);
        # flag OFF → None → no query, byte-identical ficha.
        severity_counts=(
            turn_outcome_repo if settings.feature_autonomy_quality_enabled else None
        ),
    )

    # VIP DM history seed (Telethon personal session) — optional until env is set.
    # Arranque de conversación de un VIP nuevo: toma los mensajes que quedaron
    # sin responder del historial importado y los lleva a la cola de aprobación
    # de la dueña (nunca se envía solo).
    vip_opening = VipOpeningService(
        runner=orchestrator,
        history=history,
        vips=vips,
        connections=bc_store,
        coordinator=coordinator,
        max_messages=settings.vip_opening_max_messages,
    )
    history_seed = _build_vip_history_seed(
        settings,
        history=history,
        notifier=notifier,
        image_vision=image_vision,
        video_vision=video_vision,
        opening=vip_opening,
    )

    # F5 Pool 2: backfill queue + scheduler (one window per cycle, interval-gated).
    # The service wires the chat↔vip binding (vips), the semantic dedup reader
    # and profile-presence (memories_repo) that Pool 1 left optional; the queue
    # is built ALWAYS but gated by the flag (enqueue no-op + routers get None
    # when OFF → hidden button, inert actions).
    from diana.application.memory_backfill_service import MemoryBackfillService
    from diana.application.memory_approval_service import MemoryApprovalService
    from diana.infrastructure.db.repositories.backfill_queue import (
        SqlBackfillQueueRepo,
    )

    backfill_service = MemoryBackfillService(
        feature_memory_enabled=settings.feature_memory_enabled,
        history=history,
        llm=provider,
        memories=memories_repo,
        embedder=embedding_svc,
        notifier=notifier,
        vips=vips,
        dedup=memories_repo,
        profile_presence=memories_repo,
        dedup_threshold=settings.backfill_dedup_threshold,
        clock=clock.now,
    )
    backfill_wake = asyncio.Event()
    backfill_queue = MemoryBackfillQueue(
        enabled=settings.feature_memory_enabled,
        store=SqlBackfillQueueRepo(sf),
        backfill=backfill_service,
        vips=vips,
        history=history,
        memories=memories_repo,
        notifier=notifier,
        window_size=200,
        max_attempts=3,
        wake=backfill_wake,
        clock=clock.now,
    )

    # Scheduled re-import of pre-existing history for existing VIPs (seed fix
    # backfill): one VIP per history_reimport_interval_sec, rotation persisted
    # in system_config. Built only when the flag is ON, Telethon is configured
    # AND the memory backfill is enabled (it re-enqueues backfill jobs).
    history_reimport = None
    if (
        settings.feature_history_reimport_enabled
        and history_seed is not None
        and history_seed.enabled
        and backfill_queue is not None
        and settings.feature_memory_enabled
    ):
        from diana.application.history_reimport import HistoryReimportService
        from diana.infrastructure.db.repositories.reimport_cursor import (
            SqlReimportCursorStore,
        )

        history_reimport = HistoryReimportService(
            vips=vips,
            seed=history_seed,
            backfill=backfill_queue,
            cursor=SqlReimportCursorStore(sf),
            notifier=notifier,
        )
        logger.info("history_reimport_enabled")

    # F5 Pool 4 (F5-05): owner approval of pending_owner facts — built
    # ALWAYS (pattern Pool 2), gated at the dispatcher (flag OFF → None →
    # inert router, byte-identical). vips enriches the DM list with names.
    memory_approval = MemoryApprovalService(
        memories=memories_repo,
        vips=vips,
        owner_telegram_id=settings.owner_telegram_id,
    )

    from diana.application.draft_variants import DraftVariantService

    draft_variants = DraftVariantService(
        approvals=approvals,
        turns=turns,
        director=director,
        notifier=notifier,
        owner_telegram_id=settings.owner_telegram_id,
        history=history,
        vips=vips,
        feature_quality_feedback_enabled=settings.feature_quality_feedback_enabled,
        feature_silent_close_enabled=settings.feature_silent_close_enabled,
        audio_transcription=audio_transcription,
        media_downloader=media_downloader,
        max_audio_bytes=settings.audio_max_bytes,
    )

    horario_apertura: Any | None = None
    if settings.feature_business_hours_enabled:
        from diana.application.horario_apertura_service import (
            HorarioAperturaService,
        )
        from diana.telegram.middlewares.forbidden import match_forbidden_keywords

        horario_apertura = HorarioAperturaService(
            horario=horario_atencion,
            runner=orchestrator,
            history=history,
            vips=vips,
            connections=bc_store,
            coordinator=coordinator,
            turns=turns,
            # Mismo criterio que la escalación determinística: una ráfaga con
            # palabra prohibida NO se contesta por el pipeline normal.
            matcher_prohibidas=lambda texto: match_forbidden_keywords(
                texto, forbidden_keywords
            ),
        )

    wiring = build_dispatcher(
        orchestrator=orchestrator,
        admin=admin,
        coordinator=coordinator,
        escalations=escalations,
        notifier=notifier,
        behavior=behavior,
        vips=vips,
        owner_telegram_id=settings.owner_telegram_id,
        forbidden_keywords=forbidden_keywords,
        correct_sessions=sessions,
        doctrine_router=doctrine_router,
        doctrine_sessions=doctrine_sessions,
        gray_zone=gray_zone,
        staging=staging,
        admin_trace=admin_trace,
        admin_metrics=admin_metrics,
        shadow_admin=shadow_admin,
        autonomy_readiness=autonomy_readiness,
        feature_autonomy_recommendation_enabled=settings.feature_autonomy_recommendation_enabled,
        llm_config_store=config_store,
        llm_default_model=settings.llm_model,
        llm_default_base_url=settings.llm_base_url,
        profile_admin=profile_admin,
        persona_admin=persona_admin_service,
        feature_persona_admin_enabled=settings.feature_persona_admin_enabled,
        ephemeral_event_service=ephemeral_event_service,
        promo=promo,
        feature_promo_enabled=feature_promo_enabled,
        feature_general_mode_enabled=feature_general_mode_enabled,
        sandbox=sandbox,
        training_mode=config_store,
        config_store=config_store,
        # Horario de atencion (AGENTS §4.27): lee system_config con cache corta.
        horario=horario_atencion,
        feature_business_hours_enabled=settings.feature_business_hours_enabled,
        general_autonomy=general_autonomy,
        atencion_cycles=atencion_cycles,
        rate_limit_max_events=settings.rate_limit_max_events,
        rate_limit_window_s=settings.rate_limit_window_s,
        dedup_ttl_s=settings.dedup_ttl_s,
        bc_store=bc_store,
        history_seed=history_seed,
        draft_variants=draft_variants,
        history=history,
        backfill_queue=(
            backfill_queue if settings.feature_memory_enabled else None
        ),
        memory_approval=(
            memory_approval if settings.feature_memory_enabled else None
        ),
        link=(link_coordinator if settings.feature_link_enabled else None),
        link_chat_id=settings.link_chat_id,
        feature_link_enabled=settings.feature_link_enabled,
        vip_link=vip_link_service,
        image_vision=image_vision,
        video_vision=video_vision,
        audio_transcription=audio_transcription,
        audio_max_bytes=settings.audio_max_bytes,
        media_downloader=media_downloader,
        # False-positive resume: the forbidden/J.4 short-circuit remembers the
        # VIP message so the owner's triage can generate a draft for it.
        feature_escalation_fp_draft_enabled=(
            settings.feature_escalation_fp_draft_enabled
        ),
    )

    return AppContainer(
        settings=settings,
        engine=eng,
        session_factory=sf,
        bot=bot_inst,
        dispatcher=wiring.dispatcher,
        orchestrator=orchestrator,
        admin=admin,
        behavior=behavior,
        coordinator=coordinator,
        vips=vips,
        deliveries=deliveries,
        approvals=approvals,
        notifier=notifier,
        correct_sessions=sessions,
        forbidden_keywords=forbidden_keywords,
        clock=clock,
        wiring=wiring,
        gray_zone=gray_zone,
        sandbox=sandbox,
        admin_trace=admin_trace,
        trace_store=traces,
        recontact=recontact,
        promo=promo,
        calibration=calibration,
        metrics=metrics,
        metrics_data=metrics_data,
        admin_metrics=admin_metrics,
        shadow_admin=shadow_admin,
        profile_admin=profile_admin,
        runtime_thresholds=runtime_thresholds,
        outcome_log=outcome_log,
        autonomy_readiness=autonomy_readiness,
        general_autonomy=general_autonomy,
        turn_outcome_repo=turn_outcome_repo,
        history=history,
        persona_admin=persona_admin_service,
        turns=turns,
        runtime_timers=runtime_timers_store,
        business_connections=bc_store,
        horario_atencion=horario_atencion,
        horario_apertura=horario_apertura,
        ephemeral_event_service=ephemeral_event_service,
        backfill_queue=backfill_queue,
        backfill_wake=backfill_wake,
        history_reimport=history_reimport,
        contexts_repo=contexts_repo,
        emotional_detector=(
            detector if settings.feature_emotional_detector_enabled else None
        ),
        profile_synthesis_trigger=profile_synthesis_trigger,
        profile_synthesis_service=profile_synthesis_service,
        vip_profile_history_repo=vip_profile_history_repo,
        turn_category_log_repo=turn_category_log_repo,
        emotional_signal_log_repo=emotional_signal_repo,
        turn_classifier=(
            classifier if settings.feature_phatic_autonomy else None
        ),
        mood_engine=(mood if settings.feature_mood_engine else None),
        vip_mood_state_repo=vip_mood_state_repo,
        trust_budget=trust_budget_service,
        trust_budget_wired=settings.feature_trust_budget,
        vip_trust_budget_repo=vip_trust_budget_repo,
        link_coordinator=link_coordinator,
        embedding_svc=embedding_svc,
        policies_repo=policies_repo,
        vision_health=vision_health,
    )


async def load_forbidden_keywords(app: AppContainer) -> list[str]:
    """Load keywords from system_config into the container (boot-time).

    Strips H6 TemplateGate-owned annex phrases (e.g. legacy seed ``eres un bot``)
    so they never silent-escalate as palabra_prohibida.
    """
    from diana.telegram.middlewares.forbidden import sanitize_forbidden_keywords

    store = SqlSystemConfigStore(app.session_factory)
    kws = sanitize_forbidden_keywords(await store.get_forbidden_keywords())
    app.forbidden_keywords.clear()
    app.forbidden_keywords.extend(kws)
    # Explicit setter — no Dispatcher graph walk.
    app.wiring.forbidden_middleware.set_keywords(kws)
    logger.info("forbidden_keywords_loaded", extra={"count": len(kws)})
    return kws



async def load_runtime_thresholds(app: AppContainer) -> None:
    """Hydrate RuntimeThresholds + emotional detector thresholds at boot (R2 residual).

    Calibration writes DB + live holder; boot must re-read DB so mins survive restart.
    Missing keys leave pure DEFAULT_* / safety from RuntimeThresholds defaults.

    The emotional detector override is independent of the RuntimeThresholds
    holder: it is applied whenever ``app.emotional_detector`` is wired (manual
    override only, never auto-calibrated) and runs LAST (plan Task 4 "al
    final"). The holder-None path keeps its pre-item no-op semantics for the
    holder queries (no I/O there); only the detector override does its own
    single read on the wired path.
    """
    store = SqlSystemConfigStore(app.session_factory)

    holder = app.runtime_thresholds
    if holder is not None:
        auto = await store.get_autonomous_thresholds()
        if auto:
            holder.replace_autonomous(auto)
        supervised = await store.get_supervised_thresholds()
        if isinstance(supervised, dict) and "safety_min" in supervised:
            try:
                holder.replace_safety(float(supervised["safety_min"]))
            except (TypeError, ValueError):
                pass
        eval_th = await store.get_eval_thresholds()
        if isinstance(eval_th, dict) and "safety" in eval_th:
            try:
                holder.replace_safety(float(eval_th["safety"]))
            except (TypeError, ValueError):
                pass
        logger.info(
            "runtime_thresholds_loaded",
            extra={
                "autonomous": dict(holder.autonomous),
                "safety": holder.safety,
            },
        )

    # Evo-Agente Fase 0: manual override of the detector thresholds from
    # system_config key ``emotional_detector`` — at the END of the method
    # (plan Task 4). Detector None (flag off) → no-op WITHOUT any DB I/O on
    # the non-wired path. A transient DB error must not break boot — read is
    # best-effort.
    detector = getattr(app, "emotional_detector", None)
    if detector is not None:
        try:
            cfg = await store.get("emotional_detector")
        except Exception:
            logger.exception("emotional_detector_thresholds_read_failed")
            cfg = None
        if isinstance(cfg, dict):
            detector.apply_overrides(cfg)
            logger.info(
                "emotional_detector_thresholds_loaded",
                extra={
                    "synthesis_threshold": detector.synthesis_threshold,
                    "escalate_threshold": detector.escalate_threshold,
                    "min_baseline_turns": detector.min_baseline_turns,
                },
            )

    # Evo-Agente Fase 1: manual override of the profile-synthesis thresholds
    # from system_config key ``profile_synthesis`` (same best-effort pattern as
    # the detector). Both wired (flag on) → apply; either None → no-op without
    # any DB I/O on the non-wired path. A transient DB error must not break
    # boot. Override is manual ONLY — never auto-calibrated.
    trigger = getattr(app, "profile_synthesis_trigger", None)
    service = getattr(app, "profile_synthesis_service", None)
    if trigger is not None and service is not None:
        try:
            cfg = await store.get("profile_synthesis")
        except Exception:
            logger.exception("profile_synthesis_thresholds_read_failed")
            cfg = None
        if isinstance(cfg, dict):
            trigger.apply_overrides(cfg)
            service.apply_overrides(cfg)
            logger.info(
                "profile_synthesis_thresholds_loaded",
                extra={
                    # Fix round nit: direct attribute access (both are wired
                    # and non-None here) instead of defensive getattr on
                    # private names.
                    "volume_threshold": trigger._volume_threshold,  # noqa: SLF001
                    "inactivity_minutes": trigger._inactivity_minutes,  # noqa: SLF001
                    "confidence_min": service._confidence_min,  # noqa: SLF001
                },
            )

    # Evo-Agente Fase 2: manual override of the classifier thresholds from
    # system_config key ``phatic_classifier`` (same best-effort pattern).
    # The classifier is always built but only WIRED (flag on) → override
    # applies only when the phatic hook is active. Never auto-calibrated.
    classifier = getattr(app, "turn_classifier", None)
    if classifier is not None:
        try:
            cfg = await store.get("phatic_classifier")
        except Exception:
            logger.exception("phatic_classifier_thresholds_read_failed")
            cfg = None
        if isinstance(cfg, dict):
            classifier.apply_overrides(cfg)
            logger.info(
                "phatic_classifier_thresholds_loaded",
                extra={"confidence_min": classifier._confidence_min},  # noqa: SLF001
            )
    else:
        # Review round 1 nit: a ``phatic_classifier`` config (if any) is not
        # applied when the feature is OFF — surface it so a misconfig is not
        # silently dropped (no DB read on the non-wired path).
        logger.info(
            "phatic_classifier_thresholds_skipped",
            extra={"reason": "turn_classifier not wired (feature_phatic_autonomy off)"},
        )

    # Evo-Agente Fase 3: manual override of the mood-engine thresholds from
    # system_config key ``mood_engine`` (same pattern). Never auto-calibrated.
    mood = getattr(app, "mood_engine", None)
    if mood is not None:
        try:
            cfg = await store.get("mood_engine")
        except Exception:
            logger.exception("mood_engine_thresholds_read_failed")
            cfg = None
        if isinstance(cfg, dict):
            mood.apply_overrides(cfg)
            logger.info(
                "mood_engine_thresholds_loaded",
                extra={
                    "return_rate": mood._return_rate,  # noqa: SLF001
                    "signal_weight": mood._signal_weight,  # noqa: SLF001
                    "noise": mood._noise,  # noqa: SLF001
                },
            )
    else:
        # Review round 1 nit: same skip visibility for the ``mood_engine`` key.
        logger.info(
            "mood_engine_thresholds_skipped",
            extra={"reason": "mood_engine not wired (feature_mood_engine off)"},
        )

    # Evo-Agente Fase 5: manual override of the trust-budget thresholds from
    # system_config key ``trust_budget`` (same best-effort pattern). The
    # service is built ALWAYS (AppContainer.trust_budget), but the overrides
    # only MEAN something when the classification source is wired: the hook
    # consumes the ``turn_category_log`` record that only ``_run_turn_classifier``
    # produces, and the classifier is gated by ``feature_phatic_autonomy``. When
    # it is OFF the whole trust mechanics is inert — logging ``_loaded`` would
    # be a false impression (review round 1, S1/S8). Override is manual ONLY —
    # never auto-calibrated.
    tb = getattr(app, "trust_budget", None)
    classifier_wired = getattr(app, "turn_classifier", None) is not None
    # Review round 2 nit: the container ALWAYS carries the service object, so
    # ``tb is not None`` cannot tell the flag. ``trust_budget_wired`` (mirror
    # of ``settings.feature_trust_budget``, set in build_app) is the
    # authoritative gate: with the flag OFF no consumer (admin/orchestrator/
    # profile_admin) holds the service, so neither the override nor a ``_loaded``
    # log may fire.
    trust_wired = bool(getattr(app, "trust_budget_wired", tb is not None))
    if tb is not None and classifier_wired and trust_wired:
        try:
            cfg = await store.get("trust_budget")
        except Exception:
            logger.exception("trust_budget_thresholds_read_failed")
            cfg = None
        if isinstance(cfg, dict):
            tb.apply_overrides(cfg)
            logger.info(
                "trust_budget_thresholds_loaded",
                extra={
                    "initial": tb._initial,  # noqa: SLF001
                    "increment": tb._increment,  # noqa: SLF001
                    "decrement": tb._decrement,  # noqa: SLF001
                    "threshold": tb._threshold,  # noqa: SLF001
                    "dispersion_high": tb._dispersion_high,  # noqa: SLF001
                },
            )
    elif tb is not None:
        if not trust_wired:
            reason = "trust_budget not wired (feature_trust_budget off)"
        else:
            reason = (
                "trust_budget wired but turn_classifier off "
                "(feature_phatic_autonomy off) — mechanics inert"
            )
        logger.info("trust_budget_thresholds_skipped", extra={"reason": reason})


async def load_general_autonomy(app: AppContainer) -> bool:
    """Hydrate the owner's general-autonomy switch at boot (AGENTS §4.28).

    Missing key → the environment value (fresh install). Unreadable value or
    DB error → OFF (fail-closed): no autonomous send until the owner re-enables
    it. Never blocks boot.
    """
    switch = getattr(app, "general_autonomy", None)
    if switch is None:
        return False
    active = await switch.load()
    logger.info(
        "general_autonomy_loaded",
        extra={
            "activo": active,
            "env_enabled": switch.env_enabled,
        },
    )
    return active


async def run_app_startup_recovery(app: AppContainer) -> Any:
    """Expire mid-flight deliveries; recover fresh ones; re-notify approvals.

    Also recovers zombie turns, re-materializes drafts from traces, and
    recovers active **delivery** runtime timers when the respective stores
    are available. VIP ``pre_delay`` timers are resumed later via
    ``run_app_pre_delay_recovery`` (after missed updates).
    """
    return await run_startup_recovery(
        deliveries=app.deliveries,
        approvals=app.approvals,
        notifier=app.notifier,
        clock=app.clock,
        stale_after=DEFAULT_STALE_AFTER,
        behavior=app.behavior,
        vips=app.vips,
        global_mode=app.settings.global_mode,
        turns=app.turns,
        traces=app.trace_store,
        timers=app.runtime_timers,
        promo=app.promo,
        feature_quality_feedback_enabled=app.settings.feature_quality_feedback_enabled,
        feature_silent_close_enabled=app.settings.feature_silent_close_enabled,
        history=app.history,
    )


async def run_app_pre_delay_recovery(app: AppContainer) -> int:
    """Resume VIP waiting_delay after missed-update recovery (D1)."""
    from diana.application.recovery_startup import resume_pre_delay_timers

    if app.runtime_timers is None or app.turns is None:
        return 0
    count = await resume_pre_delay_timers(
        timers=app.runtime_timers,
        turns=app.turns,
        orchestrator=app.orchestrator,
        clock=app.clock,
    )
    if count:
        try:
            await app.notifier.notify_info(
                f"Recuperacion: {count} espera(s) VIP reanudada(s) tras reinicio"
            )
        except Exception:
            logger.exception("pre_delay_recovery_notify_failed")
    return count


__all__ = [
    "AppContainer",
    "DEFAULT_PERSONA",
    "RandomDelayPolicy",
    "SystemClock",
    "TurnStoreStatusReader",
    "build_app",
    "load_forbidden_keywords",
    "load_runtime_thresholds",
    "run_app_pre_delay_recovery",
    "run_app_startup_recovery",
]
