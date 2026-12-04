# Kit de auditoría de contratos — DianaV2

## Qué contiene (versión 2026-10-24)
- `audit/ESTADO-ACTUAL.md` — el semáforo de hoy por contrato y el orden de lo siguiente. Empieza por aquí.
- `audit/ESTRATEGIA-EQUIPO-CONTRATOS.md` — estrategia de despliegue en paralelo del equipo de 13 agentes para las Rondas 1 a 6.
- `.claude/skills/contract-proof/` — el método (niveles E0–E4, sabotaje, patrones de prueba).
- `.claude/agents/` — 13 agentes especializados:
  - **Dirección:** `00-coordinador-rondas`.
  - **Exploración y búsqueda (solo lectura):** `01-cartografo-contratos`, `02-rastreador-cableado`, `05-auditor-banderas`, `07-inspector-datos`, `08-buscador-silencios`.
  - **Pruebas, privacidad, sabotaje y vigilancia:** `03-probador-efectos`, `04-saboteador`, `09-auditor-privacidad`, `10-ingeniero-vigilantes`.
  - **Dictamen y post-auditoría (con OK de la dueña):** `06-arbitro-reportero`, `11-cirujano-arreglos`, `12-alineador-documentos`.
- `audit/tools/wiring_scan.py` — escáner estático de cableado.
- `audit/contracts/` — 3 contratos piloto ya trazados.
- `audit/ENTORNO.md` — cómo correr las pruebas aquí (venv, Docker, copia de la base real).
- `audit/LINEA-BASE-E2E.txt` — línea base de la suite e2e.
- `audit/vigilantes.sql` — vigilantes V1–V7 para producción.
- `audit/PILOT-REPORT.md`, `audit/WIRING_SCAN.md`, `audit/INVESTIGACION-A/B/C.md` — resultados y cierre de la primera pasada.

## Instalación (Claude Code, en la raíz del repo DianaV2)
En este repo ya está instalado en su sitio. Para portarlo a otro repo, copia `.claude/`,
`audit/` y `tests/audit/conftest.py` (las fixtures que el probador da por cableadas).
Requiere Docker para las pruebas E2 (testcontainers) y `pip install -e ".[dev]"`.
El entorno concreto de esta máquina está en `audit/ENTORNO.md`.

## Orden de uso por área
1. `cartografo-contratos` → fichas.
2. `rastreador-cableado` + `auditor-banderas` (en paralelo).
3. `probador-efectos` → pruebas en `tests/audit/`.
4. `saboteador` → sin esto no hay verde.
5. `arbitro-reportero` → `audit/REPORTE.md`.

Prompt de arranque sugerido:
> Usa la skill contract-proof. Área: modo sombra. Ejecuta los agentes en orden y entrégame audit/REPORTE.md.

## Regla de oro
Solo E3/E4 es ✅. Sin sabotaje documentado, no hay verde.
