# DianaV2 — VIP chat automation (F1 core + flag-gated F2/F3)

The product README lives at the repo root: [README.md](../README.md).

Installable `src/diana` package: env-driven Settings, PostgreSQL schema via
Alembic (migraciones; head operativo actual `039_vip_links`; ver `alembic/versions`), pure
cognitive decision pipeline, application shell (orchestrator + admin approval
gate), Behavior Engine, Learning post-turn, and **Telegram I/O** (aiogram 3
long-polling) with SQL repository adapters.

**Default runtime posture:** with **wired feature flags at default `false`**,
behavior is **supervised / F2-compatible** — VIP path does not auto-send;
delivery follows owner approve/correct unless autonomous mode is explicitly
unlocked. F2/F3 code surfaces exist; **wired** gates use Settings/env (see
table). Ops enable them gradually
(see [`.planning/quick/F3-PHASE-STATUS.md`](.planning/quick/F3-PHASE-STATUS.md)).

**Runtime state (2026-08-21):** the code defaults stay `false`, but the production
`.env` enables most surface flags (memory, gray zone, staging, sandbox, advanced
behavior, promo, recontact, persona admin, quality feedback, general mode, phatic
auto-send, link, and the evo-agente shadow flags). Still off: `FEATURE_AUTONOMOUS_MODE`
(auto-send double-gate, wired but disabled) and `FEATURE_CALIBRATION_ENABLED`. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §4 for the authoritative flag table.

## Feature flags

All listed Settings fields default to **`false`** (ops enablement is gradual;
not always-on in production). **Runtime source of truth = process Settings/env**
(`diana.config.Settings`). `system_config` may seed `FEATURE_*` keys for future
merge; those seeds are **not** live overrides today.

