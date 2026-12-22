"""Env-driven application settings. Secrets never live in the repository."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
    }
)


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables / .env file.

    Secrets use SecretStr so repr/model_dump do not leak tokens by default.
    Call ``.get_secret_value()`` only at I/O boundaries (Telegram, DB, HTTP).
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_bot_token: SecretStr
    owner_telegram_id: Annotated[int, Field(gt=0)]
    database_url: SecretStr  # must be postgresql+asyncpg://...
    deepseek_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://api.deepseek.com"
    # Boot-time default model; the owner can switch it at runtime via the
    # admin surface (ADM-03, system_config key "llm") without a restart.
    llm_model: str = "deepseek-v4-flash"
    # DeepSeek v4 "thinking" (chain-of-thought) for free-text drafts only.
    # Structured JSON nodes (Analyst/Evaluator) always keep thinking off.
    # Default on: better draft quality; raise max_tokens budget via provider.
    llm_thinking_enabled: bool = True
    # Reasoning effort for free-text thinking: "low" | "medium" | "high".
    # More effort = deeper chain-of-thought before the draft (better quality,
    # higher latency and token cost per draft).
    llm_thinking_effort: str = "medium"
    # Privacy: personal identifiers (emails, phones, payment cards, @handles,
    # URLs) are masked before any outbound LLM call and restored on the reply.
    # Default ON (privacy-first): masking is behavior-transparent because the
    # reply is unmasked before it reaches the VIP or is persisted. Disable only
    # for debugging — this is the one flag that defaults to safe.
    feature_pii_masking_enabled: bool = True
    # Image vision (FEATURE_IMAGE_VISION_ENABLED): local OCR privacy filter
    # first; only non-sensitive images are sent to Gemini for a short caption.
    # OFF (default) = today's behavior byte-for-byte (media tag without content).
    feature_image_vision_enabled: bool = False
    # Visión de video (FEATURE_VIDEO_VISION_ENABLED): primero se revisan unos
    # fotogramas en el servidor con el mismo filtro que las fotos; solo si
    # están limpios el video viaja a Gemini para que lo describa.
    # Apagada (default) = comportamiento anterior sin cambios.
    feature_video_vision_enabled: bool = False
    # Tope de fotogramas que se revisan localmente antes de enviar un video.
    # Se mira un fotograma por segundo: los videos cortos (el caso real) se
    # revisan completos; uno más largo reparte ese tope por todo el video.
    video_vision_max_frames: Annotated[int, Field(ge=1, le=120)] = 30
    # Peso a partir del cual el video no viaja entero: se describen sus cuadros
    # ya revisados localmente, en una sola llamada.
    video_vision_send_max_bytes: Annotated[int, Field(ge=1)] = 20 * 1024 * 1024
    # Cuadros que se envían como máximo en ese caso.
    video_vision_frames_sent: Annotated[int, Field(ge=1, le=60)] = 20
    gemini_api_key: SecretStr = SecretStr("")
    # Gemini vision model used to caption non-sensitive inbound photos.
    # gemini-2.5-flash is no longer available to new accounts (404 since
    # 2026-08); gemini-3.6-flash is Google's current flash vision model.
    gemini_vision_model: str = "gemini-3.6-flash"
    # Plazo por intento de descripción de una foto (el describer reintenta una
    # vez). 15 s dejaba ~1 de cada 4 fotos sin describir; el servicio responde
    # en 2-5 s cuando está sano.
    gemini_vision_timeout_s: Annotated[float, Field(gt=0)] = 30.0
    # Plazo para describir un video: subir el archivo y recorrerlo tarda más
    # que una foto.
    gemini_video_timeout_s: Annotated[float, Field(gt=0)] = 45.0
    # Transcripción de audio (notas de voz, audios y videos circulares).
    # OFF (default) = hoy sin transcripción (solo etiqueta de media).
    feature_audio_transcription_enabled: bool = False
    audio_transcription_backend: Literal["auto", "colab", "replicate"] = "auto"
    audio_transcription_language: str = "auto"
    audio_max_bytes: Annotated[int, Field(ge=1)] = 20 * 1024 * 1024
    audio_colab_url_file: str = "/home/ubuntu/whisper-colab/url.txt"
    audio_colab_api_key_file: str = "/home/ubuntu/whisper-colab/api_key"
    audio_colab_start_request_file: str = "/home/ubuntu/whisper-colab/start_request"
    audio_colab_state_file: str = "/home/ubuntu/whisper-colab/state"
    audio_colab_start_wait_s: Annotated[float, Field(gt=0)] = 210.0
    audio_colab_start_max_wait_s: Annotated[float, Field(gt=0)] = 480.0
    audio_colab_poll_interval_s: Annotated[float, Field(gt=0)] = 5.0
    audio_colab_down_grace_s: Annotated[float, Field(ge=0)] = 15.0
    audio_colab_health_timeout_s: Annotated[float, Field(gt=0)] = 3.0
    audio_colab_http_timeout_s: Annotated[float, Field(gt=0)] = 90.0
    replicate_api_token: SecretStr = SecretStr("")
    replicate_whisper_version: str = (
        "8099696689d249cf8b122d833c36ac3f75505c666a395ca40ef26f68e7d3d16e"
    )
    replicate_whisper_timeout_s: Annotated[float, Field(gt=0)] = 90.0
    global_mode: Literal["supervised", "autonomous", "fake_delivery"] = "supervised"
    delivery_max_send_attempts: Annotated[int, Field(ge=1, le=10)] = 3
    delivery_retry_backoff_seconds: Annotated[float, Field(gt=0)] = 0.05
    # Human-like pre-send wait (REQ-HUM-01/04). Seconds.
    # Defaults: supervised fixed 2 min (min=max), autonomous randomized 3–8 min.
    # The operating values are the ones written in the .env, not these.
    delivery_supervised_delay_min: Annotated[float, Field(gt=0)] = 120.0
    delivery_supervised_delay_max: Annotated[float, Field(gt=0)] = 120.0
    delivery_autonomous_delay_min: Annotated[float, Field(gt=0)] = 180.0
    delivery_autonomous_delay_max: Annotated[float, Field(gt=0)] = 480.0
    # Micro-delays for humanized delivery cadence (REQ-HUM-01/04).
    delivery_typing_per_char: Annotated[float, Field(gt=0)] = 0.125     # 8 chars/sec
    delivery_typing_min_seconds: Annotated[float, Field(gt=0)] = 2.0
    delivery_typing_max_seconds: Annotated[float, Field(gt=0)] = 15.0
    delivery_pre_read_delay_min: Annotated[float, Field(gt=0)] = 0.3
    delivery_pre_read_delay_max: Annotated[float, Field(gt=0)] = 1.0
    delivery_post_read_delay_min: Annotated[float, Field(gt=0)] = 1.5
    delivery_post_read_delay_max: Annotated[float, Field(gt=0)] = 4.0
    delivery_inter_message_gap_min: Annotated[float, Field(gt=0)] = 1.5
    delivery_inter_message_gap_max: Annotated[float, Field(gt=0)] = 3.0
    trace_ttl_days: Annotated[int, Field(ge=1)] = 30
    log_level: LogLevel = "INFO"

    # F2 feature flag static defaults (runtime reading via SqlSystemConfigStore is Item 3).
    feature_memory_enabled: bool = False
    feature_context_enabled: bool = False
    # TTL (hours) for interpreted context snapshots (REQ-MEM-06 contexts table).
    context_ttl_hours: int = 24
    feature_gray_zone_enabled: bool = False
    # Doctrinas de zona gris por tema (migración 038): una doctrina hereda los
    # temas del turno que la originó y se recupera por coincidencia determinista
    # (mismo mecanismo que las políticas del panel), con un piso bajo de
    # similitud para no traer reglas de otro asunto. OFF = solo retrieval por
    # similitud literal (comportamiento anterior byte a byte).
    feature_doctrine_topic_match_enabled: bool = False
    # Gray-zone proposal: system-generated RULE proposal (with restricted
    # general-context loan) shown to the owner before she writes one from
    # scratch. OFF ⇒ current behavior byte-for-byte (regla de oro AGENTS §1).
    feature_gray_zone_proposal_enabled: bool = False
    feature_staging_enabled: bool = False
    feature_sandbox_enabled: bool = False
    # Sandbox test window auto-send: when ON, chats with an active sandbox
    # session deliver responses directly (instant, no owner approval).
    # Real VIP traffic is never affected; escalations keep their notifications.
    feature_sandbox_auto_send: bool = False
    # Option A: when ON, after Analyst OR needs_profile=True if the VIP has
    # non-empty profiles.content.notes (normalized). Keeps Planner 1:1.
    # Prod-intent ON; kill-switch via env/config. Facts/síntesis alone do NOT
    # trigger. vip_id None → no force (BR-15).
    feature_force_profile_when_notes: bool = True
    # Always include knowledge.context (día/hora) + knowledge.schedule (actividad
    # actual de Diana) in every turn so the bot always knows what Diana is doing
    # right now alongside day and time, even when the VIP asks indirectly.
    feature_always_schedule_context_enabled: bool = False

    # F3 feature flag static defaults (runtime DB merge is a later item).
    feature_autonomous_mode: bool = False
    feature_recontact_enabled: bool = False
    feature_promo_enabled: bool = False
    feature_calibration_enabled: bool = False
    feature_advanced_behavior: bool = False
    feature_persona_admin_enabled: bool = False
    # Max persona facts ("Datos personales") injected per turn when several
    # catalog temas match (best score first). Small on purpose: prompt cost.
    persona_facts_max_per_turn: Annotated[int, Field(ge=1, le=10)] = 3
    # "Operación" (panel ⚙️ Operación): alias-triggered internal business facts
    # (channel names, admin bot name…) injected deterministically when the
    # client message mentions an alias. Off → prompt byte-identical.
    feature_persona_operacion_enabled: bool = False
    # Max operación facts injected per turn (separate from persona facts).
    persona_operacion_max_per_turn: Annotated[int, Field(ge=1, le=5)] = 2
    # SHADOW: solo mide; nunca cambia el prompt. Background semantic comparison
    # of the client message vs the channel catalog (ids + scores in the
    # ``persona_semantic_shadow`` log; no text, no DB). hardener/persona-reglas E1.
    feature_persona_semantic_shadow: bool = False

    # F4 general mode (non-VIP atencion channel) — env-driven, default off.
    feature_general_mode_enabled: bool = False

    # Horario de atencion (2026-11-07): fuera de la ventana configurada Diana
    # no responde a los VIP ni dispara recontactos, y esos mensajes NO crean
    # turno (cero metricas, cero confianza). El horario nace desactivado
    # (``activo = false`` en system_config), asi que encender la bandera no
    # cambia el comportamiento hasta que la dueña configure la ventana.
    feature_business_hours_enabled: bool = False
    # Cada cuanto el barrido revisa si hay mensajes que retomar al abrir.
    business_hours_sweep_interval_seconds: Annotated[int, Field(ge=30, le=3600)] = 300

    # Quality feedback (Destacar / Reprender). Writes are gated; retrieval
    # always uses quality/vip_id columns (defaults match pre-flag behavior).
    feature_quality_feedback_enabled: bool = False

    # False-positive resume (REQ-ESC-04, AGENTS §4.21): marking an escalation as
    # a false positive also continues the supervised flow with a draft DM
    # (reusing the draft already in the trace, or generating one when the
    # escalation never got that far). ON by product decision; OFF restores the
    # previous behavior of this action (metric mark only). That parity is about
    # the resume: the placeholder `(texto no disponible)` of the gray-zone
    # path is a Spanish copy fix of its own and applies either way. The Settings
    # default is deliberately True here — the .env file is the source of truth
    # and carries it explicitly.
    feature_escalation_fp_draft_enabled: bool = True

    # Fase 6 (vínculo Lucien→Diana): expulsiones del Canal VIP avisan a la dueña.
    # FEATURE_LINK_ENABLED on + LINK_CHAT_ID set activates the [LINK] middleware.
    feature_link_enabled: bool = False
    link_chat_id: int | None = None
    link_disable_frozen_until: datetime = datetime(2099, 12, 31, tzinfo=UTC)

    # Cuentas vinculadas (misma persona con dos cuentas VIP, migración 039):
    # la dueña declara el vínculo con /vincular y el bot lee historial, memoria
    # y perfil de la persona completa. OFF → cada cuenta vuelve a ser aislada.
    feature_linked_accounts_enabled: bool = False

    # Evo-Agente Fase 0 (detector de quiebre emocional) — env-driven, default off.
    feature_emotional_detector_enabled: bool = False
    # Retención por tabla (purga): las 3 tablas de agente que crecen sin límite.
    vip_profile_history_ttl_days: int = 90
    turn_category_log_ttl_days: int = 90
    emotional_signal_log_ttl_days: int = 90

    # Evo-Agente Fase 1 (ciclo de resíntesis de memoria) — env-driven, default off.
    feature_profile_synthesis_enabled: bool = False
    # Mensajes del VIP desde la última síntesis que disparan resíntesis (spec 1.1).
    profile_synthesis_volume_threshold: int = 25
    # Minutos sin actividad del VIP tras los cuales el scan marca "cierre de sesión".
    profile_synthesis_inactivity_minutes: int = 30
    # Intervalo del job (scan + síntesis) — scheduling, env-only, sin override system_config.
    profile_synthesis_scan_interval_seconds: int = 900
    # Gates la sobrescritura de stable_traits/sensitivities (spec 1.2). Constante fija,
    # override manual por system_config clave `profile_synthesis`; NUNCA auto-calibrada.
    profile_synthesis_confidence_min: float = 0.6

    # Evo-Agente Fase 2 (autonomía fática, shadow) — env-driven, default off.
    feature_phatic_autonomy: bool = False
    # Confidence mínima del clasificador para considerar un fático "seguro"
    # (modo "no estoy seguro" = confidence < umbral → nunca fast-lane).
    # Constante fija, override manual por system_config clave `phatic_classifier`;
    # NUNCA auto-calibrada.
    classifier_confidence_min: float = 0.7
    # Umbral mínimo de trust por (VIP, categoría) para el carril rápido REAL.
    # RESERVADO para Fase 5 (ítem 4) — este ítem NO lee vip_trust_budget (shadow).
    phatic_trust_min: float = 0.9

    # Pure VIP greeting auto-delivery (plantilla_saludo). Default off.
    # Real delivery kill-switch — NOT shadow. Independent of feature_phatic_autonomy
    # (classifier) and feature_autonomous_mode (full AMS).
    feature_phatic_auto_send: bool = False

    # Cierre silencioso (AGENTS §4.26): cuando el turno es una despedida o un
    # acuse corto que no pide nada, el Decisor emite ``silent_close`` — se marca
    # leido y no se escribe. OFF = comportamiento anterior byte a byte.
    feature_silent_close_enabled: bool = False
    # Techo de palabras del candado: un texto mas largo va al flujo normal.
    silent_close_max_words: Annotated[int, Field(ge=1, le=30)] = 8
    # Emoji-only (2026-12-05): si el turno es SOLO emojis, Diana no escribe —
    # marca leido (y reacciona cuando la reaccion esta cableada), en cualquier
    # modo. Regla de producto explicita: no hay texto coherente que generar.
    # OFF = vuelve a contestar los emojis con texto.
    feature_emoji_only_silent_close_enabled: bool = False
    # Sticker-only (2026-12-09): si la rafaga es SOLO stickers (o stickers y
    # emojis, sin palabras), Diana no escribe — marca leido y reacciona, en
    # cualquier modo. Un sticker no trae caption y el modelo no puede ver lo
    # que muestra: contestarlo produce una respuesta a ciegas. OFF = vuelve a
    # contestarlos con texto.
    feature_sticker_only_silent_close_enabled: bool = False
    # Reaccion de Diana en los mensajes que no responde (2026-12-05): usa la
    # cuenta personal por Telethon. OFF = queda solo el "leido".
    feature_silent_close_reaction_enabled: bool = False
    # Emoji de esa reaccion. No es bandera: es configuracion del gesto.
    silent_close_reaction_emoji: Annotated[str, Field(min_length=1, max_length=8)] = "❤"

    # Evo-Agente Fase 3 (motor de mood, shadow) — env-driven, default off.
    feature_mood_engine: bool = False
    # Promedio móvil con retorno a base:
    # nuevo = actual*(1 - return_rate) + señal*peso*peso_eje + ruido_acotado.
    mood_return_rate: float = 0.05
    mood_signal_weight: float = 0.3
    # Peso por eje (escala la señal del turno por eje). Constantes fijas con
    # override manual por system_config clave `mood_engine`; NUNCA auto-calibradas.
    mood_axis_weights: dict[str, float] = {"playful": 1.0, "warm": 1.0, "energy": 1.0}
    # Ruido acotado ±mood_noise (determinista con semilla en el motor para tests).
    mood_noise: float = 0.05

    # Evo-Agente Fase 5 (presupuesto de confianza, shadow) — env-driven, default off.
    feature_trust_budget: bool = False
    # Mecánica del trust budget por (VIP, categoría). Constantes fijas con override
    # manual por system_config clave `trust_budget`; NUNCA auto-calibradas (incidente).
    trust_budget_initial: float = 0.2      # arranca bajo
    trust_budget_increment: float = 0.05   # sube lento (turno autónomo sin corrección)
    trust_budget_decrement: float = 0.2    # baja rápido (corrección del owner), asimétrico
    trust_budget_threshold: float = 0.8    # umbral autoenvío por categoría (bajado de 0.9 a 0.8 por producto)
    trust_dispersion_high: float = 0.25    # 5.2: dispersión del EvaluationProfile que invalida autoenvío
    trust_trend_window_days: int = 14      # ventana "tendencia reciente" de la ficha (EA-06)
    # SPEC-EA-07: decremento del trust budget graduado por severidad de corrección.
    # Flag OFF (default) → _decrement_for() devuelve self._decrement (byte-idéntico);
    # el botón de severidad y correction_severity corren SIEMPRE como metadata shadow.
    feature_severity_trust_decrement_enabled: bool = False

    # Fila 4 — Camino a la autonomía (SPEC-AUTONOMIA-CALIBRACION.md). All
    # default off; each phase behind its own flag (regla de oro AGENTS.md §1).
    feature_autonomy_readiness_enabled: bool = False
    # Fase A: C1 motor de coincidencia + comparativas (panel, read-only).
    feature_autonomy_coincidence_enabled: bool = False
    # Fase B: C2 heurística H1 + C3 señal H2 + escritura turn_outcome_log (030).
    feature_autonomy_quality_enabled: bool = False
    # Fase D: C6 puerta de recomendación + botón de activación por VIP.
    feature_autonomy_recommendation_enabled: bool = False
    # C3: ventana de reacción del VIP tras una entrega (horas). Constante fija
    # con override manual por system_config clave `outcome_reaction`; NUNCA
    # auto-calibrada.
    outcome_reaction_window_hours: int = 6
    # C6 puerta (aprobadas por producto, spec §8). Ventana de coincidencia.
    autonomy_window_days: int = 14
    # Umbral de confianza por (VIP, categoría) para recomendar (coincide con
    # trust_budget_threshold; bajado de 0.9 a 0.8 por producto).
    autonomy_confidence_min: float = 0.8
    # Tasa de coincidencia mínima para recomendar (bajado de 0.95 a 0.8 por producto).
    autonomy_match_rate_min: float = 0.8

    # Ops surface (Telegram process edge) — single-instance defaults.
    # health_host is loopback-only (SEC-HEALTH-01); no public bind via env.
    health_host: str = "127.0.0.1"
    health_port: Annotated[int, Field(ge=1, le=65535)] = 8080
    rate_limit_max_events: Annotated[int, Field(ge=1)] = 20
    rate_limit_window_s: Annotated[float, Field(gt=0)] = 10.0
    dedup_ttl_s: Annotated[float, Field(gt=0)] = 300.0

    # VIP history seed via Telethon (personal Diana account session).
    # When api_id + api_hash + session_path are set, adding a VIP imports
    # recent DM history into message_history. The import is idempotent: rows
    # whose telegram_message_id is already stored are skipped, so chats that
    # already hold system messages (atencion turns, bot/owner replies) still
    # receive the missing pre-existing history.
    telethon_api_id: int | None = None
    telethon_api_hash: SecretStr = SecretStr("")
    telethon_session_path: str = ""  # e.g. /path/to/diana_session (no .session)
    vip_history_seed_limit: Annotated[int, Field(ge=1, le=100)] = 20
    # Cuántos archivos (fotos o videos) del historial importado se traen para
    # describirlos. Se toman los más recientes; 0 = no traer ninguno.
    vip_history_media_limit: Annotated[int, Field(ge=0, le=20)] = 3
    # Cuántos mensajes sin responder se contestan de una vez en el arranque de
    # un VIP nuevo.
    vip_opening_max_messages: Annotated[int, Field(ge=1, le=10)] = 3
    # Puerta de la importación de historial al registrar un VIP nuevo.
    # El valor real vive en el .env.
    feature_vip_history_seed_enabled: bool = False
    # Scheduled re-import of pre-existing history for VIPs registered before
    # the seed fix (one VIP per cycle; owner personal account protection —
    # same pacing as the backfill scheduler).
    feature_history_reimport_enabled: bool = False
    history_reimport_interval_sec: Annotated[int, Field(ge=1)] = 3600

    # Vigilante de contratos: chequeo diario, solo lectura, de que los efectos prometidos
    # siguen ocurriendo (las consultas viven en audit/vigilantes.sql). Avisa a la dueña SOLO
    # si algo falla y deja su latido para /health. El valor real vive en el .env.
    feature_contract_watchdog_enabled: bool = False
    # Mínimo entre dos corridas (horas). Más bajo que 24 a propósito: un reinicio del bot no
    # debe adelantar el chequeo del día ni correrlo 24 h después de cada reinicio.
    contract_watchdog_min_hours_between_runs: Annotated[int, Field(ge=1, le=168)] = 20

    # F5 Pool 2 (REQ-MEM-05/08): backfill pacing + semantic dedup threshold.
    # backfill_interval_sec spaces EVERY processed unit (between VIPs AND
    # between windows of the same VIP) to protect the account from bursts;
    # backfill_dedup_threshold gates the pgvector dedup of extracted facts.
    backfill_interval_sec: Annotated[int, Field(ge=1)] = 3600
    backfill_dedup_threshold: Annotated[float, Field(gt=0, le=1)] = 0.85
    # Fix round (S-F3): recover_stale only reclaims ``processing`` jobs
    # untouched for this long — an overlapping restart never double-extracts
    # a window the previous process is still working on (LLM windows are
    # minutes; 1h covers them with margin and bounds crash-recovery delay).
    backfill_recover_stale_max_age_sec: Annotated[int, Field(ge=1)] = 3600

    @field_validator("health_host", mode="after")
    @classmethod
    def require_loopback_health_host(cls, value: str) -> str:
        """Reject non-loopback binds so /health cannot be exposed publicly."""
        host = value.strip().lower()
        allowed = frozenset({"127.0.0.1", "localhost", "::1"})
        if host not in allowed:
            raise ValueError(
                "health_host must be loopback only "
                "(127.0.0.1, localhost, or ::1)"
            )
        return value.strip()

    @field_validator("telegram_bot_token", "database_url", mode="after")
    @classmethod
    def reject_empty_required_secrets(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("database_url", mode="after")
    @classmethod
    def require_asyncpg_url(cls, value: SecretStr) -> SecretStr:
        url = value.get_secret_value()
        if not url.startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must start with postgresql+asyncpg://")
        return value

    @field_validator("llm_thinking_effort", mode="after")
    @classmethod
    def require_valid_thinking_effort(cls, value: str) -> str:
        if value not in ("low", "medium", "high"):
            raise ValueError("llm_thinking_effort must be 'low', 'medium' or 'high'")
        return value

    @field_validator("llm_base_url", mode="after")
    @classmethod
    def require_safe_https_llm_base_url(cls, value: str) -> str:
        url = value.strip()
        parsed = urlparse(url)
        if parsed.scheme != "https":
            raise ValueError("llm_base_url must use https scheme")
        host = (parsed.hostname or "").lower()
        if not host:
            raise ValueError("llm_base_url must include a hostname")
        if host in _METADATA_HOSTS:
            raise ValueError("llm_base_url host is not allowed (metadata endpoint)")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise ValueError(
                "llm_base_url must not target private or link-local addresses"
            )
        return url.rstrip("/")
