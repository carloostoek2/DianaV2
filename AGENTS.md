
## Flujo de ramas (obligatorio)

Doc completo: `/home/ubuntu/stacks/FLUJO_RAMAS.md`.

- `dev` es la rama de integración. Cada cambio va en su propia rama desde `dev`
  (`feat/…`, `fix/…`, `docs/…`, `chore/…`, `refactor/…`), commit convencional,
  push de ESA rama y PR contra `dev` (squash merge).
- Prohibido pushear directo a `dev` o a `main`: GitHub lo rechaza (rama protegida)
  y el hook local `pre-push` lo bloquea. No trabajes en `main`.
- `main` es producción: solo entra por PR `dev` → `main` (release, merge commit);
  ese merge dispara el auto-deploy. Hotfix: rama desde `main`, PR a `main`, y
  back-merge a `dev`.
- Antes de mergear un PR: CI verde y revisión registrada en el PR con veredicto
  (en Claude Code, `/revisar-pr`). Herramientas: `scripts/nueva-rama.sh`,
  `scripts/cerrar-pr.sh` en `/home/ubuntu/stacks/scripts/`.

---

AGENTS.md — Límites de módulo y flujos vivos (v1.3)

Diana Business Bot / Sistema de Automatización de Chats VIP

Campo Valor
Nivel Operación para agentes de desarrollo (humanos o IA)
Basado en REQUERIMIENTOS.md v2.1 + SPEC-1.1.md v1.5 + SPEC-FASE2.md v2.1 + SPEC-FASE3.md v3.0 + SPEC-FASE6 + SPEC-FEEDBACK
Audiencia Chat con el usuario: dueño/a de producto. Cuerpo técnico de este doc: agentes de código y revisores.
Versión 1.3 — Fase 3 (Producto Completo) + regla de comunicación con producto
Idioma Español

---

PRIORITARIO 1: Nunca leer logs de conversaciones A menos que la dueña lo solicita explícitamente. 


0. Comunicación con el usuario (obligatorio)

El interlocutor del chat **no es un desarrollador**: es el **dueño o dueña de producto** (quien opera el negocio, el bot y las decisiones de control). Toda la comunicación **agente ↔ usuario** (explicaciones, avances, dudas, opciones, resúmenes, errores, riesgos y pedidos de confirmación) debe usarse con **nivel técnico medio-bajo**, lenguaje **claro y práctico**.

0.1 Principio

Hablar de **qué pasa en el producto**, **qué gana o pierde el negocio**, **qué control tiene la dueña**, y **qué hay que decidir**. No hablar como a un equipo de ingeniería.

0.2 Cómo debe sonar el chat

· Frases cortas, concretas, orientadas a la decisión o al resultado.
· Explicar con el mundo real del producto: VIP, Telegram, aprobación, corrección, sandbox, modo autónomo, recontacto, promo, “el bot manda solo o espera OK”.
· Si aparece un concepto técnico inevitable, **traducirlo en una frase** al impacto de producto (ej. no “middleware fail-closed”: “si no podemos confirmar el estado, por seguridad no mandamos el mensaje”).
· Las preguntas al usuario se formulan en lenguaje de negocio/producto, no de implementación.
· Resumir avances como “qué cambió para ti / para el VIP / para el control”, no como lista de módulos.
· Ante un error o bloqueo: qué falló en la práctica, qué se puede hacer ahora, y si hace falta una decisión de la dueña.

0.3 Qué evitar en el chat (salvo que el usuario lo pida)

· Jerga de implementación sin traducción: pipeline, middleware, DI, purity, locks, migraciones, firmas de funciones, paths de archivos como eje del mensaje.
· Menús largos de opciones técnicas o “enfoques de arquitectura” cuando basta una recomendación práctica.
· Asumir que el usuario lee código, specs o PRs.
· Respuestas que suenen a code review o a clase de ingeniería.

0.4 Qué NO cambia esta regla

· El **código**, tests, commits, nombres de archivos, comentarios de código y docs técnicos de diseño **siguen siendo técnicos** y en el idioma/convención del artefacto (por defecto inglés en código; este AGENTS.md y specs de producto en español según corresponda).
· Los **límites de módulo y flujos canónicos** de las secciones siguientes siguen siendo de cumplimiento estricto para quien implementa.
· Si el usuario **pide explícitamente** detalle técnico, se puede subir el nivel solo en esa respuesta o tramo.

0.5 Autocomprobación antes de enviar un mensaje al usuario

1. ¿Lo entendería alguien que maneja el producto pero no programa?
2. ¿Queda claro el impacto en VIP / dueña / control / riesgo?
3. ¿La pregunta (si hay) se puede responder sin saber de código?
4. Si usé un término técnico, ¿lo traduje al efecto práctico?

Si alguna respuesta es “no”, reescribir el mensaje antes de enviarlo.

0.6 Entorno de producción en contenedores (reglas operativas)

Desde el corte del 2026-12-17, Diana corre en producción en contenedores Docker dentro de `/home/ubuntu/stacks/dianav2/` (fuente de verdad: `compose.yaml`). El bot (`dianav2-bot`), PostgreSQL con pgvector (`dianav2-postgres`), las migraciones one-shot (`dianav2-migrate`) y la limpieza de ventanas VIP (`dianav2-cleanup`) operan como servicios del stack, en la red privada `dianav2_net` y sin puertos publicados en el host. El bot y el cron del host quedaron deshabilitados/retirados.

- **Operación:** usa `/home/ubuntu/stacks/scripts/stackctl` (`list`, `ps dianav2`, `health dianav2`, `logs dianav2 [servicio]`) o `sg docker -c '...'` si tu sesión no tiene el grupo `docker` activo. `restart`, `up` y `stop` son mutantes y requieren aprobación explícita del usuario.
- **Prohibiciones:** nunca ejecutes `docker compose down`, `docker compose down -v`, `docker volume rm`, `docker rm -f` ni `prune`; no borres volúmenes, bases, respaldos ni archivos de datos. No modifiques producción sin aprobación explícita.
- **Secretos:** nunca leas, imprimas, copies ni cites valores de `.env`, `app.env` ni `secrets/*`; no los pongas en reportes, logs, commits, issues ni prompts externos. Los secretos viven en `/run/secrets` y los exporta `entrypoint.sh`; `.env` y `app.env` son solo configuración no sensible.
- **Instancia única:** Diana corre como un solo proceso activo (`dianav2-bot`). No escales réplicas, no levantes un segundo bot/contenedor y no ejecutes a la vez el contenedor y el bot/cron del host (doble polling/escritura). Ver `docs/OPS_SINGLE_INSTANCE.md`.
- **Despliegue y auto-deploy:** `/home/ubuntu/stacks/scripts/deploy.sh dianav2 [--tag <versión>] [--skip-build] [--dry-run]` requiere aprobación; respalda la DB, construye con tag, levanta sin `down`, valida salud/smoke y hace rollback a `.last_successful_tag`. Los cambios entran por PR a `dev` y llegan a `main` con el PR de release `dev` → `main` (ver «Flujo de ramas»); el merge a `main` dispara GitHub → Komodo → `autodeploy.sh dianav2` → `deploy.sh`. Si hay cambios locales sin commit en archivos versionados, el autodeploy aborta, así que deja el repo limpio antes de empujar. Las migraciones Alembic son one-way: el rollback restaura la imagen, no el esquema ni los datos. Pausa el auto-deploy editando `ENABLED_STACKS` en `/home/ubuntu/stacks/scripts/autodeploy.conf`.
- **Respaldos:** antes de cambios manuales, confirma/crea un respaldo `pre-ajuste` en `/home/ubuntu/backups/pre-ajuste-<YYYY-MM-DD>/dianav2/`. `bot-backups.timer` corre diario 03:30 UTC y `bot-restore-test.timer` semanal domingo 04:30 UTC; `backup-databases.sh` cubre `dianav2`. Nunca borres ni muevas respaldos sin aprobación.
- **Validaciones y tests:** `/home/ubuntu/stacks/scripts/check-all.sh` valida `compose config` y permisos de secretos; la suite unitaria del host es `.venv/bin/pytest tests/unit -m "not slow"` (desarrollo local, sin DB ni Telegram en vivo). Reporta PASS/FAIL/SKIP reales; no instales paquetes pesados ni modifiques lockfiles para correr checks.
- **Referencias:** `docs/CONTENEDORES.md` (operación completa), `/home/ubuntu/stacks/AGENTS.md` (reglas de infraestructura), `/home/ubuntu/stacks/scripts/README.md`, `/home/ubuntu/repos/MIGRACION_SEGUNDA_OLA_RUNBOOK.md` y `/home/ubuntu/stacks/komodo/README.md`.

Esta sección es operativa y no modifica los límites de módulo ni los flujos canónicos de las secciones siguientes.

---

---

1. Propósito de este documento

Este archivo define límites duros de módulo y flujos canónicos que ningún agente (humano o IA) puede violar al modificar el código. También fija cómo debe hablar el agente con el dueño de producto (sección 0).

Su objetivo es proteger las propiedades arquitectónicas críticas del sistema, respetando el carácter incremental por fases (Fase 1, 2 y 3), y que las conversaciones de trabajo sean útiles para quien decide el producto.

Principios rectores (no negociables):

1. El Director es 100 % determinista y nunca pregunta a un LLM “qué hacer”.
2. Cada componente cognitivo responde una sola pregunta.
3. El Behavior Engine está fuera de la cognición.
4. El aprendizaje es siempre post-turno y controlado (Staging Area).
5. Existe anti-contaminación total entre la Memoria de un VIP y el banco de ejemplos.
6. Toda decisión es reconstruible a partir de objetos persistidos.
7. El Turn Coordinator garantiza la serialización por chat (REQ-NFR-02).

Regla de oro: Todos los nuevos comportamientos de Fase 3+ están envueltos en feature flags (FEATURE_AUTONOMOUS_MODE, FEATURE_RECONTACT_ENABLED, FEATURE_PROMO_ENABLED, FEATURE_CALIBRATION_ENABLED, FEATURE_ADVANCED_BEHAVIOR, FEATURE_GENERAL_MODE_ENABLED, FEATURE_LINK_ENABLED, FEATURE_QUALITY_FEEDBACK_ENABLED, FEATURE_SANDBOX_AUTO_SEND, FEATURE_GRAY_ZONE_PROPOSAL_ENABLED, FEATURE_AUTONOMY_READINESS_ENABLED con sus derivados FEATURE_AUTONOMY_COINCIDENCE_ENABLED, FEATURE_AUTONOMY_QUALITY_ENABLED, FEATURE_AUTONOMY_RECOMMENDATION_ENABLED, FEATURE_IMAGE_VISION_ENABLED, FEATURE_VIDEO_VISION_ENABLED, FEATURE_AUDIO_TRANSCRIPTION_ENABLED, FEATURE_SILENT_CLOSE_ENABLED, FEATURE_EMOJI_ONLY_SILENT_CLOSE_ENABLED, FEATURE_STICKER_ONLY_SILENT_CLOSE_ENABLED, FEATURE_SILENT_CLOSE_REACTION_ENABLED, y los flags de evolución de agente). Si un flag está desactivado, el sistema se comporta como en la fase anterior. Excepción documentada: los eventos temporales no tienen flag (siempre cableados).

Regla de PRIORIDAD — feature flags en el .env real (fija desde 2026-09-02, obligatoria para toda implementación):

1. Todo flag que se implemente DEBE escribirse de forma explícita en el `.env` real con su valor (`true`/`false`) y un comentario de intención (VIVO / SHADOW / kill-switch). El default de `Settings` (false) es SOLO la red de seguridad de un entorno fresco o roto; nunca es el estado operativo ni excusa para omitir el flag del `.env`.
2. Un comportamiento implementado para estar VIVO se enciende al implementarlo: `flag=true` en el `.env` en el MISMO cambio. "Queda apagado por default" NO es un estado válido para una feature terminada que debe operar.
3. Si un flag se deja en `false` (shadow/medición, no listo, o kill-switch conservador), el `.env` lleva comentario que diga POR QUÉ está off, se reporta a la dueña en el mismo cambio y se pregunta EXPLÍCITAMENTE si se quiere encender en ese momento. Nunca en silencio.
4. Si el flag que queda en `false` es una **bandera núcleo** (una que, apagada, cambia algo que el negocio recibe o que la dueña controla), además del comentario se declara el apagado en `src/diana/config/banderas_nucleo.py` con **motivo, fecha y condición para reactivarla**. Ese archivo es la fuente de verdad de los apagados a propósito: alimenta el aviso de arranque y el bloque `flags` de `/health`. Una bandera núcleo apagada sin declarar produce una advertencia al arrancar y un mensaje a la dueña; declararla es lo que silencia ese aviso. El catálogo clasifica TODAS las banderas de `Settings` (núcleo, o excluida con motivo), y una prueba lo exige.
5. Origen de la regla: HistoryReimportJob (re-import de historial pre-existente de VIPs registrados antes del seed fix, 1 VIP/hora vía Telethon) se implementó sin flag en el `.env` → quedó apagado por el default y nadie lo reportó. Los VIPs con historial real escaso (p. ej. Alfonso: 5 mensajes `role='vip'`) nunca recibieron su historial completo ni re-backfill, mientras la dueña asumía que el trabajo corría.

