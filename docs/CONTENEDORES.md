# Contenedores — dianav2 en producción

**Última verificación:** 2026-12-19 (UTC)
**Stack:** `/home/ubuntu/stacks/dianav2/` — la fuente de verdad es `compose.yaml`
**Repositorio:** `/home/ubuntu/repos/DianaV2` (rama `main`, HEAD `d7e934e`)
**Imagen en ejecución al verificar:** `dianav2-bot:20261217-d7e934e` (también guardada en `.last_successful_tag`)

El corte del host a contenedores se ejecutó el **2026-12-17 16:07 UTC**. Al 2026-12-19 el estado es:

- `dianav2-postgres`: corriendo y `healthy`.
- `dianav2-migrate`: terminó con `exit 0` (one-shot).
- `dianav2-cleanup`: corriendo (loop de limpieza cada 900 s).
- `dianav2-bot`: corriendo y `healthy`.
- `diana-bot.service` del host: `inactive` y `disabled`.
- Cron del host: sin la línea de `close_reintegration_atencion_windows.py` (retirada; la sustituye `dianav2-cleanup`).

Este documento describe cómo trabajarlo. Las reglas operativas generales de infraestructura están en `/home/ubuntu/stacks/AGENTS.md` y el uso de los scripts en `/home/ubuntu/stacks/scripts/README.md`.

## 1. Servicios, límites y healthchecks

| Servicio | Contenedor | Imagen / comando | Límites (mem / CPU / pids) | Healthcheck | Dependencias |
| --- | --- | --- | --- | --- | --- |
| `postgres` | `dianav2-postgres` | `pgvector/pgvector@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061` (pg17 fijado por digest); `postgres` con `shared_buffers=128MB`, `work_mem=8MB`, `max_connections=40` | 512m / 1.0 / 128 | `pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB`; `interval 10s`, `timeout 5s`, `retries 10`, `start_period 20s` | — |
| `migrate` | `dianav2-migrate` | `dianav2-bot:${IMAGE_TAG:-local}`; `alembic upgrade head` | 512m / 0.5 / 128 | Ninguno (one-shot; se valida `exit 0`) | `postgres` healthy |
| `cleanup` | `dianav2-cleanup` | Misma imagen; `python /usr/local/bin/dianav2-cleanup.py` | 256m / 0.25 / 128 | Ninguno (se valida corriendo) | `postgres` healthy y `migrate` completed |
| `bot` | `dianav2-bot` | Misma imagen; `python -m diana.main`; `user: "1000:1000"` | 2048m / 1.0 / 256; `stop_grace_period: 30s` | HTTP interno `http://127.0.0.1:8080/health` (`urlopen`, timeout 5 s); `interval 30s`, `timeout 10s`, `retries 3`, `start_period 60s` | `postgres` healthy y `migrate` completed |

Detalles de operación del stack:

- **Sin puertos publicados en el host**: `bot` y `postgres` solo escuchan dentro de la red bridge propia `dianav2_net` (los `8080/tcp` y `5432/tcp` que muestra `compose ps` son internos del contenedor). Nada del stack está conectado a la red `edge`.
- `restart: unless-stopped` en `postgres`, `cleanup` y `bot`; `migrate` usa `restart: "no"`.
- `init: true` en `migrate`, `cleanup` y `bot`.
- `security_opt: no-new-privileges:true` en todos los servicios y logging `json-file` con rotación `10m` x `3`.
- `cleanup.py` ejecuta la misma lógica que `scripts/close_reintegration_atencion_windows.py` (trigger `Hey, yo soy VIP!`, cierre `reintegracion_vip`), sin leer `.env`: usa `DATABASE_URL` exportado por el entrypoint desde `/run/secrets`. Corre en loop cada `CLEANUP_INTERVAL_SECONDS=900` o una sola vez con `--once`; un error transitorio no mata el loop.
- **Memoria del bot (2048m):** la medición real del proceso anterior dio RSS aproximado de 370 MB en reposo y un pico histórico `VmHWM` de **1.82 GB** durante la carga de embeddings/torch CPU. Por eso se fijó `mem_limit: 2048m` (con `memswap_limit` igual) en lugar de 1536m, para evitar OOM en el arranque en frío.

