# Estrategia de despliegue del equipo de agentes para el resto de los contratos

**Fecha:** 2026-10-24 · **Worktree de trabajo:** `/tmp/diana-auditoria-equipo` (rama `audit/equipo-y-estrategia`)
**Objetivo:** Revisar y blindar con pruebas de efecto real (E3) y vigilancia diaria (E4) los **22 contratos restantes** del mapa de auditoría, desplegando un equipo de agentes que trabaje en paralelo sin pisarse y sin tocar el árbol donde corre el bot en producción.

---

## 1. Qué nos enseñaron las primeras rondas (por qué hacían falta más agentes)

Los **6 agentes originales** (`01-cartografo`, `02-rastreador`, `03-probador`, `04-saboteador`, `05-auditor-banderas`, `06-arbitro`) funcionaron muy bien para demostrar el método, pero al usarlos en la práctica aparecieron **cuatro huecos operativos**:

1. **Sospechas que solo se aclaran midiendo en datos reales:** En el piloto y en la Ronda 2 aparecieron alarmas ("14 turnos sin sombra", "18 entregas sin historial", "2 perfiles en ceros"). Leer código no alcanzaba: hubo que medir conteos y fechas reales en la base (en modo solo lectura y sin abrir conversaciones) para descubrir cuáles eran rutas normales del negocio (promociones, saludos, sandbox) y cuáles eran defectos reales (como el 45 % de reacciones perdidas por formato de fecha).
2. **Fallos silenciosos transversales:** El Rastreador sigue el camino de un contrato, pero muchos errores viven cruzados entre módulos: tareas en segundo plano que se pierden, guardados que pisan datos previos con vacío, o interruptores puestos en dos lugares distintos.
3. **Pruebas de frontera externa y privacidad:** Probar que una foto con DNI o tarjeta **no sale del servidor** hacia el proveedor externo o que un VIP nunca ve la memoria de otro requiere un tipo de prueba distinto al de "se guardó una fila en la base".
4. **Vigilantes que dan falsas alarmas si no se prueban antes:** Escribir una alerta diaria en papel no alcanza; si no se prueba antes contra la copia de datos reales, avisa todos los días por casos legítimos (como pasó con las promociones en V4 o el sandbox en V7).

---

## 2. El equipo completo de agentes (6 existentes + 7 nuevos)

### A. Dirección y coordinación
| Agente | Rol práctico | Cuándo entra |
|---|---|---|
| **00 · Coordinador de Rondas** *(nuevo)* | Organiza qué agentes corren al mismo tiempo, separa sus carpetas para que no choquen y exige que nadie dé por bueno un contrato sin prueba de sabotaje. | Al abrir y cerrar cada ronda |

### B. Exploración, búsqueda y diagnóstico (corren juntos y en paralelo — solo lectura)
| Agente | Rol práctico | Cuándo entra |
|---|---|---|
| **01 · Cartógrafo de Contratos** *(existente)* | Traduce documentos y reglas de negocio en fichas claras: qué promete el bot y cómo se comprueba. | Cuando falta la ficha de un contrato (Ronda 6) |
| **02 · Rastreador de Cableado** *(existente)* | Sigue el recorrido de un mensaje desde que entra hasta que se guarda o se envía, anotando dónde se puede cortar el camino. | Oleada 1 de cada ronda |
| **05 · Auditor de Banderas** *(existente)* | Revisa los interruptores del sistema para detectar funciones apagadas sin aviso o interruptores duplicados. | Oleada 1 de cada ronda |
| **07 · Inspector Forense de Datos** *(nuevo)* | Mide conteos, fechas y estados reales en la base (solo lectura, **sin leer jamás conversaciones**) para confirmar si un problema ocurre de verdad hoy. | Oleada 1 y ante cualquier sospecha |
| **08 · Buscador de Silencios** *(nuevo)* | Busca en bloque errores que el sistema se traga sin avisar, guardados que borran datos anteriores y tareas sueltas. | Oleada 1 de cada ronda |

