"""Regression: composition root must wire status_sink as an object with .transition."""

from __future__ import annotations

from pathlib import Path

import pytest

import diana


@pytest.fixture
def _comp_src() -> str:
    root = Path(diana.__file__).resolve().parent
    return (root / "composition.py").read_text(encoding="utf-8")


def test_composition_status_sink_is_coordinator_not_method(_comp_src: str) -> None:
    """Director expects TurnStatusSink.transition; a method object has no .transition."""
    assert "status_sink=coordinator.transition_sink" not in _comp_src
    assert "status_sink=coordinator" in _comp_src


def test_composition_gray_zone_wired_to_orchestrator(_comp_src: str) -> None:
    """Orchestrator receives gray_zone and feature_gray_zone_enabled."""
    assert "gray_zone=gray_zone" in _comp_src
    assert "feature_gray_zone_enabled=feature_gray_zone_enabled" in _comp_src


def test_composition_supervised_post_turn_hook_wired(_comp_src: str) -> None:
    """REQ-MEM-07: AdminService (built before the orchestrator) receives the
    orchestrator's _maybe_post_turn via the setter once the orchestrator
    exists, so supervised-approved deliveries run post-turn learning +
    memory extraction like the autonomous path."""
    assert "admin.set_post_turn_hook(orchestrator._maybe_post_turn)" in _comp_src
    # The setter call must come AFTER the orchestrator construction.
    orch_start = _comp_src.find("orchestrator = TurnOrchestrator(")
    hook_pos = _comp_src.find("admin.set_post_turn_hook(")
    assert orch_start != -1 and hook_pos != -1
    assert hook_pos > orch_start


def test_composition_gray_zone_service_conditional(_comp_src: str) -> None:
    """GrayZoneService is only created when feature_gray_zone_enabled is True."""
    assert "if feature_gray_zone_enabled:" in _comp_src
    assert "gray_zone = GrayZoneService(" in _comp_src


def test_composition_doctrine_router_receives_admin(_comp_src: str) -> None:
    """R-A: build_doctrine_router is wired with admin for supervised delivery."""
    assert "build_doctrine_router(" in _comp_src
    router_start = _comp_src.find("build_doctrine_router(")
    router_block = _comp_src[router_start : router_start + 200]
    assert "gray_zone=gray_zone" in router_block
    assert "coordinator=coordinator" in router_block
    assert "admin=admin" in router_block


def test_admin_receives_outcome_when_quality_enabled(_comp_src: str) -> None:
    """Fila 4: AdminService outcome= is the quality-gated OutcomeLogService."""
    start = _comp_src.find("admin = AdminService(")
    assert start != -1
    end = _comp_src.find("\n    )", start)
    block = _comp_src[start:end]
    assert "outcome=(" in block
    assert (
        "outcome_log if settings.feature_autonomy_quality_enabled else None"
        in block
    )


def test_doctrine_escalate_callback_passes_admin_and_actor() -> None:
    """de: router must forward injected admin + owner actor_id."""
    root = Path(diana.__file__).resolve().parent
    src = (root / "telegram" / "handlers" / "doctrine.py").read_text(
        encoding="utf-8"
    )
    start = src.find("async def on_doctrine_escalate")
    assert start != -1
    block = src[start : src.find("return router", start)]
    assert "admin=admin" in block
    assert "actor_id=actor_id" in block


def test_composition_decider_receives_feature_flags(_comp_src: str) -> None:
    """Decider is wired with gray-zone + autonomous flags and thresholds."""
    assert "feature_gray_zone_enabled=" in _comp_src
    assert "feature_autonomous_mode=" in _comp_src
    assert "autonomous_thresholds=" in _comp_src
    assert "Decider(" in _comp_src
    # Ensure gray-zone kw still present on Decider construction path.
    assert "feature_gray_zone_enabled=feature_gray_zone_enabled" in _comp_src
    assert "feature_autonomous_mode=feature_autonomous_mode" in _comp_src


def test_composition_ams_wired_to_orchestrator(_comp_src: str) -> None:
    """AutonomousModeService is constructed and injected into TurnOrchestrator."""
    assert "AutonomousModeService(" in _comp_src
    assert "autonomous_mode=" in _comp_src
    assert "from diana.application.autonomous_mode_service import AutonomousModeService" in _comp_src
    assert "DEFAULT_AUTONOMOUS_THRESHOLDS" in _comp_src


def test_composition_orchestrator_receives_autonomous_deps(_comp_src: str) -> None:
    """Orch gets behavior, vip_store, traces, delivery_mode for send path."""
    assert "behavior=behavior" in _comp_src
    assert "vip_store=vips" in _comp_src
    assert "traces=traces" in _comp_src
    assert "delivery_mode=" in _comp_src