La imagen `dianav2-bot:${IMAGE_TAG:-local}` se construye desde `Dockerfile` (Python 3.12 slim fijado por digest) e incluye `tesseract-ocr` con idiomas `eng`, `osd` y `spa`, `ffmpeg`, `libgomp1` y `torch` CPU (sin paquetes CUDA). El tamaño medido en el build del 2026-12-17 fue de ~660 MB. El build es reproducible con `docker compose build` desde el stack o mediante las validaciones de `check-all.sh`.

## 2. Datos, migraciones y restore desde Supabase

Los datos se restauraron desde Supabase el **2026-12-17** (dump final del corte; los archivos están en `/home/ubuntu/backups/pre-ajuste-2026-12-17/dianav2/`):

- **38 tablas** en `public`; conteos **38/38 idénticos** contra Supabase (diff vacío y md5 de conteos iguales).
- `alembic_version = 040_approval_audio_file_id` (head; migración aditiva del 2026-12-20 sobre `pending_approvals` para `audio_file_id` y `audio_kind`, encima del restore base `039_vip_links` del 2026-12-17). `alembic current` reporta head.
- Tamaño de la base local: **61 MB**; PostgreSQL 17.12.
- Extensiones verificadas: `vector 1.0.0` en `public`, `pgcrypto 1.3` y `uuid-ossp 1.1` en `extensions`, `plpgsql 1.0` en `pg_catalog`.
- Índices HNSW verificados: `examples_embedding_idx`, `memories_embedding_idx` y `policies_embedding_idx` (`USING hnsw (embedding vector_cosine_ops)`). El dump de Supabase tenía `vector 0.8.2`; en local los índices HNSW se reconstruyeron al restaurar.
- `postgres-init.sql` (montado en `/docker-entrypoint-initdb.d/00-extensions.sql` al inicializar el volumen) crea `extensions`, `vector` en `public`, `pgcrypto` y `"uuid-ossp"` en `extensions`.

Adaptaciones del dump (reproducibles con `/home/ubuntu/stacks/dianav2/scripts/adapt_restore.py`):

- Se dumpea solo `--schema=public --no-owner --no-privileges`; los esquemas internos de Supabase (`auth`, `storage`, `realtime`, `vault`, `extensions`) no se restauran y las extensiones `supabase_vault` y `pg_stat_statements` no se instalan.
- Se quitan `CREATE SCHEMA public;` y los meta-comandos `\restrict` / `\unrestrict` de `pg_dump` 18.
- Se añaden `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public`, `pgcrypto WITH SCHEMA extensions` y `"uuid-ossp" WITH SCHEMA extensions`.
- Las sentencias `ENABLE ROW LEVEL SECURITY` se conservan; la app conecta como `diana`, owner de las tablas, y no queda bloqueada.
- El dump se obtiene con `/home/ubuntu/stacks/dianav2/scripts/dump_supabase.py`, que lee `DATABASE_URL` del `.env` del repo sin imprimir credenciales, fuerza `sslmode=require` y crea el archivo con permisos `600`.

> Para un refresh de datos desde Supabase, consulta el procedimiento del corte en `/home/ubuntu/stacks/dianav2/MIGRATION_NOTES.md` (sección 6). Ten en cuenta que ese documento describe la preparación previa al corte y algunas de sus notas de estado quedaron anteriores al 2026-12-17; la base operativa actual es la descrita aquí. Nunca uses `docker compose down -v` ni borres el volumen `pgdata`.

## 3. Montajes y persistencia

Montajes del contenedor `bot`:

- `/home/ubuntu/repos/DianaV2/runtime` ↔ `/home/ubuntu/repos/DianaV2/runtime` (`rw`, misma ruta del host): `TELETHON_SESSION_PATH`, sesión de Telethon, `tessdata`, `contract_watchdog.json`, `banderas_arranque.json`, logs y otros archivos de runtime.
- `/home/ubuntu/repos/DianaV2/runtime` ↔ `/app/runtime` (`rw`): la app instalada en `/app/src` resuelve `Path(__file__).parents[3]/"runtime"` a `/app/runtime`.
- `/home/ubuntu/.cache/huggingface` ↔ `/home/ubuntu/.cache/huggingface` (`rw`): caché de `sentence-transformers`; la imagen usa `HOME=/home/ubuntu` y `HF_HOME=/home/ubuntu/.cache/huggingface`.
- `/home/ubuntu/whisper-colab` ↔ `/home/ubuntu/whisper-colab` (`rw`, misma ruta del host): intercambio con el daemon bajo demanda de Whisper en Colab (`whisper-ondemand.service`, activo en el host); lee `url.txt`, `api_key`, `state` y escribe `start_request`. Comparte cuenta de Google y bloqueo `/home/ubuntu/freevc-colab/colab_gpu.lock` con `multibot2`.
- `./app.env` ↔ `/app/.env` (`ro`): **solo configuración no sensible**. Se monta únicamente para que `aviso_banderas` lea los nombres `FEATURE_*` del `.env`; el archivo no está dentro de la imagen.
- `./entrypoint.sh` ↔ `/usr/local/bin/dianav2-entrypoint.sh` (`ro`) para todos los servicios de la imagen `dianav2-bot`.

Montajes de base de datos:

- Volumen nombrado `pgdata` en `/var/lib/postgresql/data` (persistente, con `PGDATA=/var/lib/postgresql/data/pgdata`).
- `./postgres-init.sql` en `/docker-entrypoint-initdb.d/00-extensions.sql` (`ro`).
- Para `cleanup`: `./cleanup.py` en `/usr/local/bin/dianav2-cleanup.py` (`ro`) y el mismo `entrypoint.sh`.

No se monta el socket de Docker dentro de ningún contenedor.

## 4. Secretos y configuración

- `secrets/` tiene permisos `700` (directorio) y `600` (archivos), y se monta como Docker Compose secrets en `/run/secrets` con estos nombres: `postgres_password`, `database_url`, `telegram_bot_token`, `deepseek_api_key`, `gemini_api_key`, `telethon_api_id`, `telethon_api_hash`, `grafo_token` y `replicate_api_token` (este último opcional para el respaldo de transcripción de audio; si está vacío, opera solo Colab).
- `postgres` usa `POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password`.
- `entrypoint.sh` exporta los secretos desde `/run/secrets` a variables de entorno sin imprimir valores ni pasarlos por argumentos; exige `DATABASE_URL` y falla si no está disponible.
- `.env` y `app.env` del stack contienen **solo configuración no sensible** (interpolación de Compose, rutas, `HOME`, `HF_HOME`, `TESSDATA_PREFIX`, `DIANA_ESCALATION_LOG_PATH`, etc.). Los secretos no están en la imagen ni en el contexto de build (`Dockerfile.dockerignore` excluye `.env`, secretos, `runtime`, venvs, `.git`, tests y directorios de caché).

**Regla de seguridad:** nunca leas, imprimas, copies ni cites valores de `.env`, `app.env`, `secrets/*`, ni los incluyas en reportes, logs, commits, issues o prompts a servicios externos. No pases secretos por argv de `docker`/`docker compose`.

## 5. Operación diaria

Usa el wrapper seguro `/home/ubuntu/stacks/scripts/stackctl` (si tu sesión no tiene el grupo `docker` activo, usa `sg docker -c '...'`):