### C. Pruebas de efecto real y blindaje (ejecución contra copia de base real)
| Agente | Rol práctico | Cuándo entra |
|---|---|---|
| **03 · Probador de Efectos** *(existente)* | Escribe y corre pruebas reales de punta a punta para un contrato asignado (un archivo por contrato para poder correr varios en paralelo). | Oleada 2 de cada ronda |
| **09 · Auditor de Privacidad y Fronteras** *(nuevo)* | Especialista en comprobar que fotos con documentos, videos o datos personales **no salgan del servidor** y que la memoria de un VIP o el Sandbox nunca contaminen a otro. | Oleada 2 (Rondas 2, 3 y 4) |
| **04 · Saboteador** *(existente)* | En una copia aparte y descartable, desconecta cada pieza a propósito y comprueba que la prueba falle de verdad. | Oleada 3 de cada ronda |
| **10 · Ingeniero de Vigilantes** *(nuevo)* | Crea la alarma diaria de producción y la prueba contra la copia de datos reales para que avise si algo se rompe sin dar falsas alarmas. | Oleada 3 de cada ronda |

### D. Dictamen y cierre (post-auditoría)
| Agente | Rol práctico | Cuándo entra |
|---|---|---|
| **06 · Árbitro y Reportero** *(existente)* | Traduce todos los hallazgos a lenguaje de negocio claro para ti: semáforo, impacto y decisiones. | Oleada 4 (cierre de ronda) |
| **11 · Cirujano de Arreglos** *(nuevo)* | **Solo si tú lo autorizas**, repara en una copia aparte el defecto encontrado y lo entrega probado. | Después del reporte, con tu OK |
| **12 · Alineador de Documentos** *(nuevo)* | **Solo si tú lo autorizas**, corrige documentos viejos que contradicen lo que el sistema hace hoy. | Después del reporte, con tu OK |

---

## 3. Cómo trabajan en paralelo sin estorbarse (Flujo por Oleadas)

Para ir rápido sin poner en riesgo el bot ni mezclar cambios, cada ronda se ejecuta en **4 oleadas**:

```mermaid
flowchart TD
    O0["00 · Coordinador abre la ronda en /tmp/diana-auditoria-equipo"] --> O1A & O1B & O1C & O1D
    subgraph Oleada_1 ["Oleada 1: Búsqueda y Diagnóstico en Paralelo (Solo Lectura)"]
        O1A["02 · Rastreador (camino por contrato)"]
        O1B["05 · Auditor de Banderas (interruptores)"]
        O1C["08 · Buscador de Silencios (fallos ocultos)"]
        O1D["07 · Inspector de Datos (conteos reales sin leer chats)"]
    end
    O1A & O1B & O1C & O1D --> O2A & O2B & O2C
    subgraph Oleada_2 ["Oleada 2: Pruebas Reales en Paralelo (1 archivo por agente)"]
        O2A["03 / 09 · Probador Contrato 1 (test_C_X.py)"]
        O2B["03 / 09 · Probador Contrato 2 (test_C_Y.py)"]
        O2C["03 / 09 · Probador Contrato 3 (test_C_Z.py)"]
    end
    O2A & O2B & O2C --> O3A & O3B
    subgraph Oleada_3 ["Oleada 3: Sabotaje y Vigilancia (Copia Descartable)"]
        O3A["04 · Saboteador (en /tmp/diana-sabotaje-ronda)"]
        O3B["10 · Ingeniero de Vigilantes (cero falsas alarmas)"]
    end
    O3A & O3B --> O4["06 · Árbitro y Reportero (Semáforo y decisiones para la dueña)"]
    O4 -. "Solo con tu OK explícito" .-> O5["11 · Cirujano de Arreglos / 12 · Alineador de Docs"]
```

### Reglas de aislamiento para que el equipo no choque:
1. **Producción intocable:** `/home/ubuntu/repos/DianaV2` queda siempre fijo en `main`.
2. **Un archivo por Probador:** En la Oleada 2, cada `probador-efectos` o `auditor-privacidad` escribe únicamente su propio archivo `tests/audit/test_<ID>.py`. Así 3 o 4 agentes pueden construir pruebas a la vez.
3. **El Saboteador vive en su propia caja:** Como el `saboteador` rompe código a propósito para ver si las pruebas saltan, nunca lo hace en la carpeta del equipo (`/tmp/diana-auditoria-equipo`), sino en una copia temporal suya (`/tmp/diana-sabotaje-<ronda>`) que se borra al terminar.

---

## 4. Plan de ataque para los 22 contratos restantes (6 Rondas)