---

2. Mapa de módulos y límites duros (Actualizado con Fase 3)

2.1 Capas y responsabilidad exclusiva

Capa / Módulo Pregunta que responde Puede hacer Nunca puede hacer
Telegram Layer (telegram/) ¿Cómo entro y salgo de Telegram? Recibir updates, enviar mensajes, middlewares de short-circuit Decidir qué decir, invocar LLM, escribir en tablas de conocimiento
Turn Coordinator (application/turn_coordinator.py) ¿Qué turno está vivo? Serializar por chat_id, gestionar la máquina de estados del Turn, cancelar entregas obsoletas Decidir qué decir, invocar LLM, tocar memoria persistente
Application Services (application/) ¿Qué caso de uso es este? Orquestar Orquestador, Admin, Sandbox, Recontact, Promo, Calibration Contener lógica cognitiva, generar texto, evaluar
Cognitive Core (cognitive/) ¿Qué decisión tomar? Ejecutar el pipeline Director → … → Decisor Conocer aiogram, enviar mensajes, escribir en Staging, decidir delays
Capability Registry + Retrievers (cognitive/retrievers/) ¿Qué sabemos sobre X? Devolver conocimiento estructurado filtrado Mezclar tipos de conocimiento, devolver Memoria de otro VIP, decidir si se usa o no
Behavior Engine (behavior/) ¿Cómo se actúa el mensaje? Delay, read, typing, send, cancel, FakeDelivery, split messages, human quirks Generar texto, decidir acción, invocar Analista/Generador
Learning (learning/) ¿Qué aprendimos de este turno? Extraer candidatos, escribir en Staging, destilar políticas, actualizar métricas, calibrar umbrales Ejecutarse durante el pipeline de decisión, promover automáticamente a banco vivo
LLM Provider (llm/) ¿Cómo hablo con el modelo? generate y generate_structured Contener prompts de negocio, decidir umbrales, conocer VIP
Infrastructure / Persistence ¿Cómo guardo y recupero datos? Repositorios, sesiones, migraciones Contener lógica de negocio o cognitiva
Jobs (jobs/) ¿Qué tareas periódicas ejecutar? Recontacto, purga de trazas, calibración, métricas Interferir con el pipeline de turnos en curso

2.2 Reglas de dependencia (dirección permitida)

```
Telegram Layer → Turn Coordinator → Application Services → Cognitive Core
                                                        ↘ Behavior Engine
Application Services → Learning (solo post-turno)
Application Services → Jobs (programación)
Cognitive Core       → Capability Registry → Retrievers → Persistence
Cognitive Core       → LLM Provider
Behavior Engine      → Telegram Layer (solo para I/O)
Learning             → Persistence
Jobs                 → Application Services (Recontact, Calibration, Promo)
```

Prohibido:

· Cognitive Core importar cualquier cosa de telegram/ o behavior/
· Behavior Engine importar Analista, Generador, Evaluador o Decisor
· Learning ser llamado desde dentro del Director o del pipeline de decisión
· Cualquier Retriever importar otro Retriever de tipo distinto
· By-passear el Turn Coordinator
· Jobs ejecutar lógica cognitiva o de decisión directamente (debe delegar en Application Services)

---

3. Flujos canónicos (clasificados por Fase)

🔵 [FASE 1 — MVP Supervisado] Flujos ACTIVOS

· 4.1 Turno VIP normal (pipeline completo → approve/escalate)
· 4.2 Short-circuit de escalación determinística
· 4.3 Cancelación por mensaje nuevo

🟢 [FASE 2 — MVP+] Flujos ACTIVOS (con flags)

· 4.4 Turno VIP con recuperación de memoria (FEATURE_MEMORY_ENABLED)
· 4.5 Zona Gris (FEATURE_GRAY_ZONE_ENABLED) — ver flujo canónico abajo
· 4.6 Corrección → Staging (FEATURE_STAGING_ENABLED)
· 4.7 Sandbox (FEATURE_SANDBOX_ENABLED)
· 4.20 Sandbox test window — envío directo e instantáneo (FEATURE_SANDBOX_AUTO_SEND)

4.5 Zona Gris — regla viva → regen del mismo turno → aprobación (FEATURE_GRAY_ZONE_ENABLED)

```
Decisor emite action = "consult_doctrine"
  → GrayZoneService.create_query()
      → gray_zone_queries status = 'open'
      → VIP/Atención congelado (VIP: frozen_until; Atención: query open|awaiting_send)
      → [Opcional FEATURE_GRAY_ZONE_PROPOSAL_ENABLED] GrayZoneProposalService genera
        una PROPUESTA (regla propuesta + respuesta sugerida + alcance sugerido) usando
        contexto general restringido (policies scope=all + examples gold + catálogo de
        persona) como PRÉSTAMO TEMPORAL: solo lectura, nada se persiste en
        memorias/ejemplos/perfil ni en el contexto base del pipeline. Fail-open: si la
        generación falla o excede timeout (5–10s), se sigue con el DM sin propuesta.
      → DM a la dueña: mensaje ORIGINAL del turno (texto del VIP/Atención + borrador
        sugerido) claramente identificado como CONTEXTO; después, si hay propuesta,
        bloque "Propuesta del sistema" (regla propuesta + respuesta sugerida, rotulado
        como sugerencia, no instrucción)
      → Teclado (con propuesta): 💡 Usar regla propuesta | 📝 Escribir regla | ⚠️ Escalar
      → Teclado (sin propuesta / flag OFF): 📝 Escribir regla | ⚠️ Escalar
        (NO hay "✅ Usar borrador")
  → Dueña elige:
      a) 💡 Usar regla propuesta → la regla propuesta entra como rule_text del MISMO
         camino regla→regen→aprobación (nunca directo; el botón adopta la REGLA, no el
         mensaje) + alcance Solo este VIP / A todos
      b) 📝 Escribir regla → sesión de texto libre (flujo actual)
      c) ⚠️ Escalar → cierra sin regla
  → AdminService.resolve_doctrine_rule_and_enqueue(...):
      1. Persistencia VIVA en policies (is_active=true; scope vip|all + vip_id)
         — SIN staging_candidates en este happy path
      2. Regen del MISMO turno vía Director.handle_turn(..., knowledge_overrides)
         — force-inject de la regla en knowledge.policy (no depender solo del PolicyRetriever)
         — Decisor sigue decidiendo la acción tras el inject
      3. Si regen ok (borrador no vacío, acción ≠ consult_doctrine):
         → create_supervised_delivery_from_gray_zone(draft_override=borrador_regenerado)
         → GRAY_ZONE → PENDING_APPROVAL
         → query status = 'awaiting_send'  (NO descongela)
         Nota: acción = escalate por riesgo/frustración del mensaje ORIGINAL
         (risk_high / frustracion_directa) CON borrador válido NO es fallo:
         la regla se aplicó y el borrador regenerado va a la cola de la dueña
         (ella aprueba/corrige/escala). Solo escalate por SAFETY del borrador
         regenerado (safety_below_threshold) es fail-closed.
      4. Si regen falla / vuelve consult_doctrine / borrador vacío / escalate
         por safety del borrador regenerado:
         → desactivar la policy que se acaba de insertar; query sigue 'open'; freeze retenido;
           avisar a la dueña → el caso VUELVE a resolución de zona gris (query 'open' +
           freeze + DM de doctrina vigente: la dueña puede reintentar con otra regla,
           con la propuesta, o escalar). NUNCA se auto-aplica una regla que el regen
           no pudo aplicar, ni se descongela, ni se envía el borrador fallido.
      5. Si falla crear aprobación / ChatLockTimeout:
         → reopen a 'open' si hace falta; freeze retenido; policy puede quedar viva; error reintentable
  → Cola normal de la dueña: Aprobar / Corregir / Escalar sobre el BORRADOR regenerado
  → Si Aprobar + BehaviorEngine.deliver() exitoso:
      → close_awaiting_send(unfreeze=True) → query 'resolved' + descongelar
  → Si Escalar/descartar desde doctrina o desde la cola de aprobación:
      → liberar freeze + cerrar query; la policy viva SE CONSERVA (salvo fallo de regen que ya la desactivó)
  → SI la dueña no responde en GRAY_ZONE_TIMEOUT_HOURS (default 24h):
      → expire solo queries status='open' (NO expire awaiting_send)
      → usa query.draft original → supervisión o escalate (legado; no es el narrative regla→regen)
```

Invariantes: la dueña escribe norma de negocio, no el mensaje al VIP; la propuesta del sistema es **solo sugerencia** (nunca se aplica sola, nunca salta la regeneración ni la cola de aprobación); el contexto general de la propuesta es un préstamo temporal sin escrituras ni contaminación (memorias/ejemplos/perfil/pipeline base intactos); si el regen no logra aplicar la regla, el caso permanece en resolución de zona gris (fail-closed, reintentable); Learning no participa en el resolve; Cognitive no importa telegram/behavior; Staging sigue siendo el camino de correcciones (FEATURE_STAGING_ENABLED), no del resolve de zona gris; la propuesta no toca umbrales ni gates (incidente de calibración).

🟠 [FASE 3 — Producto Completo] Flujos ACTIVOS (con flags)

4.8 Turno VIP en modo autónomo (FEATURE_AUTONOMOUS_MODE)

```
business_message
  → TurnCoordinator (igual)
  → Director (pipeline completo)
  → Decisor (orden actualizado: seguridad → zona gris → risk alto → ...):
      - Si safety baja → escalate
      - Si needs_policy + sin política → consult_doctrine
      - Si risk=alto → escalate
      - Si modo autónomo activo Y umbrales superados → send
      - Si modo autónomo activo pero umbrales no superados → approve (fallback)
      - Si no → approve
  → Si action = "send":
      → Si el turno trae media sin describir → NO se envía: cola de la dueña
        (reason media_vision_unverified; ver §4.22)
      → BehaviorEngine.deliver() directamente
      → Notificación a la dueña (si alguna dimensión está cerca del umbral)
      → Learning post-turno (registra traza, Staging si corrección posterior)
  → Si action = "approve":
      → Flujo supervisado normal
  → Si action = "consult_doctrine" o "escalate":
      → Flujos de Fase 2
```

4.9 Recontacto por silencio (FEATURE_RECONTACT_ENABLED)

```
Job programado (ej. cada hora):
  → RecontactService.get_due_vips()  # VIPs inactivos > N días
  → Para cada VIP:
      → RecontactService.execute_recontact(vip_id)
          → Director (pipeline reducido):
              - NO pasa por Analista ni Planificador
              - Recupera memory y policy (si las hay)
              - Genera mensaje con plantilla base + personalización
              - Evaluador (umbrales más laxos)
              - Decisor (solo send o approve, nunca consult_doctrine/escalate)
          → Si send → BehaviorEngine.deliver()
          → Si approve → cola de aprobación de la dueña
      → Programar próximo recontacto
```

Invariante: No se programa recontacto si el VIP está congelado, en pausa o con aprobación pendiente.

4.10 Promo no-VIP (FEATURE_PROMO_ENABLED)

```
business_message de no-VIP (no está en allowlist)
  → Middleware de auth detecta no-VIP
  → PromoService.match_trigger(texto)
  → Si match:
      → PromoService.execute_promo(chat_id, trigger)
          → BehaviorEngine.deliver_with_sequence(sequence, ctx)
          → NO se guarda en pipeline_traces
  → Si no match:
      → Ignorar (no se responde)
```

Reglas: No usa LLM. La secuencia se envía con delays y typing entre mensajes.

4.11 Calibración automática de umbrales (FEATURE_CALIBRATION_ENABLED)

```
Job programado (ej. cada domingo a las 3 AM):
  → CalibrationService.calibrate_thresholds(window_days=30)
      → Recupera turnos del período con evaluación y corrección (o no)
      → Para cada dimensión, calcula percentil donde la tasa de corrección es baja
      → Actualiza system_config con nuevos umbrales
  → CalibrationService.detect_drift()
      → Compara estilo actual con histórico
      → Si drift > umbral, notifica a la dueña
  → Registra en learning_metrics
  → Notifica a la dueña con resumen
```

4.12 Mensajes divididos y quirks humanos (FEATURE_ADVANCED_BEHAVIOR)

```
BehaviorEngine.deliver() verifica ctx.allow_split
  → Si True:
      → Divide por párrafos (líneas en blanco; o saltos simples si cada bloque es un párrafo)
      → Si un segmento sigue > split_chars: divide por puntos, comas o saltos
      → Envía cada segmento con delays intermedios y typing
  → Si allow_human_quirks=True:
      → Con probabilidad ~20%, priorizando typo+corrección (~1 de cada 8 envíos):
          - Enviar corrección tipográfica (*palabra)
          - Añadir pausa extra
          - Dividir mensaje de forma "natural" (raro; el split por párrafos ya cubre lo visible)
```

4.13 Feedback de calidad — Destacar / Reprender (FEATURE_QUALITY_FEEDBACK_ENABLED)