```bash
/home/ubuntu/stacks/scripts/stackctl list
/home/ubuntu/stacks/scripts/stackctl ps dianav2
/home/ubuntu/stacks/scripts/stackctl health dianav2
/home/ubuntu/stacks/scripts/stackctl logs dianav2 bot
/home/ubuntu/stacks/scripts/stackctl logs dianav2 cleanup
/home/ubuntu/stacks/scripts/stackctl logs dianav2 postgres
```

- `stackctl health dianav2` valida `dianav2-migrate` como `exited` con código 0 y el resto como `running` (y `healthy` cuando hay healthcheck).
- `restart`, `up` y `stop` son operaciones **mutantes** y requieren aprobación explícita del usuario; el wrapper pide confirmación interactiva o `--yes`. Ejemplo: `stackctl restart dianav2 bot` (solo con aprobación).
- `stackctl` rechaza `down`, `down -v`, `rm`, `--remove-orphans`, flags desconocidos, servicios no declarados y comandos arbitrarios.
- **Prohibido** ejecutar `docker compose down`, `docker compose down -v`, `docker volume rm`, `docker rm -f`, `docker system prune` ni borrar volúmenes, bases, respaldos o archivos de datos. Cualquier mutación requiere aprobación explícita.
- **Nunca** ejecutes a la vez el contenedor `dianav2-bot` y un bot/cron del host: provocaría doble polling de Telegram y doble escritura. Tampoco dupliques `dianav2-cleanup`.

## 6. Despliegue, autodeploy y rollback

### Despliegue manual versionado

```bash
/home/ubuntu/stacks/scripts/deploy.sh dianav2 [--tag <versión>] [--skip-build] [--dry-run]
```

Requiere aprobación explícita antes de ejecutarlo contra producción. El flujo de `deploy.sh` es:

1. Precheck de salud del stack actual (aborta sin cambios si no está sano).
2. Respaldo previo solo de la base de `dianav2` con `backup-databases.sh --stack dianav2`.
3. Build de la imagen con tag `YYYYMMDD-<shortsha>` del repo (o el `--tag` indicado); `migrate`, `cleanup` y `bot` comparten la misma etiqueta.
4. `docker compose up -d` con ese `IMAGE_TAG` (**nunca** `down` ni `down -v`; el volumen queda intacto y `migrate` corre como one-shot por `depends_on: service_completed_successfully`).
5. Espera a que `postgres` y `bot` estén `healthy`, `migrate` termine con `exit 0` y los contenedores usen la imagen etiquetada correcta.
6. Smoke tests locales de `dianav2`: `dianav2-bot` y `dianav2-cleanup` corriendo (con health `healthy` o sin healthcheck), `dianav2-migrate` en `exited` con código 0 y health interno del bot en `http://127.0.0.1:8080/health`.
7. Guarda el tag sano en `/home/ubuntu/stacks/dianav2/.last_successful_tag` (600), reetiqueta `dianav2-bot:local` al tag sano y aplica retención (conserva las últimas 3 etiquetas versionadas por repo, `:local`, `:latest` y la última sana).

- Si falla build, `up`, health o smoke, `deploy.sh` hace **rollback automático** a la etiqueta anterior con `IMAGE_TAG=<tag_anterior> docker compose up -d` y verifica salud/smoke.
- **Las migraciones Alembic son one-way**: el rollback restaura la imagen, pero no revierte el esquema ni los datos ya migrados.
- Los logs de despliegue quedan en `/home/ubuntu/backups/deploy/deploy-dianav2-*.log` (`700`/`600`) sin secretos. `--dry-run` solo muestra el plan.

### Auto-deploy en push

Un push a `main` de `carloostoek2/DianaV2` dispara el webhook de GitHub → Komodo Action `autodeploy` → `/home/ubuntu/stacks/scripts/autodeploy.sh dianav2 <sha>` → `/home/ubuntu/stacks/scripts/deploy.sh dianav2`:

1. Candado global con `flock` (un build a la vez).
2. Verifica rama `main` y que no haya cambios locales sin commit en archivos versionados; con `ALLOW_DIRTY=""` en `/home/ubuntu/stacks/scripts/autodeploy.conf`, si hay cambios locales **aborta sin tocar producción** y avisa por Telegram.
3. `git fetch` + `git merge --ff-only` (nunca `reset --hard` ni `force`).
4. Omite build duplicado si el mismo `HEAD` ya se desplegó.
5. Ejecuta `deploy.sh dianav2` y notifica el resultado por Telegram.

Para pausar el auto-deploy de `dianav2`, edita `ENABLED_STACKS` en `/home/ubuntu/stacks/scripts/autodeploy.conf`. **Los cambios entran por PR a `dev` y llegan a `main` con el PR de release `dev` → `main`** (ver `/home/ubuntu/stacks/FLUJO_RAMAS.md`); ese merge dispara el autodeploy a producción, así que deja el repo limpio antes de empujar.

## 7. Respaldos y restauración

- `bot-backups.timer` (systemd de usuario): diario a las **03:30 UTC** (`RandomizedDelaySec=5m`, `Persistent=true`) ejecuta `bot-backups.service` → `/home/ubuntu/stacks/scripts/backup-databases.sh`. El script respalda los cinco stacks con PostgreSQL: `promotkimi`, `promptvault`, `lucienbot`, `tg-calendar` y `dianav2`. Salida en `/home/ubuntu/backups/scheduled/` (`.sql.gz` con permisos `600`, retención por defecto de 14 días, log en `backup.log`).
- `bot-restore-test.timer`: semanal, domingo a las **04:30 UTC** (`RandomizedDelaySec=10m`, `Persistent=true`) ejecuta `bot-restore-test.service` → `/home/ubuntu/stacks/scripts/restore-test.sh`, que toma el dump más reciente por stack, levanta un Postgres temporal aislado (`--network none`, misma imagen fijada por digest) y valida la restauración; limpia contenedor, volumen temporal y archivos temporales al terminar. No toca producción.
- Antes de cambios manuales, crea o confirma un respaldo `pre-ajuste` en `/home/ubuntu/backups/pre-ajuste-<YYYY-MM-DD>/dianav2/` siguiendo `/home/ubuntu/stacks/AGENTS.md`. El respaldo del corte está en `/home/ubuntu/backups/pre-ajuste-2026-12-17/dianav2/` (`supabase_public_cutover.sql`, `supabase_public_cutover_adapted.sql`, conteos, `backup_manifest.txt`, `crontab.pre-cutover.txt` y `config/`).
- Nunca borres ni muevas respaldos sin aprobación explícita.

## 8. Validaciones y pruebas

- `/home/ubuntu/stacks/scripts/check-all.sh` ejecuta para `dianav2`: `docker compose config -q` y verificación de permisos de `secrets/` (`700`/`600`). El check funcional de calidad queda como `SKIP` con la nota de que la suite se valida en el host/build y está documentada en `MIGRATION_NOTES.md`. El script no toca contenedores en ejecución, no lee `.env`/`secrets/` y no usa `docker compose down`.
- Tests unitarios en el host (desarrollo local, sin Postgres ni Telegram en vivo):

```bash
cd /home/ubuntu/repos/DianaV2
.venv/bin/pytest tests/unit -m "not slow"
```

Baseline verificado el 2026-12-17: **5030 passed** (~29.4 s). La suite completa sin filtro se puede correr con `.venv/bin/pytest tests/unit -q`; los tests unitarios no requieren base de datos.

- Validaciones funcionales ejecutadas para el stack (detalle en `MIGRATION_NOTES.md`): restore adaptado con 0 errores, conteos 38/38 idénticos, `alembic current` = `039_vip_links`, operación de `vector <=>` y 3 índices HNSW, `cleanup.py --once` contra el Postgres local, `Settings()` y secretos presentes en el contenedor, carga offline del modelo de embeddings desde la caché HF (`HF_HUB_OFFLINE=1`, vector de 384 dimensiones) y smoke tests de `deploy.sh`.
- Reporta siempre PASS/FAIL/SKIP reales; no ocultes fallos existentes ni instales paquetes pesados o modifiques lockfiles para correr checks.