### 🔴 Ronda 1 — Ningún VIP se queda colgado ni recibe respuestas viejas
- **Contratos:**
  1. `C-ESC-01` — Escalación a la dueña y reanudación por "Falso positivo".
  2. `C-GRZ-01` — Zona gris: congelar el chat, aplicar tu regla en el mismo turno y no descongelar hasta enviar.
  3. `C-SUP-01` — Un solo turno vivo por chat: si el VIP vuelve a escribir, se cancela el anterior.
- **Escuadrón asignado:** Coordinador + Rastreador (×3) + Buscador de Silencios + Inspector de Datos + Probador (×3) + Saboteador + Ingeniero de Vigilantes + Árbitro.

### 🔴 Ronda 2 — Blindaje de privacidad (lo que nunca debe salir del servidor)
- **Contratos:**
  4. `C-PRV-01` — Fotos: bloquear documentos de identidad y tapar tarjetas/claves antes de describir.
  5. `C-PRV-02` — Videos: revisión cuadro por cuadro antes de salir al proveedor externo.
  6. `C-PII-01` — Texto: ocultar teléfonos, correos y tarjetas antes de enviar al modelo y restaurarlos al volver.
- **Escuadrón asignado:** Coordinador + Rastreador + Auditor de Banderas + **Auditor de Privacidad (×3)** + Saboteador + Árbitro.

### 🟠 Ronda 3 — Lo que Diana recuerda y aprende de ti
- **Contratos:**
  7. `C-MEM-01` — Memoria del VIP: guardar hechos, frenar lo sensible hasta tu aprobación y nunca mezclar VIPs.
  8. `C-STG-01` — Correcciones: ninguna corrección enseña sola sin tu confirmación.
  9. `C-FB-01` — Destacar y Reprender completo (incluyendo que el canal de Atención nunca contamine ejemplos VIP).
  10. `C-PRF-01` — Perfil evolutivo del VIP sin contaminar el banco de ejemplos.
- **Escuadrón asignado:** Coordinador + Rastreador + Buscador de Silencios + Inspector de Datos + Probador (×2) + Auditor de Privacidad (×2, por no-contaminación) + Saboteador + Ingeniero de Vigilantes + Árbitro.

### 🟡 Ronda 4 — Envíos cotidianos, saludos automáticos y cierre de Sandbox
- **Contratos:**
  11. `C-PHT-01` — Saludo / check-in puro (el único carril que hoy responde solo) vs. mensaje con contenido importante.
  12. `C-APR-01` — Aprobación → entrega real con comportamiento humano (espera, "escribiendo…", mensajes divididos).
  13. `C-SBX-01` — Terminar el blindaje E3 del Sandbox (sabotaje de métricas ya aisladas + verificar memoria y ejemplos).
- **Escuadrón asignado:** Coordinador + Rastreador + Auditor de Banderas + Probador (×2) + Auditor de Privacidad (×1, sandbox) + Saboteador + Árbitro.

### 🟡 Ronda 5 — Canales de negocio (Promoción, Atención y Vínculo con Lucien)
- **Contratos:**
  14. `C-PRM-01` — Promoción a no-VIP: responder una sola vez por ventana sin caer en bucle.
  15. `C-ATN-01` — Atención general: ventana de 24 h, tope de 20 mensajes y cierre al pagar.
  16. `C-LNK-01` — Vínculo Lucien → Diana: aviso único cuando expulsan a un VIP.
- **Escuadrón asignado:** Coordinador + Rastreador + Inspector de Datos + Probador (×3) + Saboteador + Ingeniero de Vigilantes + Árbitro.

### ⚪ Ronda 6 — Contratos operativos cortos y cierre del mapa
- **Contratos (se crean sus fichas con el Cartógrafo al arrancar la ronda):**
  17. `C-AUT-03` — Reacción del VIP sobre el turno entregado (y verificación del arreglo del job de reacciones).
  18. `C-OPN-01` — Alta de VIP nuevo: preparar borrador para mensajes pendientes sin enviar nunca solo.
  19. `C-DED-01` — No procesar dos veces el mismo mensaje de Telegram.
  20. `C-MET-01` — Que los números de métricas cuenten entregas reales y no solo intenciones.
  21. `C-TRC-01` — Reconstrucción paso a paso de cualquier respuesta (`/traza`).
  22. `C-EVE-01`, `C-HSW-01`, `C-SCH-01` — Eventos temporales, cambio de modelo en caliente y agenda semanal.
- **Escuadrón asignado:** Cartógrafo + Rastreador + Inspector de Datos + Probador + Saboteador + Árbitro.