```
Borrador VIP (nunca Atención) + flag ON
  → Fila Destacar / Reprender en el teclado de la dueña
  → Destacar: confirma alcance (este VIP / global) → inserta example quality=gold (sin staging)
  → Reprender: entrega el texto de corrección YA; el combo posterior solo promociona el contraejemplo
  → Combo se cancela si llega un mensaje nuevo del mismo chat
  → Flag OFF: teclado clásico Aprobar/Corregir/Escalar (el retrieval gold-first sigue activo)
```

Invariante: Atención no puede destacar ni reprender (REQ-ATN-13). El retrieval gold-first + visibilidad vip_id no depende del flag.

4.14 Vínculo Lucien → Diana (FEATURE_LINK_ENABLED)

```
Chat de coordinación recibe una línea [LINK] vip_kicked
  → LinkCoordinatorMiddleware (antes de OwnerDetection) consume el payload
  → Dedup por event_id → ¿es VIP activo? → DM a la dueña: Expulsar / Desactivar / Mantener
  → Flag OFF: middleware inerte; no hay router de callbacks; comportamiento idéntico al anterior
```

Nunca usa LLM. No entra al pipeline cognitivo. Ver docs/SPEC-FASE6.md (migración real: 028, no 027).

4.15 Eventos temporales (sin flag)

```
Dueña crea/edita/pausa un evento con ventana [start_at, end_at)
  → Se guarda en ephemeral_events (migración 027)
  → KnowledgeAugmenter inyecta knowledge.ephemeral al contexto (global, no por VIP)
  → No contamina memoria VIP ni el banco de ejemplos
```

4.16 Paracaídas de zona gris (VIP y Atención)

```
consult_doctrine → freeze → [propuesta opcional] → send_doctrine_query a la dueña
  → Si la generación de propuesta falla (excepción/timeout): fail-open, se sigue
    con el DM sin propuesta (nunca se pierde la consulta ni el freeze).
  → Si el DM falla: discard_and_close (descongela) + demote a approve
    reason=vip_doctrine_notify_failed | atencion_doctrine_notify_failed
  → Si el DM ok: el VIP/chat permanece congelado a través de
    resolve (regla viva + regen) → cola de aprobación → hasta un
    envío real exitoso (o escalate/discard que libere el hold).
    Query status open | awaiting_send cuenta como freeze (Atención
    incluido). No descongelar en confirm/resolve previo al send.
```

4.17 Saludo / check-in fático VIP (FEATURE_PHATIC_AUTO_SEND)

```
business_message VIP
  → Analyst (siempre; el saludo ya no se corta antes de entender)
  → Clasificador fático confiable reconoce saludo o check-in corto
    (saludo_puro / checkin_bienestar / checkin_dia, las mismas formas):
      A) saludo_puro — keyword hola/holis/buenas/qué tal, ≤4 palabras,
         solo vocativo opcional
      B) checkin_bienestar — "cómo estás" / "qué tal estás" / similares,
         sin sustancia extra
      C) checkin_dia — "qué tal tu día" / "cómo te fue hoy" / similares,
         sin sustancia extra
  → Pipeline completo: el Generator escribe una respuesta breve y cálida
      (reply shape: solo saluda o cierra, sin noticias, ofertas ni preguntas
      largas). El contexto ligero ya no alimenta pools: no hay plantilla.
  → El guard de repetición (H4) no aplica: un saludo diario no es un bug.
  → Decisor:
      approve → carril fático (send directo si flag ON, cola si OFF; mismas
        puertas de Atención / frozen / paused)
      escalate / doctrine / silent_close → nunca se promueven al carril
  → Si hay sustancia de más (ventas, drama, pedido, texto largo) → pipeline
```

Invariante: que el Analista marque `saludar` NO basta; hace falta el
clasificador fático confiable y una forma corta. Los pools fijos («Holis»,
«Holaa», check-ins) se desactivaron el 2026-11-25 porque sonaban
artificiales: el código los conserva como referencia (`if False and …`) pero
no se usan. Sin patrón reconocido, o con sustancia extra, siempre pipeline
completo. La respuesta la escribe el LLM; este carril solo controla el envío.

4.18 Círculo de aprendizaje de la Fila 4 (FEATURE_AUTONOMY_QUALITY_ENABLED)

```
Turno real terminado (VIP)
  → POST-TURNO (nunca en el pipeline):
      → OutcomeLogService re-decide el turno guardado con el Decisor sombra
        (autonomía ON) → shadow_verdict (send/blocked/escalate/doctrine)
      → Heurística H1 puntúa el borrador → draft_score (sin LLM)
      → Escribe turn_outcome_log (migración 030; idempotente por turn_id)
  → Dueña resuelve (aprobar / corregir / escalar):
      → AdminService actualiza owner_outcome + sent_score + quality_delta
      → TrustBudgetService.record_outcome (evento label: acierto +0.05 /
        desacuerdo −0.20 / conservadora 0) — ÚNICA fuente de trust con Fila 4 ON
  → Reacción del VIP (C3, ventana configurable):
      → Hook inmediato al llegar el siguiente mensaje (emotion + léxico H2)
      → Job de respaldo marca silence / clasifica por texto (jobs/outcome_reaction.py)
      → record_outcome (evento signal: positive +0.05 / negative −0.20)
```

Invariantes: la evaluación es 100 % heurística (C1 compara, C2 puntúa, C3 lee reacción — sin LLM); todos los escritos son post-turno; `turn_outcome_log` es métrica pura (anti-contaminación: nunca alimenta `memories`/`examples`/`vip_profile`); con `FEATURE_AUTONOMY_READINESS_ENABLED` ON el trust budget es guiado por resultados (el incremento sombra `record_autonomous` y `record_correction` quedan desactivados para evitar doble conteo).

4.19 Panel "🧭 Camino a la autonomía" + activación por VIP (FEATURE_AUTONOMY_RECOMMENDATION_ENABLED)

```
Dueña abre el panel (sección del menú, junto al modo sombra)
  → AutonomyReadinessService renderiza:
      - Preparación global (coincidencia vs 95 %, cuellos por dimensión,
        escalaciones por seguridad)
      - Comparativas (aciertos/desacuerdos/conservadora + lista de desacuerdos)
      - Por VIP (✅ listo / ⏳ falta cuánto) con evolución de confianza
  → Botón "Activar" por VIP SOLO si se cumplen las 3 condiciones:
      confianza ≥ 0.90 · coincidencia global ≥ 95 % (2 semanas)
      · cero escalaciones por seguridad en la ventana
  → Activar escribe vips.auto_send (L2 de la doble puerta) — la recomendación
    NUNCA envía por su cuenta; el kill-switch maestro FEATURE_AUTONOMOUS_MODE
    sigue gobernando el envío real
```

Invariante: la activación es un botón por VIP; nunca automática. El Decisor y el Director no se tocan (la capa solo mide y recomienda).

4.20 Sandbox test window — envío directo e instantáneo (FEATURE_SANDBOX_AUTO_SEND)

```
business_message en un chat con sandbox activo + flag ON
  → Pipeline completo normal (perfil ficticio)
  → Decisor → action approve/send:
      → TurnOrchestrator (capa de aplicación, NO el Decisor) convierte en
        envío directo: _prepare_sandbox_send → BehaviorEngine.deliver()
        con ctx.instant=True (sin espera previa, sin read/typing/gaps)
      → No pasa por la cola de aprobación de la dueña
  → Escalación / consulta de doctrina: flujos de notificación configurados
    intactos (la dueña sigue recibiendo sus avisos)
  → Aislamiento sandbox intacto: should_persist=false (sin memoria, sin
    ejemplos, sin historial durable)
```

Invariantes: el flag apagado = comportamiento anterior byte a byte (el sandbox
sigue pidiendo aprobación). La regla es por chat con sandbox activo — los VIP
reales nunca se ven afectados, sin importar el valor del flag. El envío directo
del sandbox no depende de FEATURE_AUTONOMOUS_MODE ni de auto_send por VIP
(es una superficie de prueba explícita de la dueña). El motor no conoce
"sandbox": solo actúa con ctx.instant cuando la capa de aplicación lo pide.

**Criterio de persistencia en sandbox (decisión de la dueña, 2026-08-25):**
la **memoria del usuario es efímera** en sandbox (`should_persist=false` →
sin memorias, ejemplos, gold, lecciones de Reprender, mood, trust, historial
durable), pero las **decisiones de doctrina persisten** en la DB real: la
consulta de zona gris (`gray_zone_queries`), la regla viva
(`persist_live_policy` → `policies`) y lo que se decida sobre borradores
regenerados (incluso en sandbox), porque de ellas se derivan doctrinas
aplicables/faltantes en situaciones reales. El Reprender en sandbox entrega el
texto corregido pero NO guarda la lección (aislamiento); el mensaje a la dueña
lo aclara (`reprimand_lesson_not_saved_sandbox`).