| Surface | Flag (Settings field / env var) | Wired? | Notes |
|---------|----------------------------------|--------|--------|
| **F2** Memory | `feature_memory_enabled` / `FEATURE_MEMORY_ENABLED` | **yes** | Gates the VIP memory repo wiring at composition root (`memory_repo=None` when off → retrievers run without VIP memory). Flag off → pipeline behaves as Fase 1/2. |
| **F2** Gray zone | `feature_gray_zone_enabled` / `FEATURE_GRAY_ZONE_ENABLED` | **yes** | Doctrine consult (`consult_doctrine`) + VIP freeze path |
| **F2** Staging | `feature_staging_enabled` / `FEATURE_STAGING_ENABLED` | **yes** | `StagingService` wired when flag on: owner correct → staging candidates; gray-zone policy rows when gray zone on. Owner DM **`/staging`**: list pending **example** candidates + inline Promote/Discard (REQ-ADM-08). Flag off → staging deps `None`, surface unavailable. No auto-promote. |
| **F2** Sandbox | `feature_sandbox_enabled` / `FEATURE_SANDBOX_ENABLED` | **yes** | Catalog (6 fixtures) + session + owner `/sandbox` commands + turn isolation (auth bypass, fixture profile inject, learning/`should_persist` skip, recontact skip). Delivery uses configured `global_mode` / `delivery_mode` (real Telegram when supervised\|autonomous). Flag off → surface unavailable. Global `global_mode=fake_delivery` remains a separate ops mode |
| **F3** Autonomous | `feature_autonomous_mode` / `FEATURE_AUTONOMOUS_MODE` | **yes** | Decider may emit `send` when flag on and autonomous score mins met; auto-**delivery** also needs autonomous mode service L1/L2 (else demote to approve) |
| **F3** Recontact | `feature_recontact_enabled` / `FEATURE_RECONTACT_ENABLED` | **yes** | Silence recontact job + cancel-on-VIP-message path |
| **F3** Promo | `feature_promo_enabled` / `FEATURE_PROMO_ENABLED` | **yes** | Non-VIP exact-match promo |
| **F3** Calibration | `feature_calibration_enabled` / `FEATURE_CALIBRATION_ENABLED` | **yes** | Threshold calibration job + threshold writes / drift alerts |
| **F3** Advanced behavior | `feature_advanced_behavior` / `FEATURE_ADVANCED_BEHAVIOR` | **yes** | Message split + human quirks when delivery context enables them |
| **Persona admin** | `feature_persona_admin_enabled` / `FEATURE_PERSONA_ADMIN_ENABLED` | **yes** | Owner `/persona` menu + "Personalidad y reglas" panel with versioned catalog (migration **017**). Flag off → panel hidden, static `persona_diana.json` remains the source. |
| **F4** Atención general | `feature_general_mode_enabled` / `FEATURE_GENERAL_MODE_ENABLED` | **yes** | Non-VIP attention channel (`channel_type=atencion`), 20 msgs/day limit, payment notice close (migrations 018–021) |
| **F5** Memoria VIP | `feature_memory_enabled` wiring + F5 services | **yes** | Backfill + post-turn extraction + approval of sensitive facts (migrations 022–023). Memory populated and maintained |
| **Evo-agente (shadow)** | `feature_emotional_detector_enabled` / `feature_profile_synthesis_enabled` / `feature_phatic_autonomy` / `feature_mood_engine` / `feature_trust_budget` | **yes** | Shadow measurement only (detector, perfil evolutivo, mood, trust budget; migrations 024–026). Miden y registran; no cambian decisiones |
| **F6** Link Lucien→Diana | `feature_link_enabled` / `FEATURE_LINK_ENABLED` | **yes** | Coordinator chat receives `[LINK] vip_kicked` → dedup by `event_id` → owner DM (Expulsar/Desactivar/Mantener). Migration **028**. Active in `.env` |
| **Feedback calidad** | `feature_quality_feedback_enabled` / `FEATURE_QUALITY_FEEDBACK_ENABLED` | **yes** | Destacar/Reprender on VIP drafts, gold/vip banks, gold-first retrieval (migration **029**). Active in `.env` |
| **Saludo puro VIP** | `feature_phatic_auto_send` / `FEATURE_PHATIC_AUTO_SEND` | **yes** | Direct send of short pure-greeting turns (else approve) |
| **Cierre silencioso** | `feature_silent_close_enabled` / `FEATURE_SILENT_CLOSE_ENABLED` (+ `silent_close_max_words` / `SILENT_CLOSE_MAX_WORDS`, default `8`) | **yes** | Farewells and bare acknowledgements are marked read and never answered (AGENTS §4.26). Closed turns write no history, no learning row, no trust event and stay out of the autonomy rate; supervised turns keep the owner queue with the "🤐 Cerrar sin responder" button, which since 2026-12-09 appears on **every** draft (the owner may close any turn: reaction only, nothing sent). Flag off → Diana answers every farewell/ack exactly as before |
| **Solo emojis** | `feature_emoji_only_silent_close_enabled` / `FEATURE_EMOJI_ONLY_SILENT_CLOSE_ENABLED` | **yes** | A burst made only of emojis (no words, no digits) always closes: read + reaction, never generated text, in every mode and without waiting for a closed conversation. Safety doors still win (upset emotion, non-low risk, unseen media, questions incl. ❓/❔/⁉); if Diana's last line was a question, the emoji is treated as its answer and keeps the normal flow. Flag off → emojis go back to the normal pipeline |
| **Solo stickers** | `feature_sticker_only_silent_close_enabled` / `FEATURE_STICKER_ONLY_SILENT_CLOSE_ENABLED` | **yes** | A burst made only of bare `[sticker]` tags (or stickers + emojis, no words) always closes: read + reaction, in every mode. A sticker carries no caption and the model cannot see what it depicts, so any written reply would be blind; `media_unverified` does not block the close (a close writes nothing) and the question exception does not apply (a sticker cannot answer one). Flag off → stickers go back to the normal pipeline |
| **Reacción al silencio** | `feature_silent_close_reaction_enabled` / `FEATURE_SILENT_CLOSE_REACTION_ENABLED` (+ `silent_close_reaction_emoji` / `SILENT_CLOSE_REACTION_EMOJI`, default `❤`) | **yes** | After a real silent close (autonomous, sandbox, emoji-only, sticker-only or the owner's "cerrar sin responder"), Diana leaves a reaction with her personal Telethon session. Best-effort: a refused reaction leaves the close intact. Needs `TELETHON_*`; not a message — no history, no scoring, no trust event |
| **Privacidad PII** | `feature_pii_masking_enabled` / `FEATURE_PII_MASKING_ENABLED` | **no** | Masks emails, phones, cards (Luhn), @handles, URLs at the LLM boundary and restores echoed placeholders on replies. Default **true** (privacy-first, transparent); disable only for debugging |

**Freeze** is implemented on the gray-zone / freeze path (middleware + Behavior
delivery hard-check). **Traceability (Anexo T)** is available for the owner DM:
`/turnos`, `/traza` (migration `005_trace_timings`, `AdminTraceService`).

## Requirements

- Python **3.12+**
- PostgreSQL **16+** (for migrations only; unit tests do not need a DB)

## Producción en contenedores

> **Nota:** las secciones `Setup` y `Run` de este documento son para desarrollo local con `venv`; no son el procedimiento de producción. Producción corre en contenedores Docker en `/home/ubuntu/stacks/dianav2/`.

- **Servicios:** `postgres` (pgvector/pgvector pg17 fijado por digest), `migrate` one-shot (`alembic upgrade head`), `cleanup` (loop cada 900 s que sustituye al cron del host) y `bot` (`python -m diana.main`), en la red privada `dianav2_net` y sin puertos publicados en el host.
- **Operación diaria:** `/home/ubuntu/stacks/scripts/stackctl list|ps|health|logs dianav2 [...]` (usa `sg docker -c '...'` si tu sesión no tiene el grupo `docker` activo). `restart`, `up` y `stop` son operaciones mutantes y requieren aprobación explícita; nunca uses `docker compose down`, `down -v`, `docker volume rm`, `docker rm -f` ni `prune`.
- **Despliegue:** `/home/ubuntu/stacks/scripts/deploy.sh dianav2 [--tag <versión>] [--skip-build] [--dry-run]` (requiere aprobación). Los merges del PR de release a `main` disparan el webhook de GitHub → Komodo → `autodeploy.sh dianav2` → `deploy.sh`; si hay cambios locales sin commit en archivos versionados, el autodeploy aborta. Las migraciones son one-way y el rollback restaura la imagen, no el esquema ni los datos. Flujo de ramas: `/home/ubuntu/stacks/FLUJO_RAMAS.md`.
- **Instancia única:** producción es un solo contenedor `dianav2-bot`; no escales réplicas ni levantes una segunda instancia (ver [docs/OPS_SINGLE_INSTANCE.md](OPS_SINGLE_INSTANCE.md)).
- **Documentación completa:** [docs/CONTENEDORES.md](CONTENEDORES.md), reglas de infraestructura en `/home/ubuntu/stacks/AGENTS.md` y uso de scripts en `/home/ubuntu/stacks/scripts/README.md`.

## Setup

> **Solo desarrollo local:** este `Setup` con `venv` no se usa en producción. Producción corre en contenedores; consulta la sección «Producción en contenedores».

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env with real secrets — never commit .env
```

## Configuration

All secrets come from environment variables (see `.env.example`).

Required:

- `TELEGRAM_BOT_TOKEN`
- `OWNER_TELEGRAM_ID`
- `DATABASE_URL` — async form, e.g. `postgresql+asyncpg://user:pass@localhost:5432/diana`

**Never commit real tokens or owner IDs.**

## Run (long-polling)

> **Solo desarrollo local:** este `Run` con `venv` no es el arranque de producción. En producción el bot corre en el contenedor `dianav2-bot`; consulta la sección «Producción en contenedores».

```bash
export DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/diana
alembic upgrade head
python -m diana.main
# or: python -c "from diana.main import main; main()"
```

On startup the process:
1. Loads `forbidden_keywords` from `system_config`
2. Boot-loads calibrated evaluation thresholds into `RuntimeThresholds` (`load_runtime_thresholds`)
3. Runs **safe recovery**: expires mid-flight `delivering` + recoverable pending
   (re-notify owner; **never** silent VIP re-send / auto-approve)
4. Starts aiogram long-polling

**Ops assumption:** single active bot process. Multi-instance polling / multi-writer
CAS for delivery rows is **out of scope** for default deploy (see
[docs/OPS_SINGLE_INSTANCE.md](docs/OPS_SINGLE_INSTANCE.md)).
Process-local inventory (chat locks, CorrectSession, dedup, rate-limit):
[docs/OPS_SINGLE_INSTANCE.md](docs/OPS_SINGLE_INSTANCE.md).

## Tests

```bash
# Full unit suite (no Postgres, no live Telegram)
.venv/bin/pytest tests/unit -q

# Purity gates
.venv/bin/pytest tests/unit/cognitive/test_import_purity.py \
  tests/unit/application/test_application_import_purity.py \
  tests/unit/behavior/test_behavior_import_purity.py -q
```

Unit tests freeze contracts and use FakeLLM / FakeTelegramActuator / MagicMock
Bot only — never live API or Telegram. Postgres is not required for the unit suite.

Layer purity: `cognitive` / `application` / `behavior` / `learning` must not import
`aiogram`. Telegram adapters live under `diana.telegram`.

## Migrations

`DATABASE_URL` is **required**. Alembic fails loud if it is unset (no silent
fallback to placeholder credentials in `alembic.ini`).

```bash
export DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/diana
alembic upgrade head
```

El esquema evoluciona mediante migraciones Alembic (el head operativo actual es
`039_vip_links`; ver `alembic/versions`). La descripción histórica por fases
incluye F1 foundation, F2 knowledge / freeze / trace timings, F3
flags·thresholds·auto_send·recontact/promo·calibration·owner marks, runtime
timers, business connections, persona versions, F4 attention channel, F5 memory
state columns, evo-agente tables, ephemeral events, link events y feedback
quality. Consulta `alembic/versions/` y los modelos ORM para el conjunto
autoritativo de tablas (no fijes un conteo de tablas).
Las semillas incluyen llaves no sensibles de `system_config` (`global_mode`,
`forbidden_keywords`, `eval_thresholds`, feature flags en false por defecto,
etc.). La extensión `pgcrypto` se crea en el upgrade y se conserva
intencionalmente en el downgrade (recurso compartido a nivel de base).

## Docs

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — consolidated architecture guide (layers, modules, flows, flags, schema, stack, ADRs)
- [`docs/ESTADO-PROYECTO.md`](docs/ESTADO-PROYECTO.md) — current system state and real pending items
- [`docs/INFORME_AUDITORIA.md`](docs/INFORME_AUDITORIA.md) — code ↔ requirements audit
- [`docs/MVP_COMPONENT_DESIGN.md`](docs/MVP_COMPONENT_DESIGN.md) — F1 component guide
- [`docs/SPEC-1.1.md`](docs/SPEC-1.1.md) — F1 technical design
- [`docs/SPEC-FASE2.md`](docs/SPEC-FASE2.md) — Fase 2 (memory, gray zone, staging, sandbox)
- [`docs/SPEC-FASE3.md`](docs/SPEC-FASE3.md) — Fase 3 (autonomous, recontact, promo, calibration, advanced behavior)
- [`docs/ANEXO_T-TRAZABILIDAD.md`](docs/ANEXO_T-TRAZABILIDAD.md) — owner DM traceability (implemented)
- [`.planning/quick/F3-PHASE-STATUS.md`](.planning/quick/F3-PHASE-STATUS.md) — F3 implementation status + flag ops order
- [`docs/OPS_SINGLE_INSTANCE.md`](docs/OPS_SINGLE_INSTANCE.md) — single-process ops assumption
- [`docs/CONTENEDORES.md`](CONTENEDORES.md) — operación en producción con contenedores (servicios, datos, despliegue, respaldos y seguridad)
- [`docs/MINIBOT_HARNESS.md`](docs/MINIBOT_HARNESS.md) — harness de pruebas externo (userbot Telethon) contra el sandbox
- [`docs/PRODUCT_OWNER_ADMIN_SANDBOX.md`](docs/PRODUCT_OWNER_ADMIN_SANDBOX.md) — owner admin, real VIP facts/notes, sandbox fixtures (**implemented**; product source of truth)
- [`AGENTS.md`](AGENTS.md) — hard module limits for agents

## Locked contracts

| Contract | Rule |
|----------|------|
| `EvaluationProfile` | Exactly 7 floats; no single score / confidence |
| `Decision.action` | `approve` \| `escalate` \| `consult_doctrine` \| `send` — Decider emits `send` when autonomous **flag + mins** met; auto-**delivery** only if autonomous mode service L1/L2 enable (else demote to approve) |
| Schema | Migraciones Alembic (head operativo actual `039_vip_links`; ver `alembic/versions`) |
| Secrets | Env only; not in seed or repo |
| Feature flags | Default **`false`** in Settings/env (runtime SoT). Every Settings flag is a live gate — surfaces appear only when their flag is on |