def test_composition_trace_reader_and_metrics_data_wired(_comp_src: str) -> None:
    """F9: trace_reader reaches the orch and metrics_data is the real SQL source.

    Guards silent no-op degradation: REQ-ATN-12 payment detection and the
    REQ-ATN-14 daily atencion log both need a real source wired at boot.
    """
    orch_start = _comp_src.find("orchestrator = TurnOrchestrator(")
    assert orch_start != -1
    orch_end = _comp_src.find("\n    )", orch_start)
    orch_block = _comp_src[orch_start:orch_end]
    assert "trace_reader=traces" in orch_block
    assert "metrics_data = SqlMetricsDataSource(sf)" in _comp_src
    assert "metrics_data=metrics_data" in _comp_src


def test_composition_orchestrator_receives_catalog_provider(_comp_src: str) -> None:
    """REQ-ATN-05: the channel-aware PersonaCatalogProvider reaches the orch."""
    assert "from diana.application.persona_catalog_provider import PersonaCatalogProvider" in _comp_src
    assert "persona_catalog_provider = PersonaCatalogProvider(" in _comp_src
    # The SAME instance built for Director/retrievers is injected into the orch.
    assert "persona_catalog_provider=persona_catalog_provider" in _comp_src


def test_composition_orchestrator_catalog_provider_scoped_to_block(_comp_src: str) -> None:
    """REQ-ATN-05: the kwarg is bound inside the TurnOrchestrator(...) call.

    The file-wide match above also hits the registry/director call sites, so it
    passed even when the orchestrator was NOT wired (arch-fix 47b2f7c). Scope to
    the orchestrator block so a regression that drops ONLY this kwarg fails.
    """
    start = _comp_src.find("orchestrator = TurnOrchestrator(")
    assert start != -1
    end = _comp_src.find("\n    )", start)
    block = _comp_src[start:end]
    assert "persona_catalog_provider=persona_catalog_provider" in block