**Marca durable `turns.is_sandbox` (migración 037, 2026-10-19) — SIN flag:**
`TurnCoordinator` fija `is_sandbox = sandbox.is_active(chat_id)` al crear el
turno (el `SandboxService` se inyecta desde `composition`). Es la fuente de
verdad durante el turno: los hooks post-turno del orquestador (memoria,
síntesis, mood, trust, outcome log, **reacción de confianza**
`_run_outcome_reaction`, `turn_category_log`, `emotional_signal_log`) leen
`turn.is_sandbox` vía `_turn_is_sandbox(turn_id, chat_id)`, así que activar o
desactivar el sandbox a mitad de un turno no cambia el criterio de ese turno
(solo se cae al `should_persist` vivo si no se puede leer el turno). Las
escrituras de historial (`_append_vip_history_if_persist`, historial de la
dueña) siguen con `should_persist` vivo porque ocurren antes de que exista el
turno o fuera de él. Los lectores de métricas/aprendizaje excluyen el sandbox
con los helpers únicos de `infrastructure/db/repositories/sandbox_filters.py`
(`real_vip_turn()`, `trace_not_sandbox()`, `trace_same_sandbox_mode_as()`);
los lectores operativos (`list_non_terminal`, `list_all_non_terminal`,
`latest_turn_id`, recovery, visor de trazas) NO filtran. Los vigilantes V2/V3/V4
filtran `NOT t.is_sandbox` en el SQL (ya no dependen del journal).
No lleva feature flag a propósito: es una columna con default `false` y un
filtro de lectura; apagarla solo reintroduciría la contaminación de métricas.
**Limitación:** la sesión de sandbox vive en memoria del proceso; tras un
reinicio con el sandbox activo la sesión se pierde y los turnos siguientes
quedan con `is_sandbox=false` (cuentan como reales) hasta que la dueña vuelva a
activar el sandbox. Las filas anteriores a la migración también quedan `false`.
Contexto, despliegue, condiciones de riesgo y pruebas:
[`.planning/quick/sandbox-metrics-isolation/SUMMARY.md`](.planning/quick/sandbox-metrics-isolation/SUMMARY.md) (commit `4bc5754`, PR #26).

4.21 Escalaciones — manejo desde el DM de la dueña (resume tras falso positivo: FEATURE_ESCALATION_FP_DRAFT_ENABLED)

```
Escalación (Decisor o short-circuit determinístico) → DM a la dueña con botones:
  🔍 Ver traza        → render del resumen de traza del turno (AdminTraceService)
  ➖ Falso positivo   → AdminService.mark_false_positive_and_resume
                        (owner_marks; métricas + REANUDACIÓN del flujo normal)
  ✍️ Responder al VIP → sesión de texto libre → AdminService.handle_escalation_reply
                        → BehaviorEngine.deliver() al chat escalado
```

Con la flag encendida, marcar el falso positivo NO cierra el caso: continúa el
flujo supervisado normal (REQ-ESC-04 "forzar generación normal").

```
➖ Falso positivo (turno en 'escalated') →
  1. marca de métrica SIEMPRE primero (owner_marks; un fallo posterior no la pierde)
  2. origen del borrador:
     a. REUSA el que el pipeline ya generó antes de escalar
        (pipeline_traces.generated_text) — costo 0, sin re-correr nada
     b. si no existe (H4 pregunta_repetida, determinísticas): Director.handle_turn
        del MISMO turno con skip_repetition_guard=True
        — el texto del VIP sale del historial del chat
  3. bajo lock de chat:
     a. si el Decisor regenerado pide doctrina → create_query + DM doctrina
        y reabrir escalated → gray_zone (reopen_from_escalated; NUNCA transition)
     b. si no → crear aprobación (send_draft_for_approval) y reabrir
        escalated → pending_approval (CAS atómico)
  4. DM de borrador normal (caso b): Aprobar / Corregir / Escalar / Regenerar → entrega
```

Reglas: la respuesta de la dueña es una acción manual (no pasa por el Decisor,
igual que Corregir — el Decisor gobierna solo los envíos automáticos). El
`business_connection_id` del chat escalado se persiste en
`escalation_events.business_connection_id` al notificar (migración 032) porque
el turno no lo guarda; sin ese dato el reply falla cerrado (nunca envía a ciegas)
y el resume también (fallback: el BC del registro de aprobación, para las
escalaciones que hizo la propia dueña).
La marca de falso positivo es un flag de métrica (owner_marks), NO un ejemplo:
no entra a memories/examples/policies ni enseña nada al sistema. En sandbox,
`mark_false_positive` NO persiste (aislamiento igual que el aprendizaje).

Tras el resume, el destino del Decisor regenerado es:
  - `approve` / `escalate` no-safety con borrador → cola de aprobación (igual que antes)
  - `silent_close` con borrador (§4.26) → cola de aprobación **con** el botón
    "🤐 Cerrar sin responder": el reanudado NUNCA cierra solo (`plan.action =
    closing_without_reply`, la razón viaja como `cierre_sin_respuesta`)
  - `consult_doctrine` con borrador usable → **abre zona gris** (`create_query` +
    DM de doctrina + `reopen_from_escalated(..., status="gray_zone")`; notify
    ANTES del CAS, patrón BUG-3). Si `FEATURE_GRAY_ZONE_PROPOSAL_ENABLED`, también
    se genera la propuesta de regla (igual que el orchestrator). NO se reentra
    `handle_vip_message` / TurnOrchestrator completo.
  - borrador vacío / safety / sin texto VIP / sin BC / chat busy|stale / etc. →
    fail-closed (solo marca + aviso)

Fallo cerrado del resume (se marca y NO se manda borrador ni se abre zona gris,
con aviso honesto y copy distinto por causa):
escalación por `safety_below_threshold` (nunca se encola un borrador que no pasó
seguridad, misma regla que §4.5; el motivo se lee de la traza y, si la traza ya
no está —purga por TTL o fallo de lectura—, del `motivo` persistido en
`escalation_events`); el chat ya tiene otro turno vivo (un mensaje nuevo del VIP
manda: invariante de un solo turno no terminal por chat); el chat ya siguió
adelante con otro turno más nuevo, aunque ese turno ya esté `delivered` (un
turno entregado no aparece en `list_non_terminal`, así que la obsolescencia se
chequea además contra `TurnStore.latest_turn_id`); falta el business connection;
falta el texto del VIP (`skipped_no_vip_text`: no se pudo recuperar el mensaje
original); el borrador regenerado sale vacío (`skipped_no_draft_generated`: no
se pudo preparar un borrador usable); zona gris no disponible o fallo al notificar
la consulta; la dueña ya intervino en el chat, incluso por el botón "Responder
al VIP" del propio DM; y un segundo toque del mismo botón mientras el resume
anterior sigue corriendo (guarda de in-flight por turno en `AdminService`,
proceso único).

El fail-closed de **regen doctrinal** (`resolve_doctrine_rule_and_enqueue`, §4.5:
regla inyectada que vuelve a pedir doctrina) permanece intacto y es semántica
opuesta a este primer `consult_doctrine` tras FP.

`TurnStore.reopen_from_escalated` es la ÚNICA excepción sancionada al latch
terminal (`apply_terminal_latch`): CAS `UPDATE ... WHERE status='escalated'`, así
que `superseded` / `delivered` / `failed` nunca se reabren. Solo la llama la
acción de la dueña sobre un falso positivo; después el turno es un turno normal.
Detalle conocido: al regenerar (caso b) la decisión de escalación guardada en la
traza de ese turno se reemplaza por la nueva; la evidencia sigue en
`escalation_events`. Efecto en la métrica: la decisión que alimenta
`escalate_count` / `false_positive_escalation_rate` es la de la traza, así que un
turno regenerado deja de contar como escalación en esa semana mientras el falso
positivo sí se cuenta (el denominador baja); se acepta y se deja la métrica bajo
el conteo actual. Efecto en el hook post-turno: el turno reabierto y entregado
vuelve a pasar por la extracción de memoria y por `turn_outcome_log` (upsert por
`turn_id`, sin doble conteo), y la ventana de reacción del job
`outcome_reaction` no se reabre (solo afecta esa métrica). Límite conocido: el
`IncomingTurn` del resume no lleva la foto del cliente salvo que exista la fila
de aprobación (caso "la dueña escaló el borrador"), porque el turno no persiste
el `photo_file_id`; las escalaciones del Decisor y las determinísticas reanudan
sin imagen. Pendiente aparte: `message_history` no tiene política de retención
propia (el texto del VIP sale del historial por decisión de producto).

Los short-circuits determinísticos escriben el mensaje del VIP en el historial
del chat (gate `sandbox.should_persist`, best-effort, nunca bloquea la
escalación) para que ese borrador pueda generarse después. Los helpers
determinísticos siguen sin dependencias de Director/LLM (TAC-06).

4.22 Visión de imágenes con filtro local de privacidad (FEATURE_IMAGE_VISION_ENABLED)

```
business_message con photo + flag ON:
  → Telegram Layer: detecta photo → descarga bytes del file_id más grande
    (photo_downloader inyectado; NUNCA persiste la imagen)
  → ImageVisionService (application):
      1. OCR local (infrastructure/vision/ocr.py; tesseract) — la imagen NO
         sale del servidor en esta etapa. Si el OCR falla o la imagen no es
         legible → SENSIBLE (fail-closed: nunca enviar a Google lo no verificado)
      2. Clasificación sobre el TEXTO DEL OCR (el caption NO participa en la
         decisión de la imagen — decisión de la dueña). Reglas aprobadas por
         la dueña: tarjetas (13–19 dígitos con Luhn / grupos de 4 / Amex),
         facturas y recibos, documentos de identidad, claves y accesos,
         cuentas bancarias. Tres caminos:
         a) Documento de identidad → SENSIBLE (revisión manual de la dueña;
            la imagen NUNCA sale, ni tapada)
         b) Dato fuerte (tarjeta / cuenta / clave) → ENMASCARADO local:
            - ocr.py extrae las cajas de texto reales (image_to_data)
            - se pintan de negro las LÍNEAS COMPLETAS que contienen el dato
              (nunca se estima el rectángulo por longitud: la caja exacta la
              da el OCR; margen de seguridad anti-antialiasing)
            - etiqueta y número suelen ir en líneas distintas ("Cuenta
              destino:" / "0123 4567 8901 2345"): si la línea con el dato
              fuerte no trae dígitos, se tapa también la línea siguiente en
              orden de lectura cuando es (casi) solo un número largo
              (8+ dígitos, ≤3 letras), así que fechas y nombres no cuentan
            - verificación fail-closed: OCR de la imagen tapada → si aún se
              lee algún dato fuerte → SENSIBLE (revisión manual, no sale);
              si limpio → la imagen TAPADA viaja a Gemini
         c) Factura / recibo → viaja; el IMPORTE queda visible (comprobante de
            pago, decisión de la dueña); solo se tapan las líneas con datos
            fuertes si aparecen. Sin datos fuertes → viaja tal cual
         d) Sin datos → viaja tal cual (como hoy)
      3. La imagen (tapada o limpia) → ImageDescriber (cognitive/image_vision.py)
         → GeminiVisionProvider (llm/gemini_vision.py) → descripción corta
         (español, máx. 40 palabras; el prompt indica IGNORAR las zonas
         tapadas: no mencionarlas ni adivinar qué hay debajo). Fallo del
         proveedor → fail-open: se mantiene el tag plano [imagen] (nunca se
         rompe el turno). La llamada va con el razonamiento del modelo
         apagado (`thinkingConfig.thinkingBudget: 0`): ese razonamiento se
         descuenta del tope de salida y la descripción llegaba cortada a la
         mitad (`finishReason=MAX_TOKENS`). Aplica igual a la visión de video.
      3b. Importe en la descripción (decisión de la dueña, 2026-11-25): si la
         imagen es un comprobante, recibo o factura de pago, el prompt pide el
         importe con su moneda — es el único número que la descripción sí
         dice. Siguen prohibidos los números de tarjeta, cuenta, folio,
         teléfono y documento, y los nombres; ante la duda, el modelo calla
         (un importe que falta se recupera; un dato que se escapa, no). Antes
         la instrucción decía "no repitas números" y se tragaba también el
         importe: la descripción nombraba el comprobante sin decir cuánto. En
         video aplica igual (los dos prompts: video completo y cuadros).
         "Cuenta destino", "cuenta de origen", "cuenta receptora",
         "cuenta del beneficiario" y sus formas en inglés son datos fuertes:
         sin ellas, un comprobante real viajaba con la cuenta legible (el
         número no pasa Luhn, así que no era tarjeta). La palabra suelta
         "cuenta" NO se marca: un ticket de restaurante dice "Cuenta: $450" y
         taparlo escondería el importe que sí queremos.
  → Texto del turno (el tag base es consciente de álbum: un miembro de álbum
    dice "imagen parte de álbum" — NUNCA "álbum de imágenes", porque cada
    miembro es su propia fila y el modelo leería N álbumes distintos):
      - sensible:      "[imagen] ⚠️ contiene información sensible (no analizada)"
      - descripción:   "[imagen: <descripción>]" (+ caption si existe)
      - fallo/flag off: tag de media "[imagen]" (+ caption) — sin descarga,
        sin análisis, sin foto en el DM
  → El caption no viaja al proveedor de visión: entra con la descripción al
    pipeline como TEXTO normal de un mensaje y lo procesa el control de
    seguridad de texto existente, igual que cualquier mensaje del VIP
  → VipInboundMessage.photo_file_id (file_id de Telegram) viaja con el turno
  → send_draft_for_approval persiste photo_file_id en pending_approvals
    (migración 035) y el DM de la dueña adjunta la foto (send_photo) + el
    borrador con botones (send_message). Adjuntar la foto es best-effort: si
    el file_id falla, la aprobación de texto sigue intacta.
  → La descripción (o la marca de sensible) entra al pipeline como TEXTO del
    turno: Analyst/Generator/Evaluator/Decisor NO se tocan. La imagen nunca se
    persiste; solo texto.
```

Invariantes: flag OFF = sin descarga, sin análisis y sin foto en el DM (el tag
de media se mantiene, ahora consciente de álbum: "[imagen]" o
"[imagen parte de álbum]"); la imagen con documento de
identidad NUNCA sale a Google (ni tapada); fail-closed ante OCR no disponible,
texto no legible, cajas no disponibles o verificación post-tapado con datos
fuertes aún legibles; los datos sensibles NUNCA salen del servidor en forma
legible (solo viaja la imagen tapada o limpia); el caption NO se evalúa en el
filtro de imagen (lo maneja el control de seguridad de texto del pipeline, como
cualquier mensaje); la imagen NO se guarda en DB ni en disco (solo los bytes en
memoria durante el análisis — incluida la copia enmascarada — y el file_id de
Telegram para el DM); la descripción es texto efímero del turno — no alimenta
memorias/ejemplos/perfil (anti-contaminación); el prompt de descripción vive en
cognitive/ (no en llm/); el enmascarado vive bajo el MISMO flag
FEATURE_IMAGE_VISION_ENABLED (flag OFF = sin descarga ni análisis; ver 4.23); el
Decisor no interviene en esta decisión (el filtro es pre-pipeline, capa de
aplicación + Telegram I/O).

**Regla de media sin ver (decisión de producto, 2026-10-27; excepción 2026-12-20):** si un mensaje
trae una foto, un video, un audio o un documento y quedó SIN descripción — visión apagada, filtro local
de privacidad (sensible/identidad) o el proveedor no respondió (fail-open) — el
turno NUNCA se envía solo. **Excepción (2026-12-20):** GIF (`animation`) y
sticker (`sticker`) quedan exentos de `media_unverified` (`requires_media_verification`
en `telegram/media_tags.py`): son medios casuales sin revisión externa y no se
degradan a la cola por `media_vision_unverified` (conservan su etiqueta `[gif]`/`[sticker]`,
y si traen caption o texto igual siguen las reglas normales de seguridad). `VipInboundMessage.media_unverified` viaja desde el
handler de negocio y el orquestador degrada la decisión a la cola de la dueña
(reason `media_vision_unverified`, con la foto adjunta cuando aplica), antes del
gate de autonomía y también en el carril de plantilla de saludo. Motivo: el
modelo respondería sin saber qué mostraba la media y el VIP recibiría una
respuesta a ciegas, sin que la dueña lo viera. En supervisado no cambia nada
(ya iba a su cola). La marca es del turno, no del texto: no se escribe en la DB
ni alimenta memorias/ejemplos. Antes de darse por vencida, la descripción de una
foto se reintenta UNA vez (plazo por intento `GEMINI_VISION_TIMEOUT_S`, 30 s):
un tropiezo de red no debe costar la imagen.

---

4.23 Tags de media inbound y álbum (sin flag)

```
Tipo Telegram        Tag
photo                [imagen]
video / video_note   [video]
audio                [audio]
voice                [voz]
document             [documento]
animation            [gif]
sticker              [sticker]
```

Una sola implementación (`telegram/media_tags.py`) sirve a las DOS rutas que
registran lo que envía un humano: el handler de negocio (VIP) y el
OwnerDetectionMiddleware (lo que la dueña escribe en el chat del VIP). Antes
estaban duplicadas y divergieron: la media de la dueña se guardaba como cadena
vacía, así que el modelo leía un renglón en blanco sin saber si era imagen o
video.

Orden de la tabla: `animation` va ANTES que `document`. Un GIF del selector del
teclado trae los DOS campos — la Bot API setea `document` cuando `animation`
está presente (compatibilidad hacia atrás) — y la búsqueda es primer-acierto.
Es el único par orden-sensible: video/voz/audio no traen `document`.

Álbum: cada miembro llega como update propio y produce su propia fila, con el
sufijo ` parte de álbum` → `[imagen parte de álbum]`. NUNCA "álbum de imágenes":
con una fila por miembro, el modelo leería N álbumes distintos. Las filas
colapsan a UNA línea solo al armar el contexto del modelo
(`cognitive/album_collapse.py`), no en la escritura: el historial crudo
conserva cada timestamp real, que la lógica de frontera de memoria lee. El
colapso anota el conteo (`[imagen parte de álbum ×30]`) y conserva la primera
fila, donde Telegram pone el caption.

Los conteos altos son normales y NO significan fotos sueltas: la dueña manda
las fotos reenviando 20-30 de golpe desde otro chat, y como Telegram topa el
álbum en 10, ese envío se parte en varios álbumes que llegan en el mismo
instante (un `×15` suele ser un álbum de 10 más uno de 5). El colapso funde el
envío completo en una línea, no una por álbum — el modelo solo necesita saber
que mandó un lote grande de imágenes. `media_group_id` no se persiste, así que
desde la base los grupos no son distinguibles.

Los álbumes de la dueña NO pasan por visión: nunca entran a ese camino. La
visión solo se invoca desde el handler de negocio, y el middleware de la dueña
corta antes de que ese handler corra. Analizar sus álbumes es inviable (decenas
de fotos) y no hace falta: basta la etiqueta.

Invariantes: un mensaje de texto conserva sus palabras textuales (el tag nunca
se filtra al texto); la marca de álbum no implica descarga ni análisis; el
conteo del colapso es solo presentación (no se escribe en la DB).

Una ráfaga hecha solo de stickers cierra sin responder (§4.26, camino 4): el
`[sticker]` cuenta como media no vista, pero la puerta `media_unverified` no
bloquea un cierre — esa puerta prohíbe una respuesta escrita a ciegas y el
cierre no escribe nada.

---

4.24 Visión de video con revisión local de fotogramas (FEATURE_VIDEO_VISION_ENABLED)

```
business_message con video o video_note + flag ON:
  → Telegram Layer: detecta el video → descarga los bytes del file_id
    (media_downloader; el video y los fotogramas NUNCA se persisten)
    — guarda previa: si file_size supera 20 MB (tope de descarga de la
      Bot API) no se intenta bajar; queda la etiqueta plana
  → VideoVisionService (application):
      1. Extracción local de un fotograma por segundo, de punta a punta
         (tope de 30; un video más largo reparte ese tope por todo el
         video) — infrastructure/vision/video_frames.py; ffmpeg + ffprobe,
         en un directorio temporal que se borra al terminar. Los cuadros se
         sacan en UNA sola pasada de ffmpeg: pedirlos de a uno obliga a
         decodificar el video entero cada vez (38 s contra 4 s medidos en un
         video de 22 MB). El video NO sale del servidor en esta etapa.
      2. OCR local de cada fotograma (tesseract) y la MISMA política de
         sensibilidad que las fotos
         (application/image_vision_service.scan_sensitive):
         - documento de identidad en cualquier fotograma → SENSIBLE
           (revisión manual de la dueña; el video NUNCA sale)
         - dato fuerte (tarjeta / cuenta / clave) en cualquier fotograma →
           SENSIBLE: un video no se puede tapar, así que no hay enmascarado
         - factura o recibo solo → viaja (el importe es el comprobante)
         - sin datos → viaja
      3. Si los fotogramas están limpios → se describe. Con el video por
         debajo de VIDEO_VISION_SEND_MAX_BYTES viaja el video completo; si
         pesa más, viajan los CUADROS ya revisados (hasta
         VIDEO_VISION_FRAMES_SENT, reducidos antes de salir) en UNA sola
         llamada: el archivo completo no sale del servidor y no hay tope de
         tamaño. La descripción la arma VideoDescriber
         (cognitive/video_vision.py) sobre GeminiVisionProvider
         (llm/gemini_vision.py, con plazo propio más largo que el de las
         fotos) → descripción corta (español, máx. 40 palabras). Fallo del
         proveedor → fail-open: se mantiene el tag plano.
  → Texto del turno (igual que en las fotos):
      - sensible:       "[video] ⚠️ contiene información sensible (no analizada)"
      - descripción:    "[video: <descripción>]" (+ caption si existe)
      - fallo / flag off: tag de media "[video]" (+ caption) — sin descarga,
        sin análisis
  → La descripción entra al pipeline como TEXTO del turno: Analyst,
    Generator, Evaluator y Decisor NO se tocan. El caption no participa en
    la decisión sobre el video: lo procesa el control de seguridad de texto
    del pipeline, como cualquier mensaje del VIP.
```

Invariantes: flag OFF = sin descarga, sin fotogramas y sin análisis (se
conserva la etiqueta `[video]`); se revisa un fotograma por segundo (tope
`VIDEO_VISION_MAX_FRAMES`) porque mirar solo unos instantes sueltos deja pasar
cualquier dato que aparezca entre dos muestras, y la revisión local es la misma
que la de las fotos; cuando el video no entra en un solo envío, sale SOLO lo ya
revisado (los cuadros); el
enmascarado NO existe para video, por eso cualquier dato fuerte lo deja fuera
del servidor; fail-closed ante ffmpeg ausente, fotogramas no extraíbles u OCR no
disponible; la imagen de identidad NUNCA sale; el video y los fotogramas no se
guardan en DB ni en disco (solo los bytes en memoria); el Decisor no interviene
(el filtro es pre-pipeline, capa de aplicación + Telegram I/O); un video que
quedó sin descripción sigue la misma regla que las fotos (§4.22): el turno
nunca se envía solo.

Límite conocido: el video todavía NO se adjunta al mensaje de aprobación de la
dueña (`photo_file_id` sigue siendo solo para fotos), así que ella ve la
descripción pero no el video. Un álbum de videos se analiza miembro por miembro,
igual que el de fotos.

---

4.25 Arranque de conversación de un VIP nuevo (depende de FEATURE_VIP_HISTORY_SEED_ENABLED)

```
Alta de VIP (/add_vip o el menú) → vips.add → schedule_seed_for_new_vip
  → VipHistorySeedService.seed_for_new_vip (Telethon, cuenta personal):
      - trae hasta VIP_HISTORY_SEED_LIMIT mensajes del chat personal
      - de los últimos VIP_HISTORY_MEDIA_LIMIT mensajes con archivo trae la
        foto o el video (en memoria) y lo describe con la MISMA visión de la
        media en vivo: mismo filtro de privacidad y mismos topes
        → "[imagen: …]" / "[video: …]"; con la visión apagada o si falla,
        queda la etiqueta de siempre ("[foto]" / "[video]")
      - NO vuelve a describir la media cuyo mensaje ya está en el historial:
        la importación no reescribe esas filas, así que describirla otra vez
        solo gasta cuota. Para eso está scripts/refresh_chat_media.py
      - append_missing a message_history (idempotente)
  → VipOpeningService.start(telegram_user_id):
      - no arranca si el VIP no existe, si está pausado o congelado, si
        tiene envío automático activado, si el chat ya tiene un turno vivo,
        si no hay mensajes del VIP sin responder, o si no hay conexión de
        negocios vigente
      - toma hasta VIP_OPENING_MAX_MESSAGES mensajes del VIP sin responder
        (los últimos, en orden cronológico) y los une con el formato de
        ráfaga del pipeline
      - usa la conexión de negocios vigente (business_connections: la más
        reciente habilitada y que puede responder); no hay mensaje entrante
        del que sacarla
      - skip_coalesce: el orquestador NO rearma la ráfaga desde el historial
        importado (puede abarcar semanas)
  → TurnCoordinator → pipeline normal → Decisor → cola de aprobación de la dueña
  → Aviso a la dueña: el del historial + "quedó un borrador en tu cola"
```

Invariantes: el arranque NUNCA envía — el único destino es la cola de
aprobación, y por eso un VIP con envío automático activado queda fuera; un solo
turno vivo por chat; la media importada pasa por el mismo filtro de privacidad
que la que llega en vivo y no se persiste (solo su descripción); la conexión de
negocios es una sola por cuenta de la dueña, NO una por chat de VIP.

Límite conocido: si el VIP escribió hace más de ~24 h y no volvió a escribir,
Telegram puede rechazar la respuesta del bot en ese chat (`can_reply` se evalúa
sobre chats activos). El borrador queda igual en la cola y el fallo se ve al
aprobar.

---

4.26 Cierre silencioso (FEATURE_SILENT_CLOSE_ENABLED)

```
business_message VIP o Atención
  → Analyst (igual que hoy; el saludo puro y la media sin revisar siguen su carril).
      Desde 2026-11-10 el Analyst emite además `suggested_no_reply`: su lectura
      semántica de si el turno ya no espera respuesta escrita (despedida, acuse,
      cierre sin pedido). Ya lee el texto, así que no cuesta una llamada más.
  → Director: candado (cognitive/closing_gate.py) sobre el texto coalescido de la
      ráfaga + comprehension + último mensaje saliente + media_unverified →
      closing_without_reply + closing_kind (campos Director-only en Comprehension).
      Se evalúa ANTES del guard de repetición (H4). El candado cierra por TRES caminos:
        a) la lista cerrada coincide, o
        b) el Analyst dijo `suggested_no_reply` Y todas las puertas deterministas
           de seguridad pasan (pregunta, dinero, riesgo, emoción, media, intent), o
        c) SOLO EMOJIS (2026-12-05): la ráfaga entera son emojis — sin palabras
           ni dígitos, solo emojis, sus modificadores y puntuación. Cierra
           SIEMPRE, en cualquier modo (también en supervisado), aunque la
           conversación no estuviera cerrada, salvo que la última línea de
           Diana sea una pregunta (entonces el emoji es su respuesta y sigue
           el flujo normal). Es regla de producto explícita: no hay texto
           coherente que generar, y contestar un emoji con texto produce
           respuestas incoherentes. Puertas de seguridad intactas (media,
           emoción, riesgo, pregunta, incluido ❓/❔/⁉).
        d) SOLO STICKERS (2026-12-09): la ráfaga entera son stickers (etiqueta
           plana `[sticker]`), o stickers mezclados con emojis sin palabras.
           Cierra SIEMPRE, en cualquier modo, sin esperar la precondición.
           Un sticker no trae caption y el modelo no puede ver lo que muestra:
           contestarlo es responder a ciegas. La puerta de `media_unverified`
           NO bloquea este cierre (esa puerta prohíbe una respuesta escrita a
           ciegas; el cierre no escribe nada). A diferencia del emoji, un
           sticker NO se trata como respuesta a una pregunta de Diana (nadie
           puede leerlo). Puertas de emoción y riesgo intactas.
      La lectura del Analyst nunca salta una puerta: solo puede ampliar la
      cobertura cuando el candado ya descartó el riesgo.
  → Decisor (orden: seguridad → zona gris → risk alto → molesta →
      CIERRE SILENCIOSO → send autónomo → approve)
      → action = "silent_close", reason = "cierre_sin_respuesta",
        draft_text = el borrador ya generado (lo usa el modo supervisado)
  → Modo autónomo (doble puerta L1 + L2 activa para ese VIP) o cierre por
    SOLO EMOJIS / SOLO STICKERS (cualquier modo):
      → BehaviorEngine.mark_read(ctx): marca leído, sin texto, sin typing ni delay
      → turno → TurnStatus.CLOSED_NO_REPLY (terminal)
      → BehaviorEngine.react(ctx) [FEATURE_SILENT_CLOSE_REACTION_ENABLED]:
        deja una reacción (❤ por defecto) con la cuenta personal por Telethon.
        Best-effort: si falla, el cierre ya hecho no se deshace ni se degrada.
      → SIN fila en turn_outcome_log, SIN historial de la dueña, SIN ajuste de confianza
  → Modo supervisado (despedidas/acuses; los carriles de solo emojis y solo
      stickers NO llegan aquí):
      → turno → PENDING_APPROVAL con el borrador + botón "🤐 Cerrar sin responder"
        (desde 2026-12-09 el botón aparece en TODO borrador mientras el carril
        esté vivo: la dueña puede decidir que cualquier turno ya no necesita
        respuesta)
      → SIN fila en turn_outcome_log mientras espera (la escribe la entrega real)
      → "cerrar sin responder" → cancela la aprobación → CLOSED_NO_REPLY, sin envío,
        liberando el hold de zona gris si el borrador venía de un regen doctrinal
```

**Precondición — la conversación ya está cerrada (2026-11-25).** El candado solo puede
cerrar si el último mensaje saliente de Diana fue una despedida (`outbound_is_closing`:
lista de despedidas + «igualmente», «beso», «besitos»…) y no tiene más de
`CLOSED_WINDOW_HOURS` (6 h). La **primera** despedida del VIP se contesta con una
despedida corta; solo su confirmación a la despedida de Diana se lee en silencio. Un
saludo (`saludar`) nunca cierra, aunque llegue después del cierre. Si no se conoce el
timestamp del último saliente, la conversación cuenta como abierta (fail-safe).

**Excepción — solo emojis (2026-12-05).** Un turno cuya ráfaga ENTERA son emojis
(por ejemplo «😘», «🥰», «❤️❤️», «👋») cierra siempre: no espera la precondición
de la conversación cerrada ni pasa por la lista cerrada. El VIP no recibe texto;
solo el leído y, si `FEATURE_SILENT_CLOSE_REACTION_ENABLED`, una reacción.
Motivo: esos mensajes no tienen contenido que generar y el modelo respondía con
texto incoherente. Las puertas de seguridad siguen mandando: emoción
molesta/triste/ansiosa/urgente, `risk != bajo`, media sin revisar y pregunta
(incluidos los emojis ❓ ❔ ⁉) mantienen el flujo normal. Un mensaje que mezcla
emojis con palabras o dígitos NO es «solo emojis» y sigue las reglas de siempre.
Un saludo hecho solo con emojis (👋) también entra en este carril: se marca
leído y se reacciona, no se escribe texto. Excepción: si la última línea de
Diana era una pregunta, el emoji se lee como su respuesta (👍 a «¿te mando el
video?») y el turno sigue el flujo normal — perder un sí/no sería peor que
escribir una respuesta corta.

**Excepción — solo stickers (2026-12-09).** Un turno cuya ráfaga ENTERA son
stickers (la etiqueta plana `[sticker]` que escribe `telegram/media_tags.py`) o
stickers mezclados con emojis, sin palabras ni dígitos, cierra siempre: no espera
la precondición de la conversación cerrada. Motivo: un sticker no trae caption y
el modelo no puede ver qué muestra; contestarlo produce una respuesta a ciegas.
El VIP recibe el leído y, si la reacción está cableada, el corazón. La etiqueta
hace que la media quede marcada como `media_unverified`; esa puerta NO bloquea el
cierre porque prohíbe una respuesta **escrita** a ciegas y el cierre no escribe
nada. A diferencia del emoji, un sticker no se lee como respuesta a una pregunta
de Diana: nadie puede leer su contenido, así que cierra igual. Puertas de
emoción y riesgo intactas. Un mensaje con sticker y palabras («[sticker] hola»)
sigue el flujo normal. Kill-switch: `FEATURE_STICKER_ONLY_SILENT_CLOSE_ENABLED`.

**Cerrar cualquier borrador (2026-12-09).** Con `FEATURE_SILENT_CLOSE_ENABLED`
vivo, el botón «🤐 Cerrar sin responder» aparece en **todos** los borradores de
la cola, no solo en los del candado: la dueña puede decidir que cualquier turno
ya no necesita respuesta. Al pulsarlo el turno queda `closed_no_reply` (sin
envío), se libera cualquier hold de zona gris y se deja la reacción (si está
cableada). El turno no enseña nada: no escribe historial, no escribe
`owner_outcome`, no corre hooks post-turno y no mueve la confianza. Si el
borrador era normal, ya tenía su fila de `turn_outcome_log` creada al encolarse:
su señal de reacción pendiente se marca «silencio» (que no ajusta la confianza)
para que el siguiente mensaje del VIP no se puntúe como reacción a un mensaje
que nunca salió. Con la bandera apagada no hay botón ni acción (kill-switch).

**Reacción a los mensajes que no se responden (2026-12-05).** Tras un cierre
silencioso real (autónomo, sandbox, solo emojis, solo stickers, o el cierre manual de la
dueña desde la cola), el Behavior Engine intenta dejar una reacción con la cuenta
personal vía Telethon, después del leído y después de que el turno quedó
cerrado. Es best-effort: si la sesión no está configurada, el mensaje no tiene
id, Telegram rechaza la reacción o se agota el plazo, el cierre se conserva y
solo queda el leído. La reacción no es un mensaje: no se escribe historial, no
se puntúa el turno, no abre la ventana de reacción del VIP y no toca la
confianza. En supervisado, las despedidas y acuses siguen yendo a la cola de la
dueña (sin reacción mientras esperan); solo los carriles de solo emojis y solo
stickers se resuelven sin pasar por ella.

Candado — cuatro caminos, con las mismas puertas de seguridad:

**Camino 1 — lista cerrada (determinista, sin LLM).** Cada mensaje de la ráfaga se compara
por separado (un mensaje suelto es una ráfaga de uno) **después de quitarle los vocativos**
(hermosa · mi bella · amor · mi vida · Dianita · preciosa · muñequita…) **y el saludo
inicial** (hola · buenos días). Sin eso, el cliente real nunca coincide: escribe «Pasa buena
noche **hermosa**» y la lista no lo veía. Una ráfaga cierra solo si **todos** sus mensajes
son despedida o acuse — «Me quedé esperando el video / Descansa» NO cierra, porque el
primero pide algo.

- **Despedidas:** adiós · bye · byebye · chao · chau · hasta luego · hasta pronto ·
  hasta mañana · nos vemos · nos hablamos · cuídate · que descanses · que descanses bien ·
  descansa · buenas noches · pasa buena noche · pasa linda noche · dulces sueños ·
  un gusto · saludos
  (las de noche se añadieron el 2026-11-01: «Pasa buena noche» es el cierre más común del
  chat nocturno y no estaba en la lista, así que Diana contestaba cada despedida).
  El 2026-11-10 se completaron las del DÍA, que faltaban por completo y por eso el bot
  contestaba cada «Pasa buen día»: pasa buen día · pasa buena tarde · pasa un buen día ·
  buen día · buena tarde · buena noche · lindo día · bonito día · excelente día · buen fin ·
  buena semana · bonita semana · que tengas buen día · que tengas lindo día · que tengas
  bonita semana · que tengas buena noche · que tengas buen fin · pasa buena semana.
- **Acuses:** ok · oki · okey · okay · va · vale · dale · de una · listo · perfecto · genial ·
  excelente · gracias · mil gracias · muchas gracias · jaja · jeje · 👍 · ❤ · 🙏 · 😊 · 😘
  (2026-11-10: que bueno · que bien · muy bien · que rico · igual · si · no · claro ·
  de nada · con gusto · me alegra · que gusto · va va · ok gracias · bien)

**Camino 2 — lectura del Analyst (`suggested_no_reply`).** Cubre lo que ninguna lista
alcanza — «no te preocupes», «si ya mucho mejor gracias», «qué bueno mi Dianita hermosa». El
Analyst ya lee el turno completo, así que la señal no cuesta una llamada más; el Director la
acepta **solo si todas las puertas de abajo pasan**. No hay tope de palabras en este camino:
el tope existe para el camino 1, que no entiende el texto, y aquí el Analyst leyó la ráfaga
entera.

**Camino 3 — solo emojis (2026-12-05).** Si la ráfaga ENTERA son emojis (sin palabras ni
dígitos; se admiten modificadores, secuencias ZWJ, banderas y puntuación), el turno cierra
siempre —salvo que la última línea de Diana sea una pregunta—, sin pedir que la conversación
ya estuviera cerrada. No hay texto que generar: el VIP recibe leído y, cuando está cableada,
la reacción. Un emoji acompañado de palabras o dígitos no es «solo emojis» y sigue el flujo
normal.

**Camino 4 — solo stickers (2026-12-09).** Si la ráfaga ENTERA son stickers (la etiqueta
plana `[sticker]`) o stickers mezclados con emojis, sin palabras ni dígitos, el turno cierra
siempre, sin pedir que la conversación ya estuviera cerrada y sin la excepción de la
pregunta (un sticker no se puede leer como respuesta). La etiqueta marca la media como
`media_unverified`, pero esa puerta no aplica a un cierre: no se escribe nada. Un sticker
con palabras sigue el flujo normal. Kill-switch: `FEATURE_STICKER_ONLY_SILENT_CLOSE_ENABLED`.

- **Puertas que rechazan** (cualquiera basta para ir al flujo normal, y valen para los caminos
  1 y 2): `?` o `¿` (o los emojis ❓ ❔ ⁉) en el mensaje ENTRANTE (una pregunta nunca se
  cierra, ni siquiera una despedida exacta: "ok?", "¿bye?" → flujo normal); verbo de pedido
  (manda, envíame, pásame, avísame, dime, cuéntame, puedes, necesito, quiero); promesa o futuro
  (mañana, luego, después, al rato, más tarde, ahorita — salvo despedida exacta de la lista);
  dinero (pago, transferencia, depósito, tarjeta, precio, banco, cuenta); emoción
  molesta/triste/ansiosa/urgente; `risk != bajo`; `media_unverified`; intent que pide algo
  (preguntar_actividad, recordar_evento, solicitar_contenido, consultar_politica,
  confirmar_entrega, pedir_consejo, queja). Y una puerta del ACUSE que también vale para el
  camino 2: si el último mensaje saliente termina en `?`, no se cierra (un "ok" que contesta
  una pregunta no es un cierre). Esa puerta NO aplica a la despedida del camino 1: la
  despedida gana sobre una pregunta nuestra abierta, porque el VIP se está yendo. El camino 3
  solo está sujeto a las puertas deterministas de seguridad (media sin revisar, emoción,
  riesgo y pregunta): un emoji no puede mencionar dinero ni pedir algo por texto.
- **Solo camino 1:** más de `SILENT_CLOSE_MAX_WORDS` palabras por mensaje.

Invariantes: el silencio deliberado **no es señal negativa** — no emite evento de confianza,
no deja desacuerdo del borrador sombra, no abre la ventana de reacción del VIP y no entra en
la tasa de autonomía; la reacción tampoco es señal (es I/O, no aprendizaje) y su fallo nunca
reabre ni degrada el turno; el turno silencioso **no escribe historial** (nunca un mensaje fantasma
en la boca de Diana) y el vigilante V2 lo excluye; si falla el marcado de leído, el turno cae a
la cola de la dueña (nunca silencio por accidente); en regen de doctrina, falso positivo y
"Regenerar" un `silent_close` **nunca** se auto-aplica: la dueña decide (el regen del falso
positivo y el de doctrina encolan el borrador con la razón `cierre_sin_respuesta`, así que el
botón sigue disponible); la bandera apagada devuelve el comportamiento anterior byte a byte,
incluido no marcar leído. Sin migraciones: `turns.status`, `pending_approvals.status` y
`pipeline_traces.decision` no tienen CHECK.

Un cierre supervisado NO es un cierre hasta que la dueña decide. Mientras el borrador espera
en su cola (turno `pending_approval`, aprobación `waiting`) no se escribe fila en
`turn_outcome_log`: escribirla dejaría una señal pendiente que el siguiente mensaje del VIP
consumiría como reacción a un mensaje que nunca se envió. Si la dueña lo **aprueba, corrige,
escala o la entrega falla**, el turno es un desenlace terminal normal: el hook post-turno corre
entonces y puntúa el turno como cualquier otro (incluidos los hooks sombra que el candado había
saltado). Si lo **cierra sin responder**, no queda fila, ni señal, ni evento de confianza: el
turno no enseñó nada (en un borrador normal la fila ya existía desde que se encoló — se
neutraliza su señal pendiente como «silencio», que no mueve la confianza). El botón exige turno
`pending_approval` + aprobación `waiting`; con la
aprobación en `claimed` (entrega en vuelo) no cierra, y cerrar es un *discard*: libera también el
hold de zona gris (cierra la consulta y descongela, conservando la policy viva).

Tres precisiones del mismo contrato:

- **El disparo no depende de la decisión ni del hecho: depende de la MARCA.** «🔄 Regenerar»
  re-ejecuta el Director y reescribe tanto `pipeline_traces.decision` como
  `comprehension.closing_without_reply` (una segunda pasada del Analista con `risk=alto` o
  emoción molesta lo apaga). Lo que manda es la marca durable escrita al crear el borrador
  (`pending_approvals.evaluation["_closing_hooks_skipped"]`): «a este turno se le saltaron los
  hooks pre-decisión». Responde un hecho PASADO que ninguna regeneración puede cambiar, así que
  un cierre regenerado a `escalate`/`safety_below_threshold` no pierde sus métricas. El turno se
  puntúa **una sola vez**: la marca de "ya corrieron" es la fila de `turn_category_log` del
  `turn_id` más una marca en proceso (un borrador normal regenerado a cierre no duplica mood ni
  confianza).
- **El mensaje que reciben los hooks es el del VIP**, nunca `pipeline_traces.prompt_text` (esa
  columna lleva el prompt completo: persona, reglas, memorias, historial). Se toma el `vip_text`
  guardado con el borrador y, si falta, el historial del chat por `trigger_message_id`
  **filtrando por rol del VIP** (ese id también puede ser una fila de la dueña).
- **La guarda del borrador en espera falla cerrada.** Si no se puede leer la marca, el turno se
  trata como «podría ser un cierre»: no se escribe la fila que la invariante prohíbe y el fallo
  queda en el log.

Salidas fail-safe del puntaje (decisiones de producto, no deducidas del código): (1) **sin texto
del VIP recuperable** no se puntúa el cierre (se loguea y se sigue); (2) **con la marca de
idempotencia ilegible** no se puntúa (nunca dos veces el mismo turno); (3) con el **lector de
traza NO cableado** (pre-feature, sólo tests) la fila del borrador en espera **sí** se escribe,
porque no hay hecho que leer ni fallo que temer — es el comportamiento anterior a la bandera y
ninguna instalación de producción lo usa (`composition` cablea siempre el lector).

Medición: `silent_close_count` se agrega en las métricas semanales (columna
`learning_metrics.metric_name`, sin CHECK) y **no** entra en `autonomous_send_rate`. El conteo
es de DESENLACE, no de decisión: cuenta los turnos cuyo estado final es `closed_no_reply`; un
`silent_close` que la dueña aprobó y se entregó cuenta como turno normal. El denominador son
los turnos con respuesta (`total_turns − silent_close_count`) y el conteo de envíos se guarda
exacto en `autonomous_send_count` (derivarlo de la tasa sobre el total lo sobreestimaría). El
resumen de la dueña dice "% de los turnos con respuesta" solo cuando hubo cierres en la
semana (sin cierres el texto es el de siempre, "% del total"), y la línea "Cierres sin
responder" solo aparece si el dato existe. En la traza la acción se muestra como
`silent_close (cerró sin responder)` cuando el turno terminó cerrado, y como
`silent_close (no aplicado — ver Status)` cuando fue un borrador que la dueña resolvió de
otra forma; en el modo sombra, "🤐 Decisor: habría cerrado sin responder", nunca como token
crudo ni como "umbrales no alcanzados".

Límites conocidos, deliberados: (a) el veredicto del candado (`is_closing`/`reason`/`kind`,
p. ej. `too_long` u `open_question`) vive en la traza en memoria y en el log, no en la base —
`SqlTraceStore` descarta las claves sin columna y lo que persiste es el hecho
(`comprehension.closing_without_reply`), que es lo que lee `/traza`; abrir una columna exigiría
migración y no aporta valor de producto hoy. (b) Si la dueña APRUEBA un cierre (decide contestar
igual), el borrador sombra de ese turno se guarda como `blocked` —el vocabulario cerrado del
§4.18 no tiene valor propio para el cierre— y la coincidencia sale `conservadora`, que no mueve
la confianza; el panel sombra sí lo muestra como cierre. (c) El botón se re-deriva de la razón
guardada del borrador, así que si una regeneración cambia la razón, la opción se ajusta con ella.
(d) En el regen de doctrina y en el resume de falso positivo el turno se reconstruye sin el dato
de media sin revisar: si el texto del VIP llegara a coincidir exacto con la lista cerrada, esa
puerta del candado no vería la foto sin analizar. El riesgo es acotado — la etiqueta de media
(`[imagen]`, `[imagen parte de álbum]`, `[video]`) viaja pegada al texto y el texto completo
deja de coincidir con la lista, el resultado nunca se auto-aplica y la dueña ve la foto en su
cola; derivarlo del `photo_file_id` de la aprobación sería incorrecto (esa columna se guarda
también cuando la imagen SÍ se analizó).
(e) **Coste LLM del cierre (residual declarado, no implementado).** El candado corre DESPUÉS del
Analista, así que cada «bye»/«ok» paga generación + evaluación (y una segunda vuelta si la
naturalidad no llega) para un borrador que en autónomo nunca se enviará. La optimización —cortar
tras `_maybe_mark_closing` devolviendo `Decision(action="silent_close", draft_text=None)`— NO se
hace hoy por dos motivos: (1) el carril supervisado NECESITA el borrador (es el que la dueña ve
junto al botón), así que el corte sólo valdría con la doble puerta ya resuelta; y (2) resolver
esa doble puerta dentro del Director (sandbox activo + `auto_send` por VIP) duplicaría en
Cognitive Core un gate que vive en la capa de aplicación y que sólo el Decisor está autorizado a
convertir en acción (§2.2/§4.1). El carril fático no sirve de precedente: aquél corta antes del
Generador porque la plantilla ya existe. Condición para retomarlo: medir en producción (con la
bandera viva) qué fracción del coste por turno son cierres y, si pesa, mover el corte a la capa
de aplicación con un `Decision` ya emitido (sin tocar el pipeline cognitivo).
El carril de solo emojis (2026-12-05) también pasa hoy por Generator/Evaluator antes del Decisor.
No es un desperdicio absoluto: ese borrador es la red de seguridad del fallo cerrado (leído
rechazado o VIP congelado), donde el turno se degrada a la cola de la dueña y necesita un texto
que ella pueda aprobar. Un corte previo al Generador dejaría esa cola con un borrador vacío.

---

4.27 Horario de atención (FEATURE_BUSINESS_HOURS_ENABLED)

```
business_message de un VIP, dentro de la cadena de middlewares
  → Owner → Freeze → Auth → [HORARIO] → Forbidden → handler
  → HorarioAtencionMiddleware (entre Auth y Forbidden):
      - horario apagado (`activo=false`) / pausa manual vigente / dentro de la ventana
        → sigue el camino normal, byte a byte como antes
      - fuera de la ventana:
          → guarda el mensaje en el historial del chat (rol `vip`, con la etiqueta
            de media de `telegram/media_tags.py`; NO descarga ni analiza la media)
          → NO crea turno, NO escribe pipeline_traces, NO toca ninguna métrica ni
            la confianza, NO marca leído
          → el VIP no recibe nada
  → por qué ANTES de Forbidden: ese middleware manda plantilla y escala de
    inmediato (precio/pago/identidad). Fuera de horario no debe salir nada al VIP,
    ni siquiera una escalación determinística.

al abrir la ventana (job periódico)
  → HorarioAperturaService: por cada VIP con mensajes suyos sin responder
      - se salta: congelado, pausado, sin conexión de negocios vigente, chat con
        turno vivo (incluida una aprobación esperando), o mensajes que ya tuvieron
        un turno real (p. ej. `closed_no_reply`, `escalated` o `failed`, que no
        escriben fila `owner` en el historial; se filtra por `trigger_message_id`
        y, en su defecto, `created_at` del último turno VIP real)
      - arma UN turno normal con la ráfaga pendiente (el mismo formato de ráfaga)
      - lleva el `telegram_message_id` del último mensaje pendiente para que el
        historial se ACTUALICE (upsert) en vez de duplicarse
      - si la ráfaga trae una etiqueta de media sin descripción (`[imagen]`,
        `[video]`) → media_unverified: ese turno nunca se envía solo (§4.22)
      - si la ráfaga coincide con una palabra prohibida → escalación determinística
        de siempre (no el pipeline normal)
  → ese turno SÍ es un turno real: cuenta como cualquier otro

segunda línea, al enviar
  → si el envío automático cae fuera de la ventana → se degrada a la cola de la
    dueña (razón `fuera_de_horario`)
  → recontacto con la ventana cerrada → no dispara; el tick siguiente lo retoma
  → recuperación tras reinicio → revalida antes de reenviar
  → la acción MANUAL de la dueña (Aprobar / Responder al VIP) siempre envía:
    el horario gobierna lo que hace el bot solo, no lo que ella decide
```

Invariantes: fuera de horario **no se crea turno**, y por eso no hay fila en
`turns`, ni traza, ni evaluación, ni `turn_outcome_log`, ni `turn_category_log`, ni
`vip_mood_state`, ni `vip_trust_budget`: la confianza no se mueve porque no hay fila
de la que dependa (`trust_budget_service` sin fila = no-op); el historial del VIP
**sí** se escribe (no es métrica) porque es lo que permite retomar al abrir; el
horario nace `activo=false` (24 h) para que encender la bandera no cambie nada
hasta que la dueña configure la ventana; la lectura del ajuste es **fail-open** (si
la base no responde, se atiende) porque un hipo de datos no puede dejar a todos los
VIP sin respuesta; el alcance es chats VIP y recontactos — el canal de Atención y
las respuestas de promo NO se ven afectados; el Decisor, el Director y el catálogo
de persona no se tocan (el `schedule` del catálogo es la agenda que se le cuenta al
modelo, no una compuerta: no se mezclan); la ventana admite cruce de medianoche
(`apertura > cierre`), cosa que la validación de la agenda de persona prohíbe.

Efecto lateral declarado: la reacción del VIP (`_run_outcome_reaction`) se puntúa con
el **siguiente** mensaje del chat; si ese mensaje cae fuera de horario, la medición
se pierde y el job de respaldo la clasifica como silencio, que no suma ni resta.

---

4.28 Interruptor de autonomía general (interfaz de la dueña)

```
Dueña abre 🧭 Camino a la autonomía
  → 🌍 Autonomía general: ENCENDIDA / APAGADA
      ENCENDER → confirmación explícita → system_config['autonomia_general'].activo = true
      APAGAR   → inmediato (sin confirmación) → activo = false
  → El estado se lee en cada decisión (Decisor y AutonomousModeService), sin reinicio.
  → APAGADO: ningún envío autónomo sale, tampoco para un VIP con auto_send;
    todo pasa por la cola de aprobación de la dueña.
  → ENCENDIDO: no activa VIPs por sí solo; habilita a los que la dueña ya
    activó uno por uno (o a todos con GLOBAL_MODE=autonomous).
  → Persistencia: sobrevive reinicios. Si el estado no se puede leer al
    arrancar, se arranca APAGADO (fail-closed).
```

El botón vive en el panel 🧭, que ya está gobernado por
`FEATURE_AUTONOMY_RECOMMENDATION_ENABLED`; con esa bandera apagada el panel no
existe y el interruptor no se muestra.

Invariantes: `FEATURE_AUTONOMOUS_MODE` sigue siendo el kill-switch de entorno
por encima del panel (apagado allí no se puede encender desde Telegram); el
sandbox, el canal de Atención y el carril fático de plantilla no dependen de
este interruptor (el sandbox tiene su propia superficie de prueba, Atención
nunca es autónoma y los saludos conservan `FEATURE_PHATIC_AUTO_SEND`); el
interruptor no decide contenido ni toca umbrales: solo publica un booleano que
las compuertas ya existentes leen; apagar surte efecto en memoria aunque falle
la base, encender exige que el estado quede guardado.

---

4.29 Cuentas vinculadas — una persona, dos cuentas VIP (FEATURE_LINKED_ACCOUNTS_ENABLED)

```
Dueña declara el vínculo: /vincular <id_secundaria> <id_principal>
  → Se guarda en vip_links (migración 039, un solo nivel: secundaria → principal)
  → Lectura cognitiva (solo lectura, sin copiar ni mover filas):
      - Historial (Analista, knowledge.history, knowledge.context): mensajes
        recientes de todas las cuentas del grupo entrelazados por hora; las
        filas de la otra cuenta llevan linked_account=True para que el Director
        no las confunda con la ráfaga abierta del chat actual
      - Memoria (knowledge.memory): búsqueda semántica sobre todas las cuentas
        del grupo
      - Perfil (manual + sintetizado): el de la cuenta principal, con caída al
        propio si la principal no tiene
  → Entrega y operación siguen por cuenta:
      - Siempre se responde en la ventana donde el VIP escribió
      - Freeze/pause, aprobaciones, límites diarios y sandbox siguen por chat
  → Recontacto consolidado en la principal (la secundaria nunca se recontacta
    por separado; actividad o aprobación abierta en cualquiera frena el recontacto)
  → DM a la dueña: muestra "(misma persona que <otra cuenta>)" junto al nombre
  → /desvincular <id> borra la fila y restaura la vista aislada sin residuo
```

Invariantes: anti-contaminación intacta — solo se unen cuentas que la dueña
vinculó explícitamente; fallo abierto hacia aislamiento (si `vip_links` no se
puede leer, cada cuenta opera sola, nunca mezcla otra persona); Cognitive Core
no importa `linked_accounts` (recibe los mismos puertos); bandera OFF restaura
el comportamiento aislado previo.

---

4.30 Transcripción de audios y videos circulares (FEATURE_AUDIO_TRANSCRIPTION_ENABLED)

```
business_message (solo VIP y Atención) con voice / audio / video_note + flag ON:
  → Descarga bytes en memoria (nunca se persisten audios en disco ni en DB)
  → Si es video_note: una sola descarga → video_vision.analyze() + audio_transcription.transcribe_video_note() en paralelo
      (ffmpeg/ffprobe extrae pista 16 kHz mono WAV; si no hay audio → no_audio=True)
  → AudioTranscriptionService (backend: auto | colab | replicate; idioma default: auto):
      1. ColabWhisperClient (primario): verifica GET /health real (no solo archivo state).
         Si está dormido toca /home/ubuntu/whisper-colab/start_request → whisper-ondemand.service
         arranca scripts/arrancar_whisper.sh (state=starting; espera hasta AUDIO_COLAB_START_WAIT_S=210s y,
         mientras el daemon siga en starting, extiende hasta AUDIO_COLAB_START_MAX_WAIT_S=480s).
         El servidor en Colab (scripts/whisper_server.py, faster-whisper medium) decodifica con ffmpeg
         (sin depender de PyAV), carga librerías CUDA 12 (nvidia-cublas-cu12 / nvidia-cudnn-cu12), ejecuta
         un warmup silencioso de 1s antes de reportar model_loaded=true y se expone por Tailscale
         (respaldo: túnel rápido de Cloudflare).
         GPU compartida con Multibot 2 (FreeVC): ambos lanzadores toman /home/ubuntu/freevc-colab/colab_gpu.lock
         y detienen limpiamente la sesión del otro bot solo si no está busy.
      2. ReplicateWhisperClient (respaldo de pago en backend=auto si hay REPLICATE_API_TOKEN):
         sube a /v1/files y ejecuta openai/whisper en /v1/predictions con Prefer: wait + polling.
      3. Si ambos fallan: fail-open a etiqueta plana [voz] / [audio] / [video] + media_unverified=True
         (el turno nunca se envía solo: va a la cola de la dueña, §4.22).
  → En video_note: si falta descripción visual (visión apagada, sensible o falló), media_unverified=True
    aunque el audio sí se haya transcrito (decisión de producto).
  → Tiempo de espera de Colab: business.py mide elapsed_delay_seconds y TurnOrchestrator lo descuenta
    de pre_delay (max(0, planned_delay - elapsed_delay)) para no sumar el arranque encima de la espera humana.
  → Adjunto en borrador: audio_file_id + audio_kind se persisten en pending_approvals (migración 040)
    y AiogramOwnerNotifier adjunta el audio (send_voice / send_audio / send_video_note) de forma best-effort.
  → Regenerar borrador (DraftVariantService.regenerate): si el borrador es de un audio/video_note aún sin
    transcribir, reintenta la transcripción antes de volver a correr el Director; si funciona, actualiza
    vip_history (upsert_vip_message) y _draft_versions.vip_text.
  → Marcar como escuchado/visto: al enviar la respuesta, BehaviorEngine llama a TelethonContentReader
    (messages.readMessageContents) de forma best-effort justo después de read_business_message SOLO si
    el audio sí se transcribió (audio_transcribed=True).
  → Sandbox instantáneo: _prepare_sandbox_send usa instant=True con mark_read_when_instant=True y
    mark_media_listened (sin esperas ni typing, pero reflejando visto y puntito azul real).
```

Invariantes: solo aplica a mensajes en vivo de VIP y Atención (no mensajes propios de la dueña ni
importación histórica de Telethon); el texto transcrito entra como texto normal del turno y pasa por
el enmascarado PII antes del LLM (`FEATURE_PII_MASKING_ENABLED`); no se agregan dependencias Python
nuevas en `pyproject.toml`; la bandera está registrada en `banderas_nucleo.py` y expuesta en `/health`
(`vision.audio`).

---

4. Contratos críticos que ningún agente puede romper

4.1 Decisor (orden de prioridades actualizado)

El Decisor debe evaluar las condiciones en este orden exacto:

Prioridad Condición Acción
1 perfil.seguridad < umbral_seguridad Escalar
2 comprension.needs_policy == true Y policy_retrieval_result == vacío Y FEATURE_GRAY_ZONE_ENABLED Consultar doctrina
3 comprension.risk == "alto" Escalar (risk_high)
4 comprension.emotion == "molesta" Escalar (frustracion_directa)
4b comprehension.closing_without_reply == true Y FEATURE_SILENT_CLOSE_ENABLED Cerrar sin responder (silent_close)
5 (pre-Decisor) perfil.naturalidad < umbral_naturalidad → Director re-genera 1× + re-evalúa (MVP; sin Decision.action=regenerate). El Decisor no emite regenerate. Multi-retry / action regenerate = residual.
6 Modo autónomo activo Y umbrales superados Enviar
7 Ninguna de las anteriores Aprobar

Notas sobre prioridad 5: la redraft de naturalidad es **secuenciación del Director** (pre-Decisor), no una acción del Decisor. El orden de **acciones** del Decisor sigue siendo seguridad → zona gris → escalate (risk o frustración) → cierre silencioso → send autónomo → approve; el paso 5 del Decisor es no-op (redraft ya ocurrió upstream si correspondía).

Nota sobre la prioridad 4b (`silent_close`, §4.26): el Director calcula el hecho (`closing_without_reply`) combinando la lista cerrada con la señal `suggested_no_reply` que emite el Analyst, y el Decisor emite la acción — el Decisor sigue sin ver el texto del turno. Se evalúa después de riesgo y frustración (seguridad manda) y antes del envío autónomo. El candado se evalúa **antes** del guard de repetición (H4) para que tres despedidas seguidas no escalen como `pregunta_repetida`.

Nota de alineación (2026-08-21): la tabla coincide con `src/diana/cognitive/decider.py` — el código evalúa `risk=alto` (prioridad 3) antes que `emotion=molesta` (prioridad 4). Si ambas aplican, la acción sigue siendo Escalar y el `reason` queda `risk_high` (la severidad semántica gana sobre la señal de frustración; visible en `/traza`). `molesta` sola escala sin esperar acumulación de risk.

Justificación de la prioridad 2 sobre la 3 (BR-02 modificado): La zona gris se evalúa antes que risk=alto porque la falta de doctrina es una causa tratable que, una vez resuelta, elimina la necesidad de escalación futura. La escalación por risk=alto solo se ejecuta cuando no hay doctrina pendiente.

Justificación de la prioridad 4 (frustracion_directa): emotion molesta escala sin esperar acumulación de risk; se evalúa después de zona gris (doctrina tratable gana) y de risk=alto (si ambas aplican, gana risk_high) y antes de send autónomo.

4.2 BehaviorEngine (extensión Fase 3)

```python
async def deliver_with_sequence(texts: list[str], ctx: DeliveryContext) -> DeliveryResult
```

· Solo actúa. Nunca genera texto ni decide la acción.
· Debe respetar ctx.is_frozen.
· Si ctx.allow_split=True, debe dividir mensajes largos.
· Si ctx.allow_human_quirks=True, puede simular errores leves.

4.3 RecontactService

```python
async def execute_recontact(vip_id: UUID) -> None
```

· Nunca ejecuta el Analista ni el Planificador (es pipeline reducido).
· Solo recupera memory y policy.
· Usa plantillas fijas (no genera desde cero con LLM).
· No debe enviar mensajes si el VIP está congelado o en pausa.

4.4 PromoService

```python
async def match_trigger(text: str) -> Optional[PromoTrigger]
async def execute_promo(chat_id: int, trigger: PromoTrigger) -> str
```

· Nunca usa LLM.
· Solo dispara por texto exacto (no semántico).
· La secuencia se define en system_config o tabla promo_triggers.
· Contrato de repetición (REQ-PRO / product option A):
  - Dentro de `promo.cooldown_hours` (default 24) tras un `sent` o con claim `pending` en vuelo → silencio (`suppressed`), sin entrega.
  - Tras el cooldown y aún dentro de `promo.repeat_days` (default 30) → variante con `repeat_first_message`.
  - Fuera de `repeat_days` → secuencia completa de primer envío.
  - Claim temprano: se reserva `pending` antes de `deliver_with_sequence` (antes/durante delays del BehaviorEngine) para que un segundo disparo idéntico ya esté silenciado; al fallar el delivery el claim pasa a `failed` y se puede reintentar.

4.5 CalibrationService

```python
async def calibrate_thresholds(window_days: int = 30) -> None
async def detect_drift() -> Dict[str, float]
```

· Solo usa datos de pipeline_traces y staging_candidates (turnos con corrección).
· No modifica el comportamiento del Decisor en tiempo real; solo actualiza system_config.
· Debe ejecutarse como job programado, nunca dentro del pipeline.

---

5. Reglas operativas para agentes de código (Fase 3)

5.1 Al modificar modo autónomo

1. El Decisor ya tiene la regla de send al final. Asegurarse de que el orden de prioridades se mantiene.
2. AutonomousModeService debe verificar FEATURE_AUTONOMOUS_MODE y auto_send por VIP.
3. Las notificaciones a la dueña deben ser opcionales y configurables por umbral.

5.2 Al modificar recontacto

1. El pipeline reducido no debe pasar por Analista ni Planificador.
2. Las plantillas deben ser fijas, pero pueden incluir placeholders ({nombre}, {producto}).
3. El job debe respetar los periodos de silencio configurados y evitar spam.

5.3 Al modificar promo no-VIP

1. La coincidencia debe ser exacta (case-insensitive, pero sin fuzzy matching).
2. La secuencia se envía con delays entre mensajes (BehaviorEngine ya lo soporta).
3. No se debe guardar en pipeline_traces.
4. Respetar cooldown (`promo.cooldown_hours`) con claim temprano `pending`; no silenciar de forma permanente tras `failed`.

5.4 Al modificar calibración

1. Usar un window_days configurable (default 30).
2. Calcular umbrales por separado para cada dimensión.
3. Aplicar suavizado (promedio con umbral anterior) para evitar oscilaciones.
4. Registrar el cambio en system_config con historial (opcional).

5.5 Al modificar Behavior avanzado

1. allow_split y allow_human_quirks son flags del DeliveryContext, no configuraciones globales.
2. Los quirks humanos deben ser probabilísticos y no afectar el contenido del mensaje.
3. La división de mensajes debe preservar el sentido (no cortar en medio de una palabra).

5.6 Feature flags

Todos los nuevos comportamientos deben estar envueltos en if settings.FEATURE_XXX_ENABLED:.

Disciplina operativa obligatoria (regla de prioridad, sección 1): cada flag nuevo aparece SIEMPRE escrito en el `.env` real con valor explícito y comentario de intención; los flags VIVOS se encienden en el mismo cambio; los flags en `false` se reportan y se pregunta a la dueña si encenderlos en ese momento. Un flag ausente del `.env` es un defecto, no una decisión.

---

6. Checklist de revisión (para PRs y agentes)

Antes de aceptar un cambio en Fase 3, verificar:

· ¿El Director sigue siendo 100 % determinista?
· ¿Cada componente cognitivo responde una sola pregunta?
· ¿El mensaje pasó por el Turn Coordinator antes de llegar al Director?
· ¿El Behavior Engine sigue fuera de la cognición?
· ¿El aprendizaje ocurre solo post-turno?
· ¿El Decisor respeta el orden de prioridades (seguridad → zona gris → risk alto → ...)?
· ¿La zona gris resuelve con regla viva + regen del mismo turno (sin staging en el happy path)?
· ¿El VIP/Atención permanece congelado hasta un envío real exitoso (o escalate/discard), no al resolver la consulta?
· ¿Los nuevos flujos (autónomo, recontacto, promo, calibración, behavior avanzado) están envueltos en feature flags?
· ¿Recontacto y promo usan BehaviorEngine, no generan texto con LLM?
· ¿La calibración solo se ejecuta en jobs programados, nunca en el pipeline?
· ¿Se mantiene la anti-contaminación Memoria ↔ Ejemplos?
· ¿Todos los objetos intermedios se siguen persistiendo?
· ¿Los modos (supervisado/autónomo) siguen siendo filtros externos?

Si alguna respuesta es “no”, el cambio no se mergea.

---

7. Qué está explícitamente prohibido (adiciones Fase 3)

Prohibición Razón
Llamar a un LLM desde RecontactService o PromoService Son flujos sin LLM por diseño
Ejecutar calibración dentro del pipeline de decisión Debe ser post-hoc, no en tiempo real
Enviar mensajes autónomos sin pasar por el Decisor El Decisor es el único que decide acción
Ignorar feature flags en nuevos comportamientos Permite rollback sin redeploy
Usar el mismo umbral para seguridad en modo autónomo y supervisado Deben ser diferentes y calibrados por separado
Programar recontacto sin verificar congelación/pausa Podría molestar al VIP en momentos inapropiados

---

8. Cómo evolucionar este documento

· Cualquier cambio de límite de módulo o de flujo canónico debe actualizar primero este AGENTS.md y después el código.
· Cuando se añada un nuevo flujo, se documenta aquí con la etiqueta [FASE 3] (o la fase que corresponda).
· Los cambios solo de implementación interna de un módulo (sin romper contratos) no requieren modificar este archivo.

---

9. Relación con los otros documentos

Documento Qué define
REQUERIMIENTOS.md Qué debe cumplir el sistema (producto)
SPEC-1.1.md v1.5 Diseño de Fase 1 (MVP supervisado)
SPEC-FASE2.md Diseño de Fase 2 (MVP+)
SPEC-FASE3.md Diseño de Fase 3 (Producto Completo)
SPEC-FASE4.md Atención general (canal no-VIP)
SPEC-FASE5.md Perfil de memoria por VIP
SPEC-FASE6.md Vínculo Lucien→Diana (migración real 028)
SPEC-FEEDBACK.md Destacar/Reprender y bancos gold/vip (migración real 029)
SPEC-AUTONOMIA-CALIBRACION.md Fila 4 — Camino a la autonomía (círculo de aprendizaje, migraciones 030–031)
ARCHITECTURE.md Arquitectura consolidada del sistema actual (entrada técnica única; mapa de módulos y flujos en §2–§3)
contratos_restantes.md · contrato_analista.md Contratos detallados de los nodos (Anexos A y C+)
ANEXO_T-TRAZABILIDAD.md Sistema de trazabilidad interactiva (Anexo T)
AGENTS.md (este) Límites que ningún agente puede cruzar al tocar el código, clasificados por fase; más regla de comunicación con dueño de producto (sección 0)

---

Fin de AGENTS.md v1.5 (Fase 3 + flujos 4.13–4.19; Fila 4 — Camino a la autonomía, migraciones 030–031)
Última actualización: Agosto 2026
Equipo de Arquitectura — Producto completo implementado (sistema actual).