## 9. Garantía de instancia única (no escalar)

Diana corre como **un solo proceso activo**. Varios controles de concurrencia y seguridad son **process-local** (en memoria) y no son seguros con múltiples réplicas; el inventario completo está en [`docs/OPS_SINGLE_INSTANCE.md`](OPS_SINGLE_INSTANCE.md): bloqueos por chat (`ChatLockProvider`/`TurnCoordinator`), `CorrectSessionStore`, `DedupMiddleware`, `RateLimitMiddleware`, `SandboxService` y `PersonaCatalogProvider`.

El contenedor `dianav2-bot` mantiene esa garantía: **no escales réplicas** (`--scale bot=...`), no levantes una segunda instancia en otro contenedor ni en el host, y no dejes corriendo a la vez el bot del host o el cron de limpieza. Un segundo proceso implicaría doble long-polling/escritura, sesiones Correct divididas, límites y deduplicación débiles, carreras en el lock por chat y caché de persona obsoleta. `dianav2-cleanup` es un loop de limpieza separado que no hace polling de Telegram; tampoco lo dupliques.

## 10. Desarrollo local vs. producción

**Desarrollo local (venv):**

```bash
cd /home/ubuntu/repos/DianaV2
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env    # configura tus variables locales; nunca lo commitees
alembic upgrade head
python -m diana.main    # long-polling local
.venv/bin/pytest tests/unit -q
```

Requisitos: Python 3.12+ y PostgreSQL 16+ (solo para migraciones; los tests unitarios no necesitan base de datos). Esta ruta con `venv` es **solo para desarrollo local**, no para producción.

**Producción (contenedores):** corre únicamente el stack `/home/ubuntu/stacks/dianav2/`. El bot lee secretos desde `/run/secrets`, configuración no sensible desde `app.env` y monta `runtime` y la caché HF del host; no usa el `.env` del repo ni el `venv` del host. Los cambios que van a producción se hacen en la rama `main` y se despliegan con `deploy.sh` o por auto-deploy (con aprobación/coordinación). Un proceso local jamás debe apuntar a la base de producción ni ejecutarse al mismo tiempo que el contenedor.

## 11. Systemd y cron del host

- `diana-bot.service` (systemd de usuario): `inactive` y `disabled` desde el corte del 2026-12-17. No lo reactives sin aprobación explícita y sin coordinar rollback; el rollback documentado está en `MIGRATION_NOTES.md` (sección 6.6).
- Cron del usuario `ubuntu`: la línea que ejecutaba `scripts/close_reintegration_atencion_windows.py` fue retirada. No crees un cron nuevo en el host: el servicio `dianav2-cleanup` del compose hace ese trabajo cada 900 s.

## 12. Referencias

- Reglas operativas de infraestructura: `/home/ubuntu/stacks/AGENTS.md`
- Scripts de operación: `/home/ubuntu/stacks/scripts/README.md`
- Compose y notas del stack: `/home/ubuntu/stacks/dianav2/compose.yaml`, `/home/ubuntu/stacks/dianav2/MIGRATION_NOTES.md`
- Runbook de la segunda ola (cortes ejecutados): `/home/ubuntu/repos/MIGRACION_SEGUNDA_OLA_RUNBOOK.md`
- Panel y auto-deploy (Komodo): `/home/ubuntu/stacks/komodo/README.md`
- Instancia única: [`docs/OPS_SINGLE_INSTANCE.md`](OPS_SINGLE_INSTANCE.md)
- Desarrollo y flags: [`docs/README-DEV.md`](README-DEV.md)
- Estado del proyecto: [`docs/ESTADO-PROYECTO.md`](ESTADO-PROYECTO.md)