def test_build_app_binds_real_catalog_provider_into_orchestrator(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Binding smoke test: build_app actually RUNS and the orchestrator receives
    the real PersonaCatalogProvider (guards the 47b2f7c NameError regression).
    """
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )

    from diana.application.persona_catalog_provider import PersonaCatalogProvider
    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    assert isinstance(
        app.orchestrator._catalog_provider,  # noqa: SLF001
        PersonaCatalogProvider,
    )


def test_build_app_binds_trace_reader_and_metrics_data(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F9: binding smoke — trace_reader and metrics_data are real at boot."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )

    from diana.composition import build_app
    from diana.config import Settings
    from diana.infrastructure.db.repositories.metrics_data import (
        SqlMetricsDataSource,
    )

    app = build_app(Settings())
    assert app.orchestrator._trace_reader is not None  # noqa: SLF001
    assert isinstance(app.metrics_data, SqlMetricsDataSource)


def test_composition_daily_limit_store_wired(_comp_src: str) -> None:
    """F4-02: SqlDailyMessageLimitStore is built and injected into the orch."""
    assert (
        "from diana.infrastructure.db.repositories.daily_message_limits import ("
        in _comp_src
    )
    assert "daily_message_limit_repo = SqlDailyMessageLimitStore(sf)" in _comp_src
    assert "daily_message_limit_store=daily_message_limit_repo" in _comp_src


def test_composition_orchestrator_receives_turns_store(_comp_src: str) -> None:
    """F4-02: the SAME SqlTurnStore backing the status reader reaches the orch."""
    assert "TurnStoreStatusReader(turns)" in _comp_src
    assert "turns=turns" in _comp_src
    assert "TurnOrchestrator(" in _comp_src


def test_composition_load_feature_flags_removed(_comp_src: str) -> None:
    """load_feature_flags was removed per BUG-1 (option b)."""
    assert "def load_feature_flags" not in _comp_src


def test_composition_admin_trace_wired(_comp_src: str) -> None:
    """admin_trace is instantiated and passed to build_dispatcher."""
    assert "admin_trace = AdminTraceService(" in _comp_src
    assert "admin_trace=admin_trace" in _comp_src


def test_composition_advanced_behavior_wired(_comp_src: str) -> None:
    """FEATURE_ADVANCED_BEHAVIOR reaches BehaviorEngine, AdminService, TurnOrchestrator."""
    assert "feature_advanced_behavior = settings.feature_advanced_behavior" in _comp_src
    assert "feature_advanced_behavior=feature_advanced_behavior" in _comp_src
    assert "BehaviorEngine(" in _comp_src
    # Engine gets advanced kill-switch + noticeable quirk rate when flag on.
    # 0.20 × typo weight ≈ 1 visible typo+correction every ~8 sends.
    assert "quirk_probability=0.20 if feature_advanced_behavior else 0.0" in _comp_src
    # Orch + admin builders receive the same flag for DeliveryContext allow_*.
    assert "AdminService(" in _comp_src
    assert "TurnOrchestrator(" in _comp_src
    # Count assignments into the three consumers (engine, admin, orch).
    assert _comp_src.count("feature_advanced_behavior=feature_advanced_behavior") >= 3
    # SEC-F1: Admin freeze gate needs vip_store wired.
    assert "vip_store=vips" in _comp_src


def test_composition_promo_service_wired(_comp_src: str) -> None:
    """PromoService is constructed and passed into Auth via build_dispatcher."""
    assert "from diana.application.promo_service import PromoService" in _comp_src
    assert "PromoTriggerRepo" in _comp_src
    assert "PromoExecutionRepo" in _comp_src
    assert "PromoService(" in _comp_src
    promo_block = _comp_src.split("promo = PromoService(", 1)[1].split("\n    )", 1)[0]
    assert "history=history" in promo_block
    assert "feature_promo_enabled = settings.feature_promo_enabled" in _comp_src
    assert "feature_promo_enabled=feature_promo_enabled" in _comp_src
    assert "promo=promo" in _comp_src
    assert "promo=promo," in _comp_src or "promo=promo\n" in _comp_src


def test_setup_auth_receives_promo_kwargs() -> None:
    """build_dispatcher forwards promo + feature flag into AuthMiddleware."""
    from pathlib import Path

    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    assert "promo: PromoService | None = None" in setup_src
    assert "feature_promo_enabled: bool = False" in setup_src
    assert "promo=promo" in setup_src
    assert "feature_promo_enabled=feature_promo_enabled" in setup_src
    assert "AuthMiddleware(" in setup_src


def test_composition_general_mode_flag_wired_into_auth(_comp_src: str) -> None:
    """F4: FEATURE_GENERAL_MODE_ENABLED reaches AuthMiddleware via build_dispatcher."""
    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    # composition root: flag read from settings + forwarded to build_dispatcher.
    assert (
        "feature_general_mode_enabled = settings.feature_general_mode_enabled"
        in _comp_src
    )
    assert "feature_general_mode_enabled=feature_general_mode_enabled" in _comp_src
    # setup: build_dispatcher signature + AuthMiddleware injection.
    assert "feature_general_mode_enabled: bool = False" in setup_src
    assert "feature_general_mode_enabled=feature_general_mode_enabled" in setup_src
    assert "AuthMiddleware(" in setup_src


def test_composition_app_container_has_promo_field() -> None:
    from diana.composition import AppContainer

    assert "promo" in AppContainer.__dataclass_fields__


def test_composition_recontact_service_wired(_comp_src: str) -> None:
    """RecontactService + schedule repo always constructed; flag from settings."""
    assert "from diana.application.recontact_service import" in _comp_src
    assert "RecontactService" in _comp_src
    assert "RecontactScheduleRepo" in _comp_src
    assert "feature_recontact_enabled" in _comp_src
    assert "feature_recontact_enabled=settings.feature_recontact_enabled" in _comp_src or (
        "feature_recontact_enabled=feature_recontact_enabled" in _comp_src
    )
    assert "recontact=recontact" in _comp_src or "recontact=recontact," in _comp_src


def test_composition_app_container_has_recontact_field() -> None:
    from diana.composition import AppContainer

    assert "recontact" in AppContainer.__dataclass_fields__


def test_composition_turn_coordinator_receives_recontact(_comp_src: str) -> None:
    """BR-07: TurnCoordinator gets recontact service + feature flag."""
    assert "from diana.application.recontact_service import" in _comp_src
    assert "RecontactService" in _comp_src
    # Coordinator construction must pass both kwargs (not bare 3-arg form only).
    assert "recontact=recontact" in _comp_src
    assert "feature_recontact_enabled=feature_recontact_enabled" in _comp_src
    # Build order: RecontactService constructed before TurnCoordinator.
    recontact_pos = _comp_src.find("recontact = RecontactService(")
    coord_pos = _comp_src.find("coordinator = TurnCoordinator(")
    assert recontact_pos != -1
    assert coord_pos != -1
    assert recontact_pos < coord_pos
    # Within TurnCoordinator(...) block both kwargs appear.
    coord_block = _comp_src[coord_pos : coord_pos + 400]
    assert "recontact=recontact" in coord_block
    assert "feature_recontact_enabled=feature_recontact_enabled" in coord_block


def test_composition_turn_coordinator_receives_gray_zone(_comp_src: str) -> None:
    """GrayZoneService wired into TurnCoordinator for doctrine-hold cleanup."""
    coord_pos = _comp_src.find("coordinator = TurnCoordinator(")
    gz_pos = _comp_src.find("gray_zone = GrayZoneService(")
    assert coord_pos != -1
    assert gz_pos != -1
    assert gz_pos < coord_pos
    # Within TurnCoordinator(...) block the gray_zone kwarg appears.
    coord_block = _comp_src[coord_pos : coord_pos + 400]
    assert "gray_zone=gray_zone" in coord_block


def test_composition_calibration_service_wired(_comp_src: str) -> None:
    """CalibrationService + SQL data source; flag from settings."""
    assert "from diana.application.calibration_service import CalibrationService" in _comp_src
    assert "SqlCalibrationDataSource" in _comp_src
    assert "CalibrationService(" in _comp_src
    assert "feature_calibration_enabled" in _comp_src
    assert "feature_calibration_enabled=settings.feature_calibration_enabled" in _comp_src or (
        "feature_calibration_enabled=feature_calibration_enabled" in _comp_src
    )
    # Reuse EmbeddingService already constructed for registry.
    assert "embeddings=embedding_svc" in _comp_src or "embeddings=embedding" in _comp_src


def test_composition_metrics_aggregation_wired(_comp_src: str) -> None:
    """MetricsAggregationService + SqlMetricsDataSource + learning metrics repo."""
    assert (
        "from diana.application.metrics_service import MetricsAggregationService"
        in _comp_src
    )
    assert "SqlMetricsDataSource" in _comp_src
    assert "SqlLearningMetricsRepo" in _comp_src
    assert "MetricsAggregationService(" in _comp_src
    # Drift detector is CalibrationService (detect_drift readable even if flag off).
    assert "drift=calibration" in _comp_src


def test_composition_admin_metrics_wired(_comp_src: str) -> None:
    """AdminMetricsService built from learning metrics store and passed to dispatcher."""
    assert (
        "from diana.application.admin_metrics_service import AdminMetricsService"
        in _comp_src
    )
    assert "AdminMetricsService(" in _comp_src
    assert "admin_metrics=admin_metrics" in _comp_src


def test_composition_profile_admin_wired(_comp_src: str) -> None:
    """ProfileAdminService constructed and forwarded into the dispatcher."""
    assert "ProfileAdminService(" in _comp_src
    assert "profile_admin=" in _comp_src
    assert (
        "from diana.application.profile_admin_service import ProfileAdminService"
        in _comp_src
    )


def test_composition_app_container_has_pool3_fields() -> None:
    from diana.composition import AppContainer

    fields = AppContainer.__dataclass_fields__
    assert "calibration" in fields
    assert "metrics" in fields
    assert "admin_metrics" in fields


def test_setup_forwards_admin_metrics() -> None:
    """build_dispatcher forwards admin_metrics into admin + callback routers."""
    from pathlib import Path

    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    assert "admin_metrics" in setup_src
    assert "admin_metrics: AdminMetricsService | None = None" in setup_src
    assert "admin_metrics=admin_metrics" in setup_src
    assert setup_src.count("admin_metrics=admin_metrics") >= 2


def test_composition_load_runtime_thresholds_exported(_comp_src: str) -> None:
    assert "async def load_runtime_thresholds" in _comp_src
    assert "runtime_thresholds=runtime_thresholds" in _comp_src


def test_main_calls_load_runtime_thresholds() -> None:
    from pathlib import Path

    main = Path("src/diana/main.py").read_text(encoding="utf-8")
    assert "load_runtime_thresholds" in main
    assert "await load_runtime_thresholds(app)" in main


def test_main_expiration_job_receives_admin() -> None:
    """R-A: GrayZoneExpirationJob is built with admin for supervised delivery."""
    from pathlib import Path

    main = Path("src/diana/main.py").read_text(encoding="utf-8")
    assert "GrayZoneExpirationJob(" in main
    job_start = main.find("GrayZoneExpirationJob(")
    job_block = main[job_start : job_start + 200]
    assert "admin=app.admin" in job_block


def test_composition_passes_ops_middleware_knobs(_comp_src: str) -> None:
    """SUG-1: Settings rate/dedup knobs reach build_dispatcher."""
    assert "rate_limit_max_events=settings.rate_limit_max_events" in _comp_src
    assert "rate_limit_window_s=settings.rate_limit_window_s" in _comp_src
    assert "dedup_ttl_s=settings.dedup_ttl_s" in _comp_src



def test_composition_persona_catalog_wired(_comp_src: str) -> None:
    """J.1/H2: composition loads catalog and wires style_rules + catalogs."""
    assert "get_persona_catalog" in _comp_src
    assert "style_rules=" in _comp_src
    assert "persona_facts=" in _comp_src
    assert "voice_patterns=" in _comp_src
    assert "static_policies=" in _comp_src
    # English placeholder must not be used as production persona assignment.
    assert "warm and professional VIP chat assistant" not in _comp_src
    # Lazy: no bare load_persona_catalog() at module import path for catalog
    assert "_PERSONA_CATALOG = load_persona_catalog()" not in _comp_src


def test_composition_schedule_and_clock_wired(_comp_src: str) -> None:
    """H9: composition passes schedule catalog slice + SystemClock to registry."""
    assert "schedule=" in _comp_src
    assert 'catalog["schedule"]' in _comp_src or "catalog['schedule']" in _comp_src
    assert "clock=" in _comp_src
    assert "SystemClock" in _comp_src


def test_composition_profiles_repo_wired(_comp_src: str) -> None:
    """Item4: ProfilesRepo constructed (with embedder) and passed as profile_repo= to registry."""
    assert (
        "from diana.infrastructure.db.repositories.profiles import ProfilesRepo"
        in _comp_src
    )
    assert "profiles_repo = ProfilesRepo(sf" in _comp_src
    assert "embedder=embedding_svc" in _comp_src
    assert "profile_repo=profiles_repo" in _comp_src
    # Not injected into SandboxService (writer residual / PLAN OOS).
    sandbox_idx = _comp_src.find("SandboxService(")
    if sandbox_idx != -1:
        sandbox_block = _comp_src[sandbox_idx : sandbox_idx + 200]
        assert "profile" not in sandbox_block.lower()

def test_composition_repetition_guard_disabled(_comp_src: str) -> None:
    """H4 (decisión de producto 2026-08-05): la escalación por preguntas
    repetidas está DESACTIVADA — repetition_guard=None; el Director sigue
    recibiendo recent_intents=traces (inocuo, para reactivar el guard)."""
    assert "recent_intents=traces" in _comp_src
    assert "repetition_guard=None" in _comp_src
    assert "repetition_guard=RepetitionGuard" not in _comp_src


def test_composition_template_gate_wired(_comp_src: str) -> None:
    """H6: IA-only TemplateGate; pure saludo via Director injectables."""
    assert "from diana.cognitive.template_gate import" in _comp_src
    assert "TemplateGate" in _comp_src and "TemplateRule" in _comp_src
    assert "PhaticLightContext" in _comp_src
    assert 'id="deteccion_ia"' in _comp_src
    assert "template_gate=" in _comp_src
    assert "TemplateGate(rules=" in _comp_src
    rules_list_pos = _comp_src.find("TemplateGate(rules=")
    assert rules_list_pos != -1
    rules_block = _comp_src[rules_list_pos : rules_list_pos + 80]
    assert "deteccion_ia" in rules_block
    # Production gate must not route saludo pre-pipeline.
    assert "saludo_constante" not in rules_block
    assert "TemplateGate(rules=[deteccion_ia, saludo_constante])" not in _comp_src
    assert "pure_greeting_cut=" in _comp_src
    assert "saludo_response_pool=" in _comp_src
    assert "saludo_response_pool = [" in _comp_src
    assert '"Holis 😁"' in _comp_src
    # Variation: more than one short phatic template (not a single canned Holis).
    assert '"Holaa"' in _comp_src
    assert '"Qué tal"' in _comp_src
    assert "Holaa, qué tal?" not in _comp_src
    assert "Hola amor, cómo vas?" not in _comp_src
    assert "make_pure_greeting_cut" in _comp_src
    assert "make_checkin_cut" in _comp_src
    assert "checkin_cut=" in _comp_src
    assert "phatic_context_provider=" in _comp_src
    # Single TurnClassifier constructed before Director (reuse for cut + shadow).
    assert "TurnClassifier(confidence_min=" in _comp_src
    classifier_pos = _comp_src.find("classifier = TurnClassifier(")
    director_pos = _comp_src.find("director = CognitiveDirector(")
    assert classifier_pos != -1 and director_pos != -1
    assert classifier_pos < director_pos


def test_composition_phatic_auto_send_wired_from_settings_not_autonomy(
    _comp_src: str,
) -> None:
    """FEATURE_PHATIC_AUTO_SEND is the real deliver gate — not phatic autonomy."""
    director_start = _comp_src.find("director = CognitiveDirector(")
    orch_start = _comp_src.find("orchestrator = TurnOrchestrator(")
    assert director_start != -1 and orch_start != -1
    director_block = _comp_src[director_start:orch_start]
    orch_block = _comp_src[orch_start : orch_start + 1200]

    assert "phatic_auto_send=settings.feature_phatic_auto_send" in director_block
    assert (
        "feature_phatic_auto_send=settings.feature_phatic_auto_send" in orch_block
    )
    # Isolation: never bind auto-send kwargs from the shadow classifier flag.
    assert "phatic_auto_send=settings.feature_phatic_autonomy" not in _comp_src
    assert (
        "feature_phatic_auto_send=settings.feature_phatic_autonomy" not in _comp_src
    )


def test_composition_force_profile_when_notes_wired(_comp_src: str) -> None:
    """Option A: Director gets force flag + profiles_repo from composition."""
    director_start = _comp_src.find("director = CognitiveDirector(")
    orch_start = _comp_src.find("orchestrator = TurnOrchestrator(")
    assert director_start != -1 and orch_start != -1
    director_block = _comp_src[director_start:orch_start]
    assert (
        "force_profile_when_notes=settings.feature_force_profile_when_notes"
        in director_block
    )
    assert "profiles_repo=profiles_repo" in director_block


def test_persona_reglas_estilo_no_j2_examples_note() -> None:
    """H6.6.5: persona JSON style rules drop the (ver J.2 / examples) note."""
    import json
    from pathlib import Path

    import diana

    path = Path(diana.__file__).resolve().parent / "config" / "persona_diana.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rules = data["voz_configurada"]["reglas_estilo"]
    joined = " ".join(rules)
    assert "(ver J.2 / examples)" not in joined
    assert any("expresión característica de voz" in r for r in rules)


def test_setup_forbidden_middleware_still_accepts_behavior_kw() -> None:
    """Legacy residual: setup still passes behavior= to Forbidden (unused after H6).

    IA template deliver no longer runs in middleware; param kept for API
    stability until residual cleanup of handle_deterministic_template_escalate.
    """
    from pathlib import Path

    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    assert "ForbiddenKeywordsMiddleware(" in setup_src
    block_start = setup_src.find("ForbiddenKeywordsMiddleware(")
    block = setup_src[block_start : block_start + 350]
    # Still wired (dead for IA path); not a claim that IA auto-deliver is live.
    assert "behavior=behavior" in block





def test_composition_sandbox_wired(_comp_src: str) -> None:
    """When feature_sandbox_enabled, SandboxService + augmenter + deps are wired."""
    assert "sandbox = SandboxService() if feature_sandbox_enabled else None" in _comp_src
    assert "SandboxKnowledgeAugmenter" in _comp_src
    assert "knowledge_augmenter=" in _comp_src
    # Admin + orch + dispatcher receive sandbox
    assert "sandbox=sandbox" in _comp_src
    assert _comp_src.count("sandbox=sandbox") >= 3


def test_composition_admin_receives_staging_when_enabled(_comp_src: str) -> None:
    """H7: StagingService is flag-gated and injected into Admin with history."""
    assert (
        "from diana.application.staging_service import StagingService" in _comp_src
    )
    assert "feature_staging_enabled = settings.feature_staging_enabled" in _comp_src
    assert "if feature_staging_enabled:" in _comp_src
    assert "StagingService(" in _comp_src
    assert "staging = None" in _comp_src  # flag off path
    assert "staging=staging" in _comp_src
    assert "history=history" in _comp_src
    # Admin construction region receives both deps.
    admin_start = _comp_src.find("admin = AdminService(")
    assert admin_start != -1
    admin_block = _comp_src[admin_start : admin_start + 700]
    assert "staging=staging" in admin_block
    assert "history=history" in admin_block


def test_composition_quality_feedback_flag_wired(_comp_src: str) -> None:
    admin_start = _comp_src.find("admin = AdminService(")
    assert admin_start != -1
    admin_block = _comp_src[admin_start : admin_start + 900]
    assert (
        "feature_quality_feedback_enabled=settings.feature_quality_feedback_enabled"
        in admin_block
    )


def test_composition_dispatcher_receives_staging(_comp_src: str) -> None:
    """REQ-ADM-08: staging service is passed into build_dispatcher for queue UI."""
    disp_start = _comp_src.find("wiring = build_dispatcher(")
    assert disp_start != -1
    disp_block = _comp_src[disp_start : disp_start + 900]
    assert "staging=staging" in disp_block


def test_setup_includes_staging_router_before_callbacks() -> None:
    from pathlib import Path
    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    assert "build_staging_router" in setup_src
    assert "staging=staging" in setup_src
    # Staging router must be included before catch-all callback router.
    staging_pos = setup_src.find("build_staging_router(")
    callback_pos = setup_src.find("build_callback_router(")
    assert staging_pos != -1 and callback_pos != -1
    assert staging_pos < callback_pos


def test_setup_auth_and_admin_receive_sandbox() -> None:
    from pathlib import Path
    import diana

    root = Path(diana.__file__).resolve().parent
    setup_src = (root / "telegram" / "setup.py").read_text(encoding="utf-8")
    assert "sandbox" in setup_src
    assert "AuthMiddleware(" in setup_src
    assert "sandbox=sandbox" in setup_src
    assert "build_admin_router(" in setup_src



def test_composition_recontact_sandbox_hook(_comp_src: str) -> None:
    """RecontactService must bind is_sandbox_vip from SandboxService sessions."""
    assert "is_sandbox_vip=None" not in _comp_src
    assert "is_sandbox_vip=" in _comp_src
    assert "sandbox.is_active" in _comp_src


def test_composition_recontact_history_and_sandbox_wired(_comp_src: str) -> None:
    """Recontact owner history residual: inject history + sandbox into RecontactService."""
    start = _comp_src.find("recontact = RecontactService(")
    assert start != -1
    # Bound the constructor call block (until next top-level assignment-ish).
    block = _comp_src[start : start + 900]
    assert "history=history" in block
    assert "sandbox=sandbox" in block


# --- F5 Pool 4: memory approval / panel memory / extraction notifier wiring ---


def test_composition_memory_approval_gated(_comp_src: str) -> None:
    """F5-05 R4: the /memoria router is wired only when feature_memory_enabled
    (flag OFF → memory_approval=None, byte-identical)."""
    assert "memory_approval if settings.feature_memory_enabled else None" in _comp_src


def test_composition_profile_admin_memories_gated(_comp_src: str) -> None:
    """F5-06 R4: ProfileAdminService.memories is wired only when the memory
    feature flag is on (flag OFF → None, no 🧠 Memoria section)."""
    assert "memories=(memories_repo if settings.feature_memory_enabled else None)" in _comp_src


def test_composition_extraction_notifier_wired(_comp_src: str) -> None:
    """F5-05 A5: the post-turn MemoryExtractionService receives the owner
    notifier; the flag gate lives inside the service (disabled short-circuit)."""
    start = _comp_src.find("MemoryExtractionService(")
    assert start != -1
    block = _comp_src[start : start + 300]
    assert "notifier=notifier" in block


def test_composition_emotional_detector_flag_gated(_comp_src: str) -> None:
    """Evo-Agente A8: the emotional detector is built ALWAYS (pure constants),
    but injected into the orchestrator only when the flag is ON — flag OFF →
    emotional_detector=None → the hook is a no-op (byte-identical)."""
    assert "detector = EmotionalSignalDetector()" in _comp_src
    # Split the flag-gated expression so the assertion is NOT whitespace-exact
    # (review round 1 nit: unify with the single-line wiring style).
    assert "emotional_detector=(" in _comp_src
    assert (
        "detector if settings.feature_emotional_detector_enabled else None"
        in _comp_src
    )
    # The shadow writer repo is wired unconditionally (the hook needs it).
    assert "emotional_signal_log=emotional_signal_repo" in _comp_src


def test_composition_app_container_has_emotional_detector_field(_comp_src: str) -> None:
    """AppContainer exposes emotional_detector (wired to load_runtime_thresholds)."""
    assert "emotional_detector: EmotionalSignalDetector | None = None" in _comp_src


def test_composition_profile_synthesis_wired_to_orchestrator(
    _comp_src: str,
) -> None:
    """Orchestrator receives the profile-synthesis trigger (flag-gated, A8)."""
    assert "profile_synthesis_trigger=" in _comp_src
    assert "if settings.feature_profile_synthesis_enabled" in _comp_src


def test_composition_builds_synthesis_service_flag_gated(_comp_src: str) -> None:
    """The synthesis service + trigger are built ONLY under the flag (A8)."""
    assert "profile_synthesis_service = ProfileSynthesisService(" in _comp_src
    assert "profile_synthesis_trigger = ProfileSynthesisTriggerService(" in _comp_src
    assert "if settings.feature_profile_synthesis_enabled:" in _comp_src


def test_composition_app_container_has_synthesis_fields(_comp_src: str) -> None:
    """AppContainer exposes the two synthesis objects (None when flag off)."""
    assert "profile_synthesis_trigger: ProfileSynthesisTriggerService | None = None" in _comp_src
    assert "profile_synthesis_service: ProfileSynthesisService | None = None" in _comp_src


def test_composition_load_runtime_thresholds_reads_profile_synthesis(
    _comp_src: str,
) -> None:
    """Boot hydrate reads system_config key ``profile_synthesis`` (manual override)."""
    assert 'store.get("profile_synthesis")' in _comp_src
    assert "profile_synthesis_thresholds_loaded" in _comp_src


def test_composition_turn_classifier_wired_flag_gated(_comp_src: str) -> None:
    """Evo-Agente A8: the classifier is injected flag-gated into the orchestrator."""
    # Split the flag-gated expression (review round 1 nit — not whitespace-exact).
    assert "turn_classifier=(" in _comp_src
    assert "classifier if settings.feature_phatic_autonomy else None" in _comp_src
    # The shadow writer repo is wired unconditionally (the hook needs it).
    assert "turn_category_log=turn_category_log_repo" in _comp_src


def test_composition_mood_engine_wired_flag_gated(_comp_src: str) -> None:
    """Evo-Agente A8: the mood engine is injected flag-gated into the orchestrator."""
    assert "mood_engine=(mood if settings.feature_mood_engine else None)" in _comp_src
    assert "vip_mood_state=vip_mood_state_repo" in _comp_src


def test_composition_builds_pure_classifier_and_mood_always(_comp_src: str) -> None:
    """Fase 2/3: the pure classifier + mood engine are built ALWAYS (A8)."""
    assert "classifier = TurnClassifier(confidence_min=" in _comp_src
    assert "mood = MoodEngine(" in _comp_src


def test_composition_exposes_vip_mood_state_repo(_comp_src: str) -> None:
    """AppContainer exposes vip_mood_state_repo for the mood hook."""
    assert "vip_mood_state_repo=vip_mood_state_repo" in _comp_src
    assert "vip_mood_state_repo: SqlVipMoodStateRepo | None = None" in _comp_src


def test_composition_load_runtime_thresholds_reads_phatic_and_mood(
    _comp_src: str,
) -> None:
    """Boot hydrate reads system_config keys ``phatic_classifier``/``mood_engine``."""
    assert 'store.get("phatic_classifier")' in _comp_src
    assert 'store.get("mood_engine")' in _comp_src
    assert "phatic_classifier_thresholds_loaded" in _comp_src
    assert "mood_engine_thresholds_loaded" in _comp_src


# --- Evo-Agente Fase 5: trust budget wiring ----------------------------------


def test_composition_trust_budget_service_wired(_comp_src: str) -> None:
    """The pure TrustBudgetService is imported and constructed in build_app."""
    assert "from diana.application.trust_budget_service import (" in _comp_src
    assert "TrustBudgetService" in _comp_src
    assert "trust_budget_service = TrustBudgetService(" in _comp_src


def test_composition_trust_budget_wired_flag_gated(_comp_src: str) -> None:
    """Orchestrator/admin/profile_admin receive the service flag-gated
    (flag OFF → None → byte-identical)."""
    # Split the flag-gated expression (multiline wiring style, review nit).
    assert "trust_budget=(" in _comp_src
    assert (
        "trust_budget_service if settings.feature_trust_budget else None"
        in _comp_src
    )
    assert (
        _comp_src.count(
            "trust_budget_service if settings.feature_trust_budget else None"
        )
        >= 3
    )


def test_composition_trust_budget_repo_exposed(_comp_src: str) -> None:
    """AppContainer exposes trust_budget + vip_trust_budget_repo."""
    assert "trust_budget: object | None = None" in _comp_src
    assert "vip_trust_budget_repo: SqlVipTrustBudgetRepo | None = None" in _comp_src
    assert "vip_trust_budget_repo=vip_trust_budget_repo" in _comp_src


def test_composition_trust_budget_wired_flag_exposed(_comp_src: str) -> None:
    """Review round 2 nit: the container must expose ``trust_budget_wired`` and
    build_app must set it from ``settings.feature_trust_budget`` — otherwise
    load_runtime_thresholds cannot tell the flag apart from the always-built
    service object."""
    assert "trust_budget_wired: bool = False" in _comp_src
    assert "trust_budget_wired=settings.feature_trust_budget" in _comp_src


def test_composition_load_runtime_thresholds_reads_trust(_comp_src: str) -> None:
    """Boot hydrate reads system_config key ``trust_budget`` (manual override)."""
    assert 'store.get("trust_budget")' in _comp_src
    assert "trust_budget_thresholds_loaded" in _comp_src
    assert "trust_budget_thresholds_skipped" in _comp_src


def test_build_app_gray_zone_proposal_uses_live_catalog_provider(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fix/persona-facts-matching: the gray-zone proposal reads the SAME live
    PersonaCatalogProvider as the pipeline (panel edits + channel scoping)."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )
    monkeypatch.setenv("FEATURE_GRAY_ZONE_ENABLED", "true")
    monkeypatch.setenv("FEATURE_GRAY_ZONE_PROPOSAL_ENABLED", "true")
    monkeypatch.setenv("PERSONA_FACTS_MAX_PER_TURN", "2")

    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    proposal = app.orchestrator._gray_zone_proposal  # noqa: SLF001
    assert proposal is not None
    assert proposal._catalog_provider is app.orchestrator._catalog_provider  # noqa: SLF001


@pytest.mark.parametrize("enabled", [False, True])
def test_build_app_injects_persona_operacion_flag_and_cap(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    """feat/persona-operacion: flag (default off) and cap reach cognitive as
    plain values from composition (cognitive never imports Settings)."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )
    if enabled:
        monkeypatch.setenv("FEATURE_PERSONA_OPERACION_ENABLED", "true")
        monkeypatch.setenv("PERSONA_OPERACION_MAX_PER_TURN", "3")

    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    director = app.orchestrator._director
    assert director._feature_persona_operacion_enabled is enabled
    retriever = director._registry.resolve("knowledge.operacion")
    assert retriever._max_items == (3 if enabled else 2)
    assert retriever._provider is app.orchestrator._catalog_provider


def test_container_exposes_embedding_svc_and_policies_repo(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """hardener/persona-reglas ítem 3 (D1): main.py needs the embedder + repo."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )

    from diana.cognitive.embedding import EmbeddingService
    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    assert isinstance(app.embedding_svc, EmbeddingService)
    assert app.policies_repo is not None



@pytest.mark.parametrize("enabled", [False, True])
def test_build_app_wires_persona_semantic_shadow_only_when_flag_on(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    """hardener/persona-reglas ítem 3 (E1): flag off → no shadow object at all."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )
    if enabled:
        monkeypatch.setenv("FEATURE_PERSONA_SEMANTIC_SHADOW", "true")

    from diana.cognitive.persona_semantic import PersonaSemanticShadow
    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    shadow = app.orchestrator._director._persona_semantic_shadow
    if not enabled:
        assert shadow is None
    else:
        assert isinstance(shadow, PersonaSemanticShadow)
        assert shadow._embedder is app.embedding_svc
        assert shadow._provider is app.orchestrator._catalog_provider


@pytest.mark.parametrize("enabled", [False, True])
def test_build_app_passes_doctrine_topic_match_flag_to_policy_retriever(
    clear_settings_env: None,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    """Migración 038: FEATURE_DOCTRINE_TOPIC_MATCH_ENABLED llega al PolicyRetriever.

    El retriever es cognitivo y no lee Settings; si composition deja de pasar
    la bandera, el camino por tema queda apagado en silencio aunque el ``.env``
    la encienda. Sin la variable, el retriever arranca apagado (default OFF).
    """
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234567890:test-token-not-real")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "999001")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://diana:diana@localhost:5432/diana"
    )
    if enabled:
        monkeypatch.setenv("FEATURE_DOCTRINE_TOPIC_MATCH_ENABLED", "true")

    from diana.cognitive.retrievers.policy import PolicyRetriever
    from diana.composition import build_app
    from diana.config import Settings

    app = build_app(Settings())
    retriever = app.orchestrator._director._registry.resolve("knowledge.policy")  # noqa: SLF001
    assert isinstance(retriever, PolicyRetriever)
    assert retriever._feature_topic_match_enabled is enabled  # noqa: SLF001
    # El camino por tema necesita el repo de políticas real y el embedder.
    assert retriever._repo is app.policies_repo  # noqa: SLF001
    assert retriever._embed is app.embedding_svc  # noqa: SLF001
