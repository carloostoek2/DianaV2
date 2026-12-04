DianaV2 Changelog

Este documento registra cómo ha ido evolucionando Diana y, sobre todo, qué problema intentamos resolver con cada cambio.

La idea no es listar cada modificación del código, sino dejar constancia de las decisiones que han ido convirtiendo a Diana en el sistema que es hoy.

---


El comprobante de pago ya dice cuánto se pagó — 2026-11-25

Cuando un VIP mandaba un comprobante de pago, Diana lo describía como "un comprobante de pago con el importe, la fecha y el beneficiario", pero **nunca decía la cantidad**. No era el modelo: era una instrucción nuestra. La descripción terminaba con "no repitas números, nombres ni datos personales", y el importe es un número, así que lo obedecía y se lo callaba. El resultado es que el borrador de Diana no podía decir "recibí tu pago de $1,250": sabía que había un pago, no de cuánto.

- **Qué cambia para ti:** la descripción de un comprobante, recibo o factura ahora incluye el importe con su moneda. Se probó con un comprobante de ejemplo: antes decía "incluye el importe" sin la cifra; ahora dice "una transferencia exitosa por un importe total de $1,250.00 MXN".
- **Por qué pasaba:** la prohibición de repetir números era una regla general de privacidad. El importe quedó atrapado en ella sin que nadie lo decidiera. Ahora el prompt nombra el importe como la única excepción y enumera lo que sigue prohibido: números de tarjeta, cuenta, folio, teléfono y documento, y nombres. Ante la duda, el modelo calla — un importe que falta se recupera, un dato que se escapa no. Aplica igual a las fotos y a los videos.
- **Un hueco de privacidad que salió en la misma prueba:** un comprobante con "Cuenta destino: 0123 4567 8901 2345" viajaba con la cuenta **legible**. Ese número no es una tarjeta válida y la etiqueta "cuenta destino" no estaba en la lista de datos que se tapan. Se agregaron las formas reales ("cuenta destino", "cuenta de origen", "cuenta receptora", "cuenta del beneficiario", también en inglés). La palabra suelta "cuenta" se dejó fuera a propósito: un ticket de restaurante dice "Cuenta: $450" y taparlo escondería el importe.
- **Etiqueta y número en líneas distintas.** En los comprobantes reales el rótulo y la cuenta suelen ir en renglones separados; tapar solo el rótulo dejaba el número a la vista. Ahora, si el renglón con el dato no trae dígitos, se tapa también el siguiente cuando es (casi) solo un número largo. Fechas y nombres no caen en esa regla.
- Sigue siendo Gemini quien describe las imágenes y nada más se movió en el camino de privacidad: la foto se revisa, se tapa y se verifica en el servidor antes de salir, igual que ayer.
- Qué vigilar: en la traza y en tu cola, la descripción de un comprobante debe traer la cifra (`[imagen: … por un importe de …]`); si aparece una cuenta legible en una descripción, es un hallazgo. La regla vive en AGENTS.md §4.22 (punto 3b).

---


Los saludos se contestan con texto generado, no con plantilla — 2026-11-25

Diana respondía «Hola» y los check-ins cortos («¿cómo estás?», «¿qué tal tu día?») con un pool fijo: «Holis», «Holaa», «Qué tal». Era predecible y sonaba a plantilla, sobre todo cuando la misma frase reaparecía varios días seguidos.

- **Qué cambia para ti:** el turno de saludo corre el pipeline completo y el Generator escribe una respuesta breve y cálida, en las palabras de Diana y acorde a la hora. El clasificador fático sigue decidiendo qué es un saludo corto; lo que cambia es que ya no llena el texto con un pool.
- **Entrega:** se mantiene el carril fático: con la bandera ON se envía directo (mismas puertas de Atención / frozen / paused) y con la bandera OFF queda en tu cola. Un `escalate`, una doctrina o un cierre silencioso nunca se promueven a ese carril.
- **Un saludo diario no es una repetición:** el guard H4 ya no escala los saludos generados como `pregunta_repetida`.
- Los pools quedaron desactivados en el código como referencia, no se borraron. Qué vigilar: los saludos deben sonar naturales y cortos; si uno abre noticias, ofertas o preguntas largas, es un hallazgo. La regla vive en AGENTS.md §4.17.

---


El cierre silencioso solo aplica si Diana ya se despidió — 2026-11-25

El candado de cierre leía la despedida del VIP como motivo suficiente para no responder. En la práctica eso dejaba sin contestar la **primera** despedida («Pasa buena noche hermosa») y, al día siguiente, un «Buenos días» podía caer en el mismo silencio porque la lista de acuses también lo reconocía.

- **Qué cambia para ti:** el silencio solo aplica si el último mensaje saliente de Diana fue una despedida y tiene menos de 6 horas (`CLOSED_WINDOW_HOURS`). La primera despedida del VIP se contesta con una despedida corta; solo su confirmación a la despedida de Diana se lee en silencio. Un saludo (`saludar`) nunca cierra.
- **Por qué 6 horas:** pasado ese plazo, lo que llega es una conversación nueva —«buenos días» a la mañana siguiente— y reabre la charla. No es un cierre pendiente.
- **Fail-safe:** si no se puede leer el timestamp del último saliente, la conversación cuenta como abierta y el VIP recibe respuesta. Un silencio por accidente es peor que una respuesta de más.
- Qué vigilar: una primera despedida sin respuesta es un hallazgo; una confirmación («bye», «gracias, igualmente») después de la despedida de Diana puede cerrarse. La regla vive en AGENTS.md §4.26.

---


La vigilancia dejó de avisar de lo que Diana contestó sola — 2026-11-23

La vigilancia diaria mandaba todos los días un aviso de "lo que decides no quedó guardado" (C-SHADOW-01, vigilante V7), con 17 a 20 casos por corrida y la instrucción de pasarlo al equipo "hoy". Revisado contra la base real, el aviso no tenía nada que revisar: **todas** las filas de esos dos días eran mensajes que Diana contestó sola en modo automático. En esos turnos la dueña no decidió nada, así que no había ninguna decisión suya que se hubiera podido perder.

- **Qué cambia para ti:** el aviso solo va a aparecer si de verdad se pierde una decisión tuya sobre un borrador (aprobar o corregir y que eso no quede guardado). Cuando todo va bien, la vigilancia vuelve a callarse.
- **Por qué pasaba:** el chequeo buscaba "turno entregado con nota del borrador y sin tu decisión guardada". Un envío automático cumple eso por definición: la decisión la tomó el sistema. Se mide contra la base real: de 226 filas históricas, 174 eran autoenvíos; las 52 restantes sí tienen la firma del defecto de septiembre (una aprobación resuelta sin su decisión registrada) y siguen avisando.
- La corrección es la misma que ya tenía el vigilante de escalaciones sin resolver (V3): se excluyen los turnos que decidió el sistema. Sin migración, sin banderas nuevas y sin cambios en lo que Diana hace con los VIP.
- Qué vigilar en los logs: `contract_watchdog_checked vigilante=V7 alertas=0`. La próxima corrida diaria ya no debe mandar el aviso; si volviera a salir con casos `approve`, sería un hallazgo real.

---


Diana por fin se calla en los cierres: el candado reconoce a la gente real — 2026-11-10

El candado para no contestar despedidas y acuses estaba encendido desde el 2026-10-30, pero **nunca se activó ni una vez**: en 168 turnos no hubo un solo cierre silencioso. La causa no era el interruptor, era que el candado exigía que el mensaje llegara **igual a la lista, completo y solo**. Con la gente real eso no pasa: el chat con Hugo de los últimos días lo muestra entero — «Pasa buen día» (la lista tenía las despedidas de la noche, no las del día) y «Que bueno» (no estaba entre los acuses) se contestaron con un mensaje largo; «Pasa buena noche hermosa» tampoco cerraba, porque el apodo «hermosa» bastaba para que no coincidiera.

- **Los apodos y el saludo ya no estorban.** Antes de comparar se reconoce la despedida o el acuse aunque venga acompañado («Pasa buena noche hermosa», «Gracias mi vida», «Hola amor, buenas noches»). Lo único que se descarta es el vocativo y el saludo inicial; el resto del mensaje tiene que seguir siendo una frase de la lista, así que «no te preocupes, linda» o «me gustas mucho, mi amor» siguen el flujo normal.
- **La mitad de los turnos llegaban como ráfaga y no podían cerrar.** Cuando el VIP manda dos o más mensajes seguidos, el sistema los junta en un solo bloque; comparar ese bloque contra la lista hacía imposible que coincidiera. Ahora cada mensaje de la ráfaga se mira por separado: la ráfaga cierra solo si **todos** son despedida o acuse. «Me quedé esperando el video / Descansa» sigue el flujo normal, porque el primero pide algo.
- **Faltaban las frases comunes.** Se agregaron las despedidas del día («pasa buen día», «pasa buena tarde», «que tengas buen día», «que tengas bonita semana», «feliz noche»…) y los acuses que la gente usa para asentir sin pedir nada («que bueno», «que bien», «muy bien», «de nada», «con gusto»…). Los ambiguos («sí», «no», «claro») se dejaron fuera a propósito: también pueden ser la respuesta a una pregunta nuestra.
- **Y lo que ninguna lista va a alcanzar lo lee el Analista.** El Analista ya lee cada mensaje completo, así que ahora también responde una pregunta más: ¿el turno todavía espera respuesta escrita? Esa señal cierra casos como «no te preocupes» o «si ya mucho mejor gracias», que ninguna lista cerrada iba a cubrir. **No cuesta una llamada extra al modelo** (el Analista ya corría) y **nunca se salta una puerta**: si hay pregunta, dinero, un pedido, un saludo, riesgo alto, enojo o una foto sin analizar, el turno se contesta como siempre. Ante la duda, el Analista dice que no: un cierre que se escapó lo corriges tú después, pero un silencio equivocado deja al VIP esperando.
- **Un saludo no es un cierre.** «Hola», «buen día» o «hola bella» esperan su saludo de vuelta; quedarse callada ahí sería peor que contestar.
- Medido contra los mensajes reales de los últimos 12 días, el candado solo (sin la lectura del Analista) pasa de cerrar el 3 % al 7 %, y **incluye los dos casos de Hugo** del 10 de noviembre («Pasa buen día» a las 15:03 y «Que bueno» a las 18:31).
- Sin interruptor nuevo: todo sigue colgando de `FEATURE_SILENT_CLOSE_ENABLED` (encendido en el `.env`). Apagado, Diana vuelve a contestar cada despedida y cada acuse. Sin migración.
- Qué vigilar en los logs: `🤐 Cierre sin respuesta — despedida …`, `… — acuse …` y, la vía nueva, `… — lectura del modelo (model)`. La regla vigente está en AGENTS.md §4.26 y §4.1 (fila 4b).

---


Las doctrinas guardadas se vuelven a encontrar por tema, y llega la regla de conocerse — 2026-10-31

Las doctrinas que la dueña guardaba desde la zona gris casi nunca se volvían a leer. La búsqueda comparaba el mensaje del turno contra el texto exacto de la doctrina con un umbral de 0.80, y en producción una paráfrasis real del mismo caso («¿algún día se me haga conocerte?») daba 0.39, mientras que mensajes cariñosos sin relación daban entre 0.59 y 0.62. Bajar el umbral habría aplicado reglas equivocadas, así que el mismo caso volvía a pedir doctrina aunque ya estuviera resuelto.

- **La doctrina hereda los temas del turno que la originó.** Los temas que el Analista asignó al turno de la consulta se guardan en `gray_zone_queries.topics` y pasan a `policies.temas` al guardar la regla viva, normalizados igual en ambos lados.
- **Se busca por tema antes que por parecido.** Una doctrina aparece si comparte un tema con el turno (la misma regla que ya usaban las políticas del panel), siempre que además se parezca al turno al menos 0.30: sin ese piso, un tema genérico compartido («conexion», «rutina») traería una regla de otro asunto. La búsqueda por parecido literal (0.80) se queda como red para repeticiones casi exactas, y si falla ya no se pierde lo encontrado por tema.
- **Las doctrinas anteriores no cambian.** Quedan sin temas y solo se encuentran por parecido, como antes.
- **Regla nueva en el panel VIP: `conocerse_sin_confirmar`.** Si un VIP pregunta cuándo o cómo conocerse en persona, Diana no lo niega del todo ni lo confirma nunca: lo trata como un «tal vez», con calidez y sin prometer fecha ni lugar. Lleva el tema específico `conocerse`, que se añadió al vocabulario del Analista para pedidos de conocerse, vernos, encuentro o cita. El catálogo VIP quedó en la versión 58; `scripts/add_conocerse_policy.py` la agrega sin duplicarla y avisa que hay que reiniciar el bot.
- **Sobre las cifras de parecido.** Había dos cifras que no cuadraban: el 0.59–0.62 de los mensajes cariñosos (medido en producción contra la doctrina guardada) y el «menos de 0.17» que decía el comentario del piso en el código. Son mediciones distintas. La de producción explica por qué no se podía bajar el umbral de 0.80: sin filtro de tema, ese parecido traería doctrinas ajenas. El piso de 0.30, en cambio, solo se mira **después** de que coincida un tema. El «menos de 0.17» no se pudo reproducir: con el mismo modelo, en local, los mensajes cariñosos dieron entre 0.12 y 0.30 y las paráfrasis entre 0.28 y 0.61 contra la doctrina de conocerse, según cuánto texto tenga. El comentario ya está corregido: el piso es un filtro grueso y lo que más filtra es el tema compartido.
- **Una doctrina que se guardó sin embedding no aparece por tema hasta que se repara.** Si al guardar la regla el embedder falla, la doctrina queda con el marcador de «embedding pendiente» y no se le puede medir el parecido, así que el piso la deja fuera y el caso vuelve a consultarse a la dueña. Es a propósito: sin parecido medible no se aplica la regla (lo mismo que ya pasaba con la búsqueda por parecido). El job de reparación le calcula el embedding al arrancar y cada 30 minutos, y desde ahí se encuentra por tema.
- Interruptor nuevo `FEATURE_DOCTRINE_TOPIC_MATCH_ENABLED`. **En el código nace apagado** (OFF por defecto, fijado por un test); en el `.env` real está encendido. Apagado, la búsqueda vuelve a ser solo por parecido, igual que antes.
- Migración `038` (aplicada en producción, `037 → 038`). El detalle de cómo se encuentra una doctrina está en `docs/ARCHITECTURE.md` §3 (PR [#32](https://github.com/carloostoek2/DianaV2/pull/32), merge [`0d4cc89`](https://github.com/carloostoek2/DianaV2/commit/0d4cc8945f40b01725e69168141f4cc80e65b117)).

---


Diana deja de contestar los cierres y los acuses cortos — 2026-10-30

Cuando el VIP cerraba la conversación («bye», «hasta luego») o solo acusaba recibo («ok», «gracias», «jaja», «👍»), Diana escribía igual. No era un error del modelo: contestar un cierre reabre una plática que el cliente ya había terminado, y se sentía forzado. Ahora, en esos turnos, Diana marca el mensaje como leído y no escribe. Nada de esto lo decide un modelo: un candado de lista cerrada, sin IA, reconoce el cierre, y el turno termina ahí.

- **Solo se calla cuando no hay ninguna duda.** La lista es exacta y corta: despedidas («adiós», «bye», «chao», «hasta luego», «nos vemos», «cuídate», «que descanses», «saludos»…) y acuses («ok», «va», «dale», «listo», «perfecto», «gracias», «jaja», «👍»…). Cualquier otra cosa sigue el flujo normal: un texto más largo, una pregunta, un pedido («mándame», «avísame», «puedes»), una promesa («mañana», «luego»), dinero, media sin revisar, o un VIP molesto, triste, ansioso o con prisa. «Gracias, y otra cosa…» **no** es un cierre: se contesta como siempre.
- **Despedidas de noche añadidas el 2026-11-01, por un caso real:** a las 21:27 un VIP escribió «Pasa buena noche»; no estaba en la lista, «pasa» leía como verbo de pedido y Diana contestó la despedida. Se sumaron «buenas noches», «pasa buena noche», «pasa linda noche», «descansa», «que descanses bien» y «dulces sueños». Ojo: «buenas noches» también sirve para saludar, así que si alguna vez cae como saludo de llegada, esa frase se quita de la lista.
- **Un «ok» que responde una pregunta no es un cierre.** Si el último mensaje de Diana terminaba en «?», el acuse sigue el flujo normal: el VIP está confirmando, no despidiéndose. Y una pregunta del VIP nunca se cierra, ni siquiera con una despedida («ok?», «¿bye?»): ante la duda, se contesta.
- **Ese silencio no cuenta como mala señal.** No baja la confianza, no deja un desacuerdo del borrador simulado, no abre la espera de reacción del VIP y no entra en la tasa de autonomía. Los cierres que **de verdad** quedaron sin respuesta se cuentan aparte, en una línea nueva de las métricas semanales (si apruebas el borrador y se envía, cuenta como un turno normal), y el porcentaje de envíos autónomos ahora se mide sobre los turnos que sí pedían respuesta — esa etiqueta solo cambia cuando en la semana hubo cierres.
- **Nunca queda un mensaje fantasma.** El turno no se marca como «enviado» ni escribe en el historial del chat: no aparece un mensaje de Diana que nadie envió, y el vigilante de turnos sin sombra lo excluye.
- **En supervisado decides tú.** El borrador llega a tu cola como siempre, con el motivo explicado y un botón nuevo: **🤐 Cerrar sin responder**. Solo aparece en esos turnos; en el resto la cola se ve igual que antes. Tocar el botón cancela el borrador y cierra el turno sin mandar nada; si el borrador venía de una regla de doctrina, además se descongela al VIP. Mientras el borrador espera, no se registra nada del turno: si lo apruebas y se envía, se puntúa como cualquier otro; si no lo contestas, no deja señal pendiente.
- **Si algo falla, se te pide a ti.** Si el bot no logra marcar el mensaje como leído, el turno cae a tu cola en vez de quedarse en silencio por accidente.
- **Regenerar, doctrina y falso positivo nunca cierran solos.** Si al regenerar sale un cierre, el borrador vuelve a tu cola con el botón: la decisión es tuya.
- Interruptor nuevo `FEATURE_SILENT_CLOSE_ENABLED` (encendido en el `.env`, con su comentario de intención) y techo de palabras `SILENT_CLOSE_MAX_WORDS=8`. Apagado, Diana vuelve a contestar cada despedida y cada acuse, incluido no marcar leído.
- Qué vigilar en los logs: `🤐 Cierre sin respuesta`, `silent_close_done`, `silent_close_mark_read_failed`. Sin migración. La regla vigente está en AGENTS.md §4.26 y §4.1 (fila 4b).

---


Una foto o un video que no se pudo ver nunca se envía solo — 2026-10-27

En el turno de las 23:22 del 2026-10-27, Gemini no contestó en 15 s (ReadTimeout), la foto quedó como «[imagen]» y el envío automático le respondió al VIP a ciegas, sin que la dueña la viera. El modelo contestaba sin saber qué mostraba la media.

- **Regla de media sin ver:** si el mensaje trae foto o video y quedó sin descripción (visión apagada, filtro local de privacidad o proveedor sin respuesta), el turno va a la cola de la dueña con la foto adjunta y el motivo `media_vision_unverified`. Se aplica antes del gate de autonomía y también en el carril de plantilla de saludo. En supervisado no cambia nada: ya iba a su cola.
- **La marca es del turno, no del texto:** viaja en `VipInboundMessage.media_unverified` desde el handler de negocio y no se escribe en la base ni alimenta memorias o ejemplos.
- **Un tropiezo de red ya no cuesta la imagen:** la descripción de una foto se reintenta una vez antes de darse por vencida, y el plazo por intento (`GEMINI_VISION_TIMEOUT_S`) sube de 15 s a 30 s en el default de Settings. Con 15 s y sin reintento, cerca de 1 de cada 4 fotos reales llegaba como «[imagen]». El valor operativo vive en el `.env`.
- Qué vigilar en los logs: `autonomous_media_unverified_demoted`, `image_describer_retrying` e `image_describer_failed_fail_open`.
- Sin migración y sin interruptor nuevo. La regla vigente está en AGENTS.md §4.8 y §4.22 (commit directo `ec78385`).

---


El envío automático espera de 6 a 10 minutos, también para el VIP activado desde el panel — 2026-10-27

Decisión de producto del 2026-10-27: el envío autónomo debía esperar más antes de contestar. Además, el VIP activado desde el panel (`vips.auto_send`) con el modo general en supervisado se enviaba a los 120 s, porque la espera previa se resolvía solo con el modo general del sistema. Producción lo mostraba en cada turno: `pre_delay_s=120 mode=supervised` en turnos que el Decisor había mandado como `send/autonomous_ok`. Y el panel decía «el interruptor maestro está apagado» aunque ya estuviera encendido.

- **Espera del envío autónomo:** entre 6 y 10 minutos, variable en cada mensaje (`DELIVERY_AUTONOMOUS_DELAY_MIN=360` y `DELIVERY_AUTONOMOUS_DELAY_MAX=600` en el ejemplo del `.env`). El supervisado no cambia: el borrador llega a la cola de la dueña a los 2 minutos. Los valores operativos viven en el `.env`; los defaults de Settings (3–8 min) son solo la red de seguridad de un entorno fresco.
- **El VIP activado también espera lo del autónomo:** sin perfil de canal explícito, el modo general es solo el piso y `auto_send` lo sube a autónomo. Un perfil de canal con `delivery_mode` explícito sigue siendo definitivo (REQ-ATN-05).
- **Un fallo al leer el VIP no aborta el turno:** se conserva la espera corta (log `effective_mode_autonomous_check_failed`).
- **Interruptor maestro (`FEATURE_AUTONOMOUS_MODE`) encendido:** habilita la activación por VIP desde el panel, pero el envío real sigue necesitando la segunda puerta (`GLOBAL_MODE` autónomo o `vips.auto_send`). Sin VIP activado nada se envía solo.
- **Textos del panel al día:** el modo sombra lee el estado real de la bandera, y la sección 🧭 Camino a la autonomía explica la doble puerta sin afirmar un estado fijo.
- Sin migración (commits directos `bd12c93` y `6d56844`).

---


Fotos y videos que no se pudieron revisar no salen del servidor — 2026-10-25

Ronda 2 de la auditoría, contratos C-PRV-01 (fotos) y C-PRV-02 (video). Que el OCR no encontrara texto se tomaba como imagen limpia, aunque una foto borrosa, plana o con marcas ilegibles también devuelve poco o ningún texto. Un documento con un número de 16 dígitos podía viajar, una tarjeta escrita con puntos no se reconocía, los videos de más de 30 s se muestreaban de menos y, si la visión fallaba de forma imprevista, la imagen salía igual. La regla ahora es una sola: solo viaja lo que la revisión local dio por limpio.

- **Texto escaso no es imagen limpia:** si el OCR lee muy poco, la sonda local (nitidez, contraste, cajas con texto) decide. Si la imagen es ilegible o no hay con qué verificarla, se queda para revisión manual de la dueña. Una foto normal sin texto sigue describiéndose.
- **Identidad y tarjetas:** un documento de identidad gana sobre todo lo demás y no sale nunca, ni tapado. Las tarjetas se detectan con el mismo detector que el texto (con puntos, espacios duros y saltos).
- **Video:** el muestreo tiene que cubrir el video entero. Si dura más de la ventana cubierta (30 s a un cuadro por segundo) o su duración es desconocida, no sale. Un cuadro que no se puede verificar bloquea el video completo, y los cuadros que viajan se re-codifican a JPEG con un MIME coherente con los bytes.
- **Fallo imprevisto de la visión:** antes la imagen salía igual (fail-open); ahora no sale, se marca sensible (`vision_error`) y el fallo queda contado. La foto sigue llegando al mensaje de aprobación para que la dueña la revise.
- **`/health` publica la visión:** bandera, si puede operar (clave de Gemini presente) y la actividad del proceso desde el arranque (analizadas, sensibles, descritas y fallidas, por foto y por video). Es informativo y no cambia `status`.
- Sin migración y sin interruptor nuevo (commit directo `f4ce88a`).

---


Los datos personales se tapan en todos los formatos y no se cuelan en los logs — 2026-10-25

Ronda 2 de la auditoría, contrato C-PII-01. Había cuatro huecos medidos: tarjetas que el detector no reconocía, registros de error que repetían texto personal, la clave de API en el log del cambio de proveedor y la exportación de trazas escrita dentro del repo.

- **Tarjetas en cualquier formato:** con puntos, espacios duros (U+00A0), tabulaciones, saltos de línea o guiones, y una tarjeta pegada a su CVV. El detector vive en un solo lugar (el enmascarador de texto), valida Luhn en el borde del grupo, y las visiones de foto y video lo reutilizan.
- **Registros de error sin contenido:** donde se registraba la excepción completa ahora se registra solo su tipo: memoria, extracción de memoria, síntesis de perfil, propuesta de zona gris y recontacto.
- **Cambio de proveedor en caliente:** la clave de API ya no puede quedar en el log.
- **Exportación de trazas (`scripts/export_llm_prompt.py`):** se niega a correr sin `--allow-pii` (una variable de entorno no cuenta como consentimiento), escribe por defecto fuera del repo (`~/diana-exports`) con permisos `0600` y deja una línea de auditoría con el turno y la hora, nunca el contenido. `.gitignore` protege `docs/prompt-llm-turno-*.md` si se usa un `--out` dentro del repo.
- Sin migración y sin interruptor nuevo (commits directos `0daf6c3` y `c12a95a`).

---


La reacción del VIP se vuelve a clasificar, el recontacto queda declarado y V4 mide solo turnos VIP — 2026-10-25

Los tres pendientes del índice de auditoría. El job de respaldo de la reacción del VIP (C-SHADOW-01) exigía un `datetime`, pero el historial entrega la marca de tiempo como texto ISO, así que descartaba todas las filas y cerraba la ventana como `silence` aunque el VIP hubiera contestado. El recontacto aparecía como bandera apagada sin declarar. Y V4 contaba como fallas las promociones a chats sin VIP.

- **Reacción del VIP:** el job normaliza los dos formatos de fecha (texto ISO y `datetime`). La prueba E2 que estaba marcada como defecto conocido ya pasa, y el sabotaje que devuelve el código viejo la hace fallar con `reactions: 0`, el mismo síntoma que se vio en producción.
- **Recontacto apagado a propósito:** el catálogo de banderas lo declara (desde el 2026-10-25, decisión de producto, se reactiva solo si la dueña decide volver a usarlo), así que el aviso de arranque deja de nombrarlo.
- **Vigilante V4 (C-HIST-01):** mide solo turnos con VIP (`vip_id IS NOT NULL`). En 14 días los 27 huecos eran promociones a chats sin VIP, que no escriben historial por diseño, y ningún turno VIP quedó sin historial. Devuelve una fila por caso; antes forzaba la alerta en cero, así que no habría avisado nunca. Sigue `no-activado` hasta que la dueña decida encenderlo.
- Sin migración (commit directo `863b157`).

---


El aviso de V3 dice qué chat revisar y a qué hora, y V7 deja de contar el sandbox — 2026-10-20

El aviso diario de los vigilantes no le decía a la dueña qué hacer. V3 («Hay intercambios sin tu decision registrada») no decía en qué chat ni a qué hora había pasado, y la hora salía en UTC. Además, V1, V2, V3 y V7 cerraban con «avísame», pero el bot no procesa respuestas: contestarle no llegaba a nadie. Y V7 seguía contando los turnos de sandbox, que V2, V3 y V4 ya descartaban desde la migración 037.

- **V3 ahora se puede accionar:** el título es «Mensajes que esperaban tu respuesta y nadie contestó» y cada caso dice el chat y la hora del mensaje en hora CDMX (por ejemplo, «chat 123456, mensaje del 19/10 20:00 (hora CDMX)»). La indicación es abrir ese chat: si ya se atendió por otro lado, se ignora el aviso; si no, se le contesta al cliente. La ventana no cambia: los últimos 2 días, sin contar las últimas 2 horas.
- **Ningún aviso pide contestarle al bot:** V1, V2 y V7 cambian «Avísame» por «Pásale este aviso al equipo».
- **V7 descarta el sandbox:** su consulta filtra `NOT t.is_sandbox`, igual que V2, V3 y V4.
- **La hora se convierte en Python:** V2, V3 y V7 devuelven en `audit/vigilantes.sql` la fecha cruda y `contract_watchdog_service` la pasa a hora CDMX. Si llega un texto ya formateado (SQL viejo o una consulta a mano), se deja tal cual.
- Sin migración y sin interruptor nuevo.
- **Límites:** no se probó el envío real del aviso por Telegram.

---


El sandbox deja de contar en las métricas: la marca pasa al turno — 2026-10-19

El sandbox solo existía en la memoria del proceso. No quedaba nada en la base que dijera "este turno fue una prueba", así que todo lo que lee `turns` y las trazas para medir —la coincidencia, la confianza, las señales, la síntesis del perfil, la calibración— contaba las pruebas de la dueña como tráfico real. En 14 días hubo 5 turnos de sandbox del VIP …3bdc, que también tiene tráfico real, enviados sin aprobación y contados como aciertos o conservadoras; además 5 filas en `turn_category_log`, 2 en `emotional_signal_log` y una resíntesis del perfil.

- **La marca vive en el turno:** columna `turns.is_sandbox` (migración `037_turns_is_sandbox`), fijada al crear el turno. Se filtra por turno y no por VIP, porque el mismo VIP mezcla pruebas y tráfico real.
- **Lo que deja de contaminarse:** la reacción de confianza (`_run_outcome_reaction`), los dos logs de categoría y señal emocional, y los lectores de métricas y aprendizaje (helpers de `sandbox_filters.py`). Los vigilantes V2, V3 y V4 descartan el sandbox en su propia consulta y V2 ya no depende del journal.
- **Lo que no cambia:** los lectores operativos (lifecycle, recovery, `/trazas`, `latest_turn_id`) siguen viendo todo. Sin bandera: es una corrección.
- **Límites:** no hay backfill (los turnos de sandbox anteriores siguen contando como reales, y V2 puede dar falsas alarmas unas 48 h); tras un reinicio con el sandbox activo los turnos siguientes quedan como reales.
- Despliegue: `alembic upgrade head` antes de reiniciar `diana-bot`. Detalle en `.planning/quick/sandbox-metrics-isolation/SUMMARY.md` y AGENTS.md §4.20 (PR #26, `4bc5754`).

---


El historial del chat: verificado de punta a punta, y un contador que medía mal — 2026-10-12

Quedaba una promesa sin comprobar con hechos: que cada mensaje que Diana manda a un VIP quede guardado en el historial del chat, con su texto y con el número de mensaje que devuelve Telegram. Es lo que Diana usa después para acordarse de la conversación y para aprender la voz de la dueña. Estaba verificada leyendo el código, no corriéndolo. Esta ronda la probó de verdad, y de paso cubrió dos huecos que la ronda anterior había dejado anotados: los casos en que la dueña corrige o escala un borrador, y la reacción del VIP.

Se probaron los tres caminos por los que un mensaje sale —aprobar un borrador, corregirlo y el recontacto automático— entrando por el mismo arranque que usa el bot en producción y sobre una copia de la base real. Se comparó el texto guardado con el que de verdad salió por el canal, incluido el número de mensaje. Lo único simulado fue el modelo de lenguaje externo y la salida a Telegram.

- **Lo que quedó verificado:** aprobar, corregir y recontactar dejan su fila en el historial con el texto correcto y su número de mensaje. Corregir guarda lo corregido, no el borrador descartado. En una sesión de prueba no se guarda nada, y es a propósito.
- **Los avisos del vigilante V4 no eran fallas.** Ese chequeo cuenta "entregas sin rastro en el historial" y daba 18. Se revisaron uno por uno contra la base real: los 18 son mensajes de promoción a chats que no son VIP, que por diseño no van al historial del VIP. En la misma ventana, los 20 turnos de VIP dejaron los 20 su fila. Cero fallas reales. Se revisó también una ventana de 30 días: aparecieron 4 turnos de VIP sin historial y los 4 son de la sesión de prueba, identificados uno por uno en el registro del bot.
- **Una decisión pendiente:** el vigilante V4, tal como está escrito, avisaría todos los días por promociones en cuanto se encienda. Hay que decidir si las promociones deben quedar en el historial del chat o no, y ajustar el vigilante en consecuencia. Queda apagado hasta entonces.
- **Un defecto real, medido en producción:** el job de respaldo que clasifica la reacción del VIP cuando el bot no la vio en vivo **no puede clasificar nada**. Descarta todas las filas del historial por un detalle de formato (la fecha llega como texto y el código espera una fecha), así que cierra todos los casos como "no contestó". En los 316 ciclos registrados nunca clasificó una sola reacción, y de las 176 veces que anotó "silencio", **80 (el 45 %) tienen un mensaje real del VIP** dentro de la ventana. Esto importa porque esa señal alimenta la confianza con la que el sistema recomienda activar el envío automático: un VIP que contestó bien queda anotado como si no hubiera contestado, y el camino a la autonomía se mide con datos equivocados en casi la mitad de los casos en que el job participa.
- **Límites:** esta ronda demuestra que el efecto ocurre, pero todavía no se le hizo el sabotaje que prueba que las pruebas caen si la pieza se desconecta. Tampoco se probó la corrección desde Atención ni el Reprender en sesión de prueba.
- Nada de esto toca producción: se trabajó en una copia del código, sin desplegar y sin modificar una línea del bot. Lo único que se leyó de la base real fueron consultas de solo lectura.
- El detalle completo, con los comandos, la salida real y la clasificación de los 18 casos, está en `audit/FASE2-PRUEBAS-R2.md`.

---


Sabotaje a propósito: una técnica de precisión para saber si una prueba detecta lo que dice — 2026-10-08

Teníamos pruebas que entran por el arranque real del bot y revisan filas reales en la base para el modo sombra y para las huellas de memoria, ejemplos y reglas. Pasaban en verde, pero un verde solo dice que la prueba no encontró un problema, no que habría sido capaz de encontrarlo. En agosto, las huellas vacías dejaron cosas invisibles para la búsqueda sin que nadie se enterara. No quería volver a confiar en un verde que no se ha puesto a prueba.

Ahora cada prueba que dice verificar algo tiene que demostrar que puede fallar. Se le quita o se le rompe a propósito la pieza que cuida, se vuelve a correr y se exige que caiga. Si cae, la prueba es precisa. Si sigue en verde, es decorativa y se reescribe. Solo una prueba que pasa contra el sistema real y además cae con su sabotaje cuenta como verificada.

- Ronda del modo sombra y las huellas: 12 sabotajes sobre 8 pruebas. Entre ellos: cortar la conexión que escribe el registro del modo sombra, invertir la bandera (encendida donde debía estar apagada y al revés), hacer fallar la pieza que escribe el registro, deshacer el arreglo de septiembre que protege la decisión de la dueña y hacer que el motor de huellas devuelva una huella vacía, como en agosto. Los 12 tumbaron la prueba que debían; ninguna quedó decorativa.
- La misma técnica se aplicó después al vigilante diario de contratos (14 sabotajes, 14 detectados) y al aviso de banderas apagadas al arrancar (7 sabotajes, 12 de 12 pruebas cayeron). Antes de activar el vigilante también se le sabotearon 4 casos contra la base real, en solo lectura: la alarma suena y una consulta rota sale como «no pude revisar», nunca como «todo bien».
- Cómo se lee un resultado: si cae la prueba esperada, detecta lo que promete; si sigue en verde, es un falso verde; si caen otras además, se revisa por qué, porque a veces muestra que una prueba también vigila algo más; y las pruebas que no tienen relación deben seguir en verde, para confirmar que el sabotaje fue puntual.
- Lo que el sabotaje dejó a la vista: al quitar el motor de huellas, «Destacar» guardaba el ejemplo con la huella vacía sin dejar aviso (ahora deja rastro; el comportamiento no cambia); y una prueba del aviso de banderas que decía cubrir «un fallo no frena el arranque» no provocaba ningún fallo, así que se reemplazó por dos que sí lo provocan.
- Nada de esto toca producción: el sabotaje se hace en una copia descartable del código, se rompe una sola cosa a la vez y se deshace antes de la siguiente. En la ronda del modo sombra y las huellas, las pruebas corrieron con el mismo arranque del bot y una copia de la base real; lo único simulado fue el modelo de lenguaje externo.
- Límites: el sabotaje dice si una prueba es precisa, no si hay pruebas para todo. La reacción del VIP y los casos en que la dueña corrige o escala siguen sin prueba propia. Hoy se hace por rondas de auditoría, no de forma automática con cada cambio.
- Para el VIP y la operación no cambia nada. Para la dueña, un «funciona» en un informe ya trae la evidencia de que la prueba lo habría notado si se rompiera. Para el equipo, sin sabotaje documentado no hay verde.
- El detalle de cada sabotaje, con la salida real de cada fallo, está en `audit/FASE2-SABOTAJE.md`, `audit/FASE2-VIGILANTE.md` y `audit/FASE2-BANDERAS.md`.

---


Diana pega los datos de pago cuando el cliente pregunta cómo pagar — 2026-10-05

En atención, cuando un cliente preguntaba cómo pagar, Diana contestaba "te paso los datos" o preguntaba qué método prefería, pero no ponía la tarjeta. El número de tarjeta del negocio (en el dato `metodos_pago`) se oculta antes de enviarse al proveedor de IA y se repone solo si la respuesta lo menciona con su marcador (`[tarjeta]`); la IA lo tomaba como dato oculto y no lo copiaba.

- Diana ahora sabe que `[tarjeta]` es el dato real del negocio: cuando preguntan cómo, dónde o a qué cuenta pagar, lo copia junto con el banco y el nombre del titular en el mismo mensaje, y el número real se repone antes de mandarlo. No promete mandarlos "después" ni pregunta el método si solo hay uno. No inventa datos ni los menciona fuera de una pregunta de pago.
- El número de tarjeta sigue sin salir hacia el proveedor de IA: solo viaja el marcador.
- Catálogo base de atención (solo respaldo e instalaciones nuevas): la política `datos_pago` pide dar tarjeta, banco y nombre en el mismo mensaje, y el patrón `clarificacion_pago` ya no pregunta el método preferido. La personalidad activa en la base no cambia sola: esos dos textos se editan desde el panel de Personalidad (atención).
- Pendiente: una respuesta que trae la tarjeta del negocio sigue contando como "dato sensible" en la medición de calidad del texto (sale con calidad 0 en la medición de autonomía y se sugiere gravedad alta si se corrige ese borrador). No bloquea ni cambia el envío.
- Sin migración y sin interruptor nuevo.

---


El modelo de búsqueda se precarga al arrancar y las reglas aprendidas sin vector se reparan solas — 2026-10-02

El modelo que convierte texto en vectores (para buscar memorias, reglas aprendidas y ejemplos por significado) se cargaba solo con el primer mensaje VIP, y ese mensaje esperaba unos 12 s. Además, si el modelo fallaba al aprender una regla, la regla quedaba guardada con un vector vacío y la búsqueda por significado nunca la encontraba.

- Al arrancar, el modelo se carga en segundo plano: el bot empieza a atender de inmediato y el primer mensaje ya no paga la espera. Si la precarga falla, el bot sigue funcionando y el modelo se carga con el primer mensaje, como antes.
- Al aprender una regla, si el vector falla se reintenta una vez; si vuelve a fallar, la regla se guarda marcada como pendiente (log `policy_embedding_pending`).
- Al arrancar y luego cada 30 min, una reparación rellena el vector de las reglas activas que quedaron pendientes (log `policy_embedding_repair` con encontradas / reparadas / fallidas; nivel WARNING si alguna falló). Nunca escribe un vector vacío.
- Sin migración y sin interruptor nuevo. En el primer arranque solo se escribe la columna `embedding` de las reglas activas que tienen el marcador de vector vacío; nada más cambia.
- Qué vigilar en los logs: `embedding_warmup_done` / `embedding_warmup_failed`, `policy_embedding_repair` y `policy_embedding_pending`.

---


Medición en sombra de búsqueda semántica en Personalidad (apagada por defecto) — 2026-10-02

Hoy Diana encuentra los Datos personales, Políticas y datos de Operación por temas y alias exactos. Antes de decidir si conviene buscarlos también por significado, hace falta medir qué encontraría esa búsqueda sin arriesgar las respuestas.

- Con `FEATURE_PERSONA_SEMANTIC_SHADOW=true`, en segundo plano y después de cada turno, se compara el mensaje con el catálogo del canal (VIP / atención por separado) y se registra en el log `persona_semantic_shadow` solo qué elementos se parecen más (ids y puntaje) y si ya se habían recuperado.
- Solo mide: no cambia lo que Diana responde ni el prompt, y el turno nunca lo espera.
- No guarda texto: ni el mensaje del cliente ni las notas privadas aparecen en el log, y no se escribe nada en la base de datos.
- Si el modelo de embeddings aún no está cargado, la medición se salta.
- Apagado por defecto. Encenderlo requiere el arranque en segundo plano del modelo (incluido en este mismo cambio).

---


Personalidad y reglas: escribe con tus palabras y revisa antes de guardar — 2026-10-02

Agregar un dato, una política, un patrón de voz, un dato de Operación o un bloque de agenda exigía escribir el formato con `|` exacto, y lo que se escribía se guardaba al instante sin verlo antes.

- Ahora se puede escribir con tus palabras. El texto va al mismo proveedor de IA que usa Diana, con una espera máxima de 10 s; si no responde (o propone algo inválido), se arma una propuesta sin IA.
- Antes de guardar siempre aparece una vista previa con ✅ Guardar, ✏️ Corregir, ➕ Nota privada (solo Datos personales) y ✖️ Cancelar. Nada se guarda sin tocar Guardar.
- La nota privada nunca se envía a la IA, Diana no la usa para responder y la vista previa no muestra su texto. Editar un dato con tus palabras conserva su nota.
- Cómo se reconoce una nota privada en Datos personales, tanto en el texto libre como en el formato `|` (Políticas, Patrones de voz, Operación y Agenda usan las mismas grafías, pero una regla de rechazo más amplia, explicada más abajo):
  - «Nota privada» seguido de «:» cuenta como marcador en cualquier parte del texto, también entre paréntesis o comillas. Ejemplos: «Laura tiene gastritis, nota privada: no lo menciones», «(Nota privada: se llama Juan)».
  - «Nota privada» seguido de un guion («-», «–», «—») solo cuenta al inicio del texto o del campo, o justo después de un punto, un punto y coma o un salto de línea. Ejemplo: «Tengo un hermano. Nota privada - se llama Juan».
  - También cuenta «(nota privada)» entre paréntesis, con o sin «:» después. Ejemplo: «Laura tiene gastritis (nota privada) no lo menciones».
  - Se reconocen el plural, «privado», mayúsculas, «nota_privada», «nota-privada», letras de ancho completo, caracteres invisibles y cualquier tipo de salto de línea.
  - Una mención con guion en medio de una frase («Guardo mis notas privadas - las releo») no es marcador en Datos personales.
- Todo lo que escribes se guarda tal cual: «1º», «nº», «m²», «½», emojis y letras de ancho completo no se cambian. La regla anterior solo se usa para encontrar el marcador.
- En Datos personales, lo que sigue al marcador se guarda como nota privada y lo anterior como hecho, tanto en el texto libre como en el 3.er campo del formato `|`. La nota nunca se envía a la IA.
- En el texto libre de Datos personales, si se menciona una nota privada sin marcador, el panel pide aclararlo y no envía nada a la IA. En el formato `|`, esa mención es texto normal.
- Cómo habla Diana, Reglas de tono, Respuestas libres de Agenda y Zona horaria no revisan notas privadas: lo que escribas ahí se guarda directo. No escribas notas privadas en esas secciones.
- Al editar, el panel solo indica que el dato tiene nota (no muestra su texto). La nota agregada se conserva al Corregir.
- La vista previa muestra el canal. Cambiar de canal cierra cualquier alta, edición o vista previa abierta.
- Un dato cuyo tema apagaría un alias de Operación existente no se guarda (el panel explica por qué).
- El formato `|` funciona como antes y ahora también muestra una vista previa. En Datos personales, el 4.º campo (`id | temas | hecho | nota`) se guarda como nota privada tal cual.
- Políticas, Patrones de voz, Operación y Agenda no tienen nota privada. Se rechaza cualquier texto en que «nota privada» vaya seguida de «:» o de un guion en cualquier parte, o que traiga «(nota privada)», tanto en el texto libre como en el formato `|`, porque Diana podría decirlo. Mencionar «nota privada» sin «:», guion ni paréntesis sí se acepta.
- Quedan casos conocidos que no se reconocen como nota privada (por ejemplo sinónimos como «Privado:», letras parecidas de otros alfabetos o las secciones que se guardan directo). Se atenderán en un pool aparte; el detalle está en `docs/PRODUCT_OWNER_PERSONALIDAD.md`.
- No hay interruptor nuevo.

---


Los temas de Personalidad se guardan siempre en forma canónica — 2026-10-02

Los temas de Datos personales y Políticas, y los tags de Patrones de voz, podían quedar guardados como los escribía la dueña ("Cariño", "Cumpleaños Mamá", o un tema suelto en vez de lista), y la revisión de alias de Operación se hacía en dos sitios distintos (panel y servicio).

- El primer guardado de cada canal reescribe los temas y tags a la forma canónica (sin acentos, minúsculas y con `_`). Por ejemplo, los tags `cariño`/`cariñosa` de 4 patrones de VIP pasan a `carino`/`carinosa`. Diana ya los leía así, así que sus respuestas no cambian.
- Los alias de Operación no se reescriben.
- Los alias repetidos ("El Diván, diván") se guardan una sola vez, con la primera forma escrita.
- Toda la validación de un guardado pasa por un solo camino, el mismo para el panel y para el servicio.
- El aviso de vocabulario recortado del Analyst baja a INFO: con catálogos grandes es lo esperado, no un problema.

---


"⚙️ Operación" reconoce los alias sin artículo y avisa de los que no usa — 2026-10-02

Con Operación encendida había huecos: si el alias era "El Diván" o "el mayordomo", el cliente tenía que escribir el artículo ("tu diván" o "mayordomo" a secas no disparaban). Alias como "mi familia" se aceptaban aunque chocaban con un tema de Datos personales; los nombres propios cortos ("Ana", "Max") no se podían usar; con tres datos y tope 2, "Lucien" quedaba fuera frente a frases más largas; y los alias guardados que Diana ignoraba no se veían en ningún lado.

- Los artículos y palabras de relleno al inicio o al final del alias son opcionales: "El Diván" responde a "diván" y "tu diván", y "el mayordomo" a "mayordomo". Las del medio se conservan ("el canal de ventas"). "Luciena" sigue sin coincidir. Ojo: si el alias es "la casa", ahora dispara con cualquier "casa".
- La regla de alias se aplica a lo que realmente se busca: "mi familia" choca con el tema "familia" y "el bot" es muy corto.
- Se permiten alias de 3 letras si son un nombre propio escrito con mayúscula ("Ana", "Max"). Las palabras comunes de 3 letras se rechazan aunque lleven mayúscula ("Sol", "Mar", "Leo"), porque el cliente escribe "hace sol" o "leo un libro".
- Con el tope por turno, gana el dato cuyo alias es más específico (más letras, luego más palabras, luego el orden de la lista).
- Al guardar solo se revisan los alias nuevos o cambiados. Un alias viejo que ya no cumple la regla no impide guardar otras secciones: Diana lo ignora y el panel lo marca con ⚠️ y explica por qué en el detalle del dato. Cada canal (VIP / atención) se revisa con su propio catálogo.
- En saludos, check-ins y preguntas repetidas Diana no usa Operación, y la traza del turno ya no dice que inyectó algo. Esa traza sigue sin guardarse en la base de datos.
- Sin interruptor nuevo: todo sigue detrás de `FEATURE_PERSONA_OPERACION_ENABLED`. Los alias guardados no se reescriben.

---


Las "Políticas" y los "Patrones de voz" del panel ahora sí llegan a Diana — 2026-10-02

Lo que la dueña captura en Personalidad y reglas → Políticas y → Patrones de voz se guardaba bien, pero el Analyst solo podía elegir temas de una lista fija escrita en el código. En atención, una pregunta de precios, costos o citas no tenía un tema válido: la regla correcta no se recuperaba y el turno caía en zona gris ("no encontré doctrina") aunque la regla existía. Además, "Precios especiales" no era igual a `precios_especiales`, ni "cariño" a `carino`.

Ahora el Analyst recibe en cada turno, además de los temas de Datos personales, los temas de Políticas y los tags de Patrones de voz del catálogo activo de ese canal, que ya viene cacheado, sin consultas extra. Se normalizan igual que los Datos personales al guardar y al comparar (sin acentos, en minúsculas y con `_`). Los datos ya guardados siguen funcionando sin migración.

- VIP y atención siguen aisladas: cada canal ve solo su propio vocabulario. En atención, el Analyst sabe que la lista fija de temas de política del prompt es del canal VIP.
- Hasta 60 términos por turno en total, repartidos de forma justa entre Datos personales, Políticas y Patrones de voz: ningún tipo puede dejar fuera a otro aunque el catálogo crezca. Si hay que recortar, cada sección conserva sus primeros términos y se registra `analyst_catalog_vocab_truncated` con lo que se quedó fuera de cada una.
- Efecto esperado: menos consultas de zona gris "falsas" en atención, porque más turnos se evalúan con una regla real. Sin interruptor nuevo; el prompt base del Analyst no cambia, lo nuevo se agrega al final según el canal.
- La señal emocional "revelación de vida" reconoce el tema con o sin acento (`extrañar` / `extranar`).

---


Regenerar un borrador respeta el canal de donde vino — 2026-10-02

Cuando la dueña pulsaba 🔄 Regenerar (o 💡 Contexto para regen) sobre un borrador, Diana lo rehacía siempre como si la conversación fuera del canal VIP. Si el borrador venía de atención general, el nuevo salía con la persona, las reglas, los datos, la voz y el horario de VIP: a un prospecto se le contestaba como a un suscriptor VIP. Eso rompía la separación entre VIP y atención, justo en el momento en que la dueña estaba tratando de mejorar la respuesta.

Ahora la regeneración usa el canal del mensaje que originó el borrador. Ese dato ya se guardaba con cada turno, así que no hizo falta migración ni cambio en la base. Un borrador de atención se rehace con la persona y el catálogo de atención, y uno de VIP sigue exactamente igual que antes.

- Aplica a los dos botones: 🔄 Regenerar y 💡 Contexto para regen. En el segundo, el contexto temporal que escribe la dueña se sigue usando y se limpia después, como antes.
- Sin interruptor nuevo: es la corrección de un comportamiento que ya existía. Los botones, textos y avisos no cambian.
- Los turnos antiguos sin canal claro se tratan como VIP, igual que en la reanudación de un falso positivo.

---

Nueva sección "⚙️ Operación" en Personalidad y reglas — 2026-10-01

Diana no sabía cómo se llaman las piezas del propio negocio: si un cliente preguntaba "¿quién es Lucien?" o mencionaba el "canal VIP", el modelo improvisaba o el evaluador lo marcaba como inventado. Estos datos no son biografía, así que meterlos en Datos personales ensuciaba los temas del Analyst y la zona gris.

Ahora hay una lista aparte, `operacion` (`id | alias1, alias2 | hecho`, por canal). Cuando el mensaje del cliente menciona un alias como palabra o frase completa, el hecho se inyecta en `knowledge.operacion` de forma determinista, sin depender del Analyst. El bloque va cercado como dato (no instrucciones) e indica que es información del negocio que Diana puede compartir con el cliente. El Evaluator también lo recibe.

- Flag `FEATURE_PERSONA_OPERACION_ENABLED` (apagado por defecto: el prompt queda idéntico byte a byte). Tope `PERSONA_OPERACION_MAX_PER_TURN` (por defecto 2).
- El tokenizador quita puntuación (¿?¡!), acentos y mayúsculas: "¿Quién es Lucien?" coincide, pero "Luciena" no.
- Al guardar se rechazan los alias de menos de 4 letras, las palabras comunes (canal, bot, admin, hola…) y los que chocan con temas de Datos personales.
- VIP y atención están aisladas: atención nunca usa la operación de VIP. El Director anota `operacion_match` (alias que coincidió e ids inyectados) solo en la traza en memoria del turno: esa clave no llega a la base de datos (`pipeline_traces` no tiene columna para ella).
- La lista puede quedar vacía. Las versiones anteriores no tienen la clave, así que restaurarlas deja Operación vacía (el panel lo avisa).

---

Los "Datos personales" del panel ahora sí llegan a Diana — 2026-10-01

Los datos que la dueña captura en Personalidad y reglas → Datos personales se guardaban bien, pero casi nunca llegaban al modelo. El Analyst solo podía elegir temas de una lista fija escrita en el código, así que un tema nuevo (por ejemplo "mascota") nunca coincidía. Además, "Motivación personal" no era igual a `motivacion_personal`, el canal atención casi no usaba sus datos de negocio, y solo entraba un dato por mensaje.

Ahora el Analyst recibe en cada turno los temas reales del catálogo activo de ese canal, que ya viene cacheado, sin consultas extra. Los temas se normalizan de la misma forma al guardar y al comparar: sin acentos, en minúsculas y con `_`. Los datos ya guardados siguen funcionando sin migración.

- En atención, el Analyst pide datos personales cuando preguntan por el negocio (servicio, entrega, pagos), no solo por la biografía.
- Hasta `PERSONA_FACTS_MAX_PER_TURN` datos por turno (por defecto 3), ordenados por puntaje.
- El Evaluator también ve los datos recuperados, para no marcar como inventado algo que está en el catálogo.
- La propuesta de zona gris usa el catálogo vivo del canal de la conversación y nunca envía `nota_privada`.

---

Las notas permanentes del VIP ya no se quedan fuera del turno — 2026-09-29

Cuando la dueña escribe notas en el perfil de un VIP, espera que Diana las tenga en cuenta. En la práctica el Analyst casi nunca pedía el perfil (alrededor de 4 de cada 5 turnos de esos VIP), así que las notas se guardaban pero no llegaban al modelo.

Ahora, si el VIP tiene al menos una nota permanente, Diana fuerza la lectura del perfil antes de planear la respuesta. El interruptor se llama `FEATURE_FORCE_PROFILE_WHEN_NOTES` y viene encendido: apagarlo devuelve el comportamiento anterior. Los saludos y check-ins de plantilla siguen sin pedir perfil. En sandbox, el fixture de prueba sigue ganando sobre el perfil real.

- Solo disparan las `notes[]` del perfil (no bastan facts ni la síntesis sola).
- Si el Analyst ya pedía perfil, no se toca; si no, se marca `needs_profile_forced` para poder medir el miss natural.
- Sin VIP asociado al turno, no se fuerza nada (anti-contaminación).

---

La escalación ya muestra que quedó resuelta — 2026-09-24

Cuando la dueña tocaba Falso positivo o Responder al VIP en el mensaje de escalación, la acción sí ocurría, pero el mensaje se quedaba igual: mismos botones, sin señal de que algo pasó. Eso hacía dudar de si el toque había servido.

Ahora esos dos botones dejan el mensaje en el mismo estilo que un borrador ya enviado: arriba del título aparece ✅ Resuelto y los botones de acción desaparecen. Ver traza no cambia el mensaje — solo abre la traza y al volver todo sigue igual, porque mirar no es resolver.

- Falso positivo (si la marca se guardó) y Responder al VIP: banner Resuelto + sin botones.
- Ver traza: el mensaje de escalación no se edita.
- Si el falso positivo no se pudo marcar, los botones se quedan para poder reintentar.

---

Contexto adicional para rehacer un borrador sin penalizar la evaluación — 2026-09-22

A veces un borrador es incorrecto, pero no porque Diana haya interpretado mal la información que tenía, sino porque esa información estaba incompleta. En esos casos, utilizar los botones habituales de Corrección haría que la equivocación se contabilizara como un fallo del modelo, aunque el problema real estuviera en el contexto que recibió. No quería que una falta de información se convirtiera injustamente en una penalización de confianza.

Ahora la dueña puede identificar ese caso y proporcionar directamente el contexto que faltaba. Diana rehace el borrador desde cero utilizando esa información adicional, sin registrar el turno como una corrección ni modificar las métricas de calidad o confianza. El objetivo no es enseñar al modelo que su respuesta estaba mal, sino darle las condiciones que debería haber tenido para generar el borrador original.

Técnicamente, esto representa: separar un error de generación de un error de contexto de entrada. La regeneración ordinaria sigue sirviendo para mejorar un borrador que ya tenía el contexto necesario; este nuevo flujo sirve cuando la dueña determina que el borrador no debe evaluarse porque le faltaba información relevante.

- La dueña puede indicar el contexto que faltaba directamente desde el borrador.
- Ese contexto se utiliza únicamente para rehacer ese turno y no se convierte automáticamente en memoria permanente ni en una corrección del modelo.
- El borrador anterior no se marca como incorrecto y no modifica la confianza, las métricas de correcciones ni el historial de calidad.
- Diana vuelve a ejecutar la generación con el contexto completo, como si esa información hubiera estado disponible desde el principio.
- El nuevo borrador vuelve a la cola normal de aprobación para que la dueña decida qué hacer con él.
- Si el nuevo borrador sigue siendo incorrecto pese a haber recibido el contexto necesario, entonces sí puede utilizarse el flujo habitual de Corrección y la evaluación correspondiente.
- El contexto adicional es temporal y pertenece únicamente a esa regeneración; no altera por sí mismo las reglas, la personalidad ni la memoria del VIP.
---

Un falso positivo ya no deja el mensaje del VIP en el aire — 2026-09-22

Cuando una escalación resultaba ser un falso positivo, el caso se quedaba a medias: la dueña veía la traza, marcaba el falso positivo y ahí terminaba todo. El mensaje del suscriptor nunca había recibido respuesta —eso es a propósito cuando la escalación es real— pero como la escalación estaba mal, la única salida era que la dueña escribiera la respuesta a mano. Diana había escrito un borrador antes de escalar, y ese borrador se descartaba.

Ahora marcar el falso positivo continúa el flujo normal: llega el borrador a la cola de aprobación con sus botones de siempre (Aprobar, Corregir, Escalar, Regenerar) y desde ahí se responde al suscriptor como en cualquier otro turno supervisado.

- Si Diana ya había escrito un borrador antes de escalar, se reutiliza tal cual: no se gasta trabajo del modelo y la respuesta sale al instante.
- Si la escalación ocurrió antes de que hubiera borrador (pregunta repetida, o los temas que cortocircuitan sin pasar por el modelo), Diana lo escribe en ese momento.
- El caso de pregunta repetida se fuerza: la dueña ya dijo que la escalación fue un error, así que el filtro de repetición no vuelve a bloquear el borrador.
- Las escalaciones por seguridad se quedan como estaban: se marca el falso positivo y no se genera borrador, porque el sistema nunca propone un texto que no pasó su propio control de seguridad.
- Si el suscriptor ya escribió algo nuevo, el mensaje viejo no revive: el nuevo manda y el falso positivo solo queda registrado. Esto vale también cuando ese mensaje nuevo ya se respondió y entregó.
- La marca de falso positivo se guarda siempre, incluso cuando el borrador no se puede generar, para que la métrica de escalaciones siga siendo confiable. Cada caso sin borrador dice por qué (seguridad, mensaje nuevo, falta de conexión, etc.), nunca un "marcado" a secas.
- Un segundo toque del mismo botón mientras el primero todavía está preparando el borrador no dispara un segundo intento.
- Responder a mano con el botón del DM cierra el caso: no se genera ni se entrega después un borrador encima de esa respuesta.
- Se activa con `FEATURE_ESCALATION_FP_DRAFT_ENABLED=true` (encendida por defecto; apagarla devuelve el comportamiento anterior de esta acción, solo la marca).

Dos efectos residuales, aceptados a propósito: la métrica de escalaciones cuenta la decisión guardada del turno, así que un turno reabierto deja de contar como escalación esa semana mientras el falso positivo sí se cuenta; y el turno reabierto y entregado vuelve a pasar por el trabajo posterior al turno (extracción de memoria, registro de desenlace), sin doble conteo pero sin reabrir su ventana de reacción.

Verificación: 3481 tests pasando (3430 unitarios + 51 e2e sin base). La capa con base real (testcontainers) no corre en este entorno por falta de Docker; sus pruebas nuevas quedan escritas y se ejecutan en CI.

---

Re-importado del historial de los VIP existentes, sin riesgo para la cuenta — 2026-08-28

Cuando corregimos la importación de historial, quedó un pendiente: los VIP que ya estaban registrados nunca recibieron su historial previo, porque el bug de "ya había mensajes guardados" bloqueaba la importación el mismo día del alta. Reimportar ese historial requiere entrar al chat personal con la cuenta de Diana, y hacerlo de golpe sería un movimiento agresivo que Telegram podría sancionar. Por eso el re-importado se programa como el backfill original: un solo VIP por hora, sin excepción.

Técnicamente, esto representa: un nuevo job de aplicación que rota sobre los VIPs activos (uno por ciclo, con intervalo configurable por defecto 1 hora), reutilizando la importación ya corregida e idempotente, y re-encolando el backfill de memoria solo cuando la importación agregó mensajes nuevos.

- Se procesa un VIP por hora (configurable con `HISTORY_REIMPORT_INTERVAL_SEC`, por defecto 3600).
- El avance se guarda en la base de datos: si el bot se reinicia, continúa por donde iba, no vuelve a empezar.
- La importación no duplica nada: solo agrega los mensajes que faltan del chat personal.
- El perfil se reprocesa (backfill de memoria) únicamente cuando entraron mensajes nuevos; si no había nada que importar, no se gasta trabajo del modelo.
- La dueña recibe un aviso por cada VIP con historial importado (con el paso "X de N") o si algo falla; los ciclos sin novedades son silenciosos.
- Se activa con `FEATURE_HISTORY_REIMPORT_ENABLED=true` (apagado por defecto, para que el arranque sea siempre el mismo hasta que se decida).

Verificación: 3414 tests pasando (3225 unitarios + 43 e2e sin base + 146 e2e con base).

---

Un escalón más de pensamiento para los borradores — 2026-08-28

Diana pensaba los borradores de texto libre con el esfuerzo de razonamiento más bajo: suficiente para respuestas simples, pero corto cuando el mensaje pedía más cuidado. Subimos un escalón para que el modelo razone un poco más antes de escribir cada borrador, con mejor calidad en tono, contexto y detalle a cambio de un poco más de tiempo y consumo por borrador.

- El esfuerzo de razonamiento de los borradores pasa de "low" a "medium" (escalón intermedio de low/medium/high).
- Se puede ajustar sin tocar el código con la variable `LLM_THINKING_EFFORT` (low, medium o high).
- Los nodos de análisis en formato JSON (Analista, Evaluador) no cambian: siguen sin razonamiento extendido, igual que antes.
- El mecanismo de respaldo sigue intacto: si el razonamiento agota el presupuesto, Diana reintenta y, si hace falta, escribe el borrador sin pensar.

Verificación: 3256 tests pasando (3213 unitarios + 43 e2e sin base + 187 e2e con base).

---

Importación de historial que ya no se salta a los VIP nuevos — 2026-08-28

Cuando un VIP nuevo se registra, Diana intenta importar su historial previo del chat de la cuenta personal para arrancar con contexto y destilar la memoria desde el primer día. Pero el sistema tenía una trampa: si el chat ya tenía cualquier mensaje guardado —aunque fueran solo los del canal de Atención de ese mismo día, o una respuesta del bot— daba por hecho que el historial ya estaba importado y avisaba "ya había mensajes guardados; no se reimportó". Resultado: los VIP que se suscriben el mismo día en que empiezan a hablar con el negocio se quedaban sin su historial previo, justo lo que alimenta la memoria.

Técnicamente, esto representa: separar "el chat tiene filas" de "el historial previo ya fue importado", haciendo la importación idempotente en lugar de condicional.

- Al registrar un VIP, la importación se intenta siempre, sin el chequeo que la saltaba.
- Solo se guardan los mensajes que no estén ya en el historial (identificados por su id de Telegram), así no se duplican los mensajes del canal de Atención ni las respuestas ya guardadas.
- La importación se puede repetir sin riesgo de duplicar nada.
- El aviso a la dueña ahora dice cuántos mensajes se importaron de verdad, o que no había historial previo que importar.

Verificación: 3398 tests pasando (3211 unitarios + 187 e2e).

---

Penalización proporcional por gravedad de corrección — 2026-08-28

No me parecía justo que todas las correcciones de la dueña pesaran igual en la confianza de Diana. Un ajuste de tono para suavizar un borrador frío no es lo mismo que un incumplimiento doctrinal o un riesgo de seguridad, y quería que el sistema distinguiera esas situaciones sin volver a delegar el juicio en un LLM: la lección del incidente de calibración es que un número que gobierna la autonomía no debe moverse por un proceso automático sin supervisión.

Técnicamente, esto representa: generalizar el decremento fijo del presupuesto de confianza a una escala de tres niveles, donde la gravedad la decide la dueña con un toque y el sistema solo sugiere, nunca juzga.

- Al corregir, la dueña ahora indica la gravedad con un toque: 🎨 Tono, 📋 Contenido o ⚠️ Doctrina/Seguridad.
- El sistema preselecciona la gravedad de forma determinista (sin LLM): si el turno tuvo una consulta de zona gris, si la evaluación marcó doctrina o seguridad por debajo del umbral, o si el borrador activó un gate de seguridad, preselecciona Doctrina/Seguridad. La dueña siempre puede cambiarla.
- El botón de gravedad no bloquea la corrección: si la dueña no responde, se aplica la preselección y la corrección se entrega igual.
- Cada nivel tiene su propio castigo: Tono −0,08, Contenido −0,20 (idéntico a hoy) y Doctrina/Seguridad −0,35. El castigo mínimo sigue pesando más que el premio, así que la asimetría conservadora se mantiene.
- La severidad queda registrada en el historial de resultados del turno y la ficha del VIP muestra el desglose de correcciones por nivel.

Verificación: 3225 tests pasando (3209 unitarios + 16 e2e de base de datos).

---

Enmascarado local de datos sensibles en imágenes — 2026-08-27

Cuando añadimos la visión, resolvimos la privacidad bloqueando: si una foto contenía un dato sensible, no salía del servidor y la revisaba la dueña. Es seguro, pero desperdicia fotos útiles que solo tienen un dato puntual, como una tarjeta sobre un ticket. Quería aplicar a las imágenes el mismo criterio que ya usamos con el texto: enmascarar lo sensible antes de externalizar, en lugar de descartar todo.

Técnicamente, esto representa: llevar la frontera de privacidad que ya existe en las llamadas al LLM —donde enmascaramos emails, teléfonos y tarjetas en el texto— hasta los píxeles de la imagen, con la misma regla: los datos sensibles nunca salen del servidor en forma legible.

- El OCR local ahora extrae las cajas reales de cada línea de texto, no solo el texto.
- Si la imagen contiene un dato fuerte (tarjeta, cuenta bancaria o clave), se pintan de negro las líneas completas que lo contienen, con un margen de seguridad para que el antialiasing no deje píxeles legibles.
- La imagen tapada se vuelve a analizar antes de salir: si todavía se lee algún dato fuerte, no sale y pasa a revisión manual de la dueña. Solo viaja cuando la verificación confirma que está limpia.
- Los documentos de identidad nunca salen del servidor, ni siquiera tapados.
- Las facturas y los recibos viajan tal cual: el importe queda visible porque es el comprobante de pago, decisión de la dueña.
- El prompt de descripción indica ignorar por completo las zonas tapadas: no mencionarlas ni intentar adivinar qué hay debajo.
- La copia enmascarada es efímera: no se guarda en disco ni en la base de datos.
- El caption del VIP ya no participa en la decisión de la imagen: es texto y lo procesa el control de seguridad de texto del pipeline, igual que cualquier mensaje.
- Todo sigue protegido por el mismo interruptor "FEATURE_IMAGE_VISION_ENABLED": apagado = comportamiento anterior completo.

Verificación: 3349 tests unitarios pasando.

---

Visión de imágenes con privacidad local — 2026-08-26

Quería que Diana pudiera entender las fotos que recibe un VIP, pero no estaba dispuesto a resolverlo enviando imágenes directamente a un proveedor externo. La nueva capacidad tenía que respetar la misma filosofía de privacidad y supervisión que el resto del sistema.

Técnicamente, esto representa: llevar el principio de privacidad antes que comodidad a una nueva modalidad de entrada.

- Diana puede recibir fotos y obtener una descripción breve mediante Gemini.
- Antes de salir del servidor, un OCR local revisa la imagen en busca de información sensible.
- Tarjetas, facturas, documentos de identidad, credenciales y cuentas bancarias nunca se envían al proveedor externo.
- Si la imagen es ilegible o el OCR no está disponible, cerramos el flujo por seguridad.
- Las imágenes sensibles llegan a la revisión de la dueña junto con un borrador ciego.
- La imagen no se persiste ni alimenta memoria, perfiles o ejemplos.
- La descripción entra al pipeline como texto, por lo que el núcleo cognitivo no tuvo que modificarse.
- La funcionalidad está protegida por "FEATURE_IMAGE_VISION_ENABLED".

Verificación: 3130 tests unitarios pasando.

---

Propuestas de reglas para zonas grises — 2026-08-25

No quería que Diana tuviera que inventar una regla cuando se encontrara con un caso que nuestra doctrina todavía no cubría. Pero tampoco quería que la dueña tuviera que construir siempre esa regla desde cero.

Técnicamente, esto representa: convertir “cuando no sé, pregunto” en un flujo de resolución asistida, sin darle autonomía a la propuesta.

- El sistema puede proponer una regla, una respuesta y un alcance.
- La propuesta utiliza únicamente contexto general y de solo lectura.
- La dueña decide si adopta la regla, escribe otra o escala el caso.
- Aceptar una propuesta siempre pasa por el flujo normal de regla → regeneración → aprobación.
- Si la regla no resuelve correctamente el caso, volvemos a zona gris en lugar de enviar algo a ciegas.
- La propuesta queda asociada a la consulta abierta para poder recuperarla durante el flujo de resolución.

Verificación: 3079 tests unitarios pasando.

---

Contexto persistente y huellas de perfil reales — 2026-08-21

Desde el principio he querido que Diana trabaje con contexto acumulado, no solamente con el historial inmediato. Ya teníamos memoria y perfiles, pero todavía había piezas del contexto que no estaban realmente integradas en la arquitectura vectorial.

Técnicamente, esto representa: hacer que “contexto antes que respuesta” sea una propiedad real de la infraestructura.

- El contexto temporal ahora se persiste y se recupera mediante embeddings.
- Los perfiles utilizan embeddings reales en lugar de vectores vacíos.
- ~~Añadimos recuperación semántica de perfiles.~~ **Corregido el 2026-10-07:** los perfiles **no** tienen recuperación semántica. Se escribió la huella real y se dejó una función de búsqueda por parecido, pero **ningún camino de producción la llamaba**; la lectura del perfil siempre fue por VIP. La función se eliminó el 2026-10-07 (ver `audit/FASE2-PERFILES.md`).
- Alineamos los flags de memoria y contexto con el estado de Fase 2.
- Los datos expirados se limpian automáticamente.

Verificación: 2972 tests unitarios pasando.

---

Recontacto personalizado y promoción de doctrina — 2026-08-22

Quería que Diana pudiera volver a contactar a un VIP sin sonar como si estuviera ejecutando una plantilla ciega. Al mismo tiempo, las reglas descubiertas en zona gris necesitaban un camino claro para convertirse en conocimiento operativo.

Técnicamente, esto representa: utilizar el contexto acumulado para personalizar comportamiento sin introducir una segunda ruta cognitiva difícil de controlar.

- El recontacto ahora puede personalizarse con memoria visible, tendencia del perfil y políticas activas.
- Si algo falla, volvemos automáticamente a la plantilla base.
- Las reglas resueltas desde zona gris pueden entrar a la cola de revisión para convertirse en políticas reales.

Verificación: 2861 tests unitarios pasando.

---

Control de políticas, historial de perfiles y cambio de LLM — 2026-08-22

A medida que Diana crecía, necesitábamos más control sobre lo que una regla significa, cómo evoluciona un perfil y qué modelo está ejecutando el sistema.

Técnicamente, esto representa: hacer que la evolución del sistema sea reversible y observable desde la superficie administrativa.

- La dueña puede definir si una regla aplica a un VIP o a todos.
- Los perfiles conservan historial de versiones.
- El modelo de IA puede cambiarse sin reiniciar el proceso.
- La configuración activa se puede consultar y modificar desde Telegram.

Verificación: 2841 tests unitarios pasando.

---

Modo sombra desde el menú de la dueña — 2026-08-22

No quería activar autonomía para descubrir después si Diana estaba preparada. Primero necesitábamos poder observar qué haría.

Técnicamente, esto representa: convertir la autonomía en algo medible antes de convertirla en comportamiento.

El modo sombra permite consultar qué habría enviado Diana, dónde habría superado los umbrales, dónde habría sido conservadora y cómo evoluciona la confianza de cada VIP, utilizando las decisiones y evaluaciones reales almacenadas durante los turnos.

La medición sigue siendo completamente observacional: el modo sombra no decide ni envía mensajes.

Para recomendar la activación de un VIP, Diana exige tres condiciones medidas en una ventana de 14 días: confianza ≥ 0,90, coincidencia global ≥ 95 % (aciertos ÷ aciertos + desacuerdos; los casos conservadores no cuentan) y cero escalaciones por seguridad. Los umbrales de evaluación se recalibran cada semana contra los últimos 30 días de turnos corregidos (percentil 70 % en supervisado, 90 % en autónomo, con suavizado para evitar saltos), y Diana avisa a la dueña si su estilo de escritura se desvía más de 0,10 de su histórico.

Verificación: 2806 tests unitarios pasando.

---

PII en la frontera del LLM — 2026-08-22

A medida que aumentábamos el uso de modelos externos, necesitábamos que la privacidad no dependiera de recordar aplicar una regla en cada módulo.

Técnicamente, esto representa: convertir la privacidad en una frontera de infraestructura.

Antes de cada llamada al LLM, Diana enmascara emails, teléfonos, tarjetas, handles y URLs. Los placeholders pueden restaurarse después, por lo que el comportamiento visible y la trazabilidad permanecen intactos.

También documentamos qué debemos exigir a los proveedores de LLM respecto a almacenamiento, entrenamiento, ubicación de datos y seguridad.

Verificación: 2796 tests unitarios pasando.

---

Sandbox, doctrina y documentación — 2026-08-21

Necesitábamos poder probar la evolución de Diana sin convertir a los VIP reales en nuestro entorno de experimentación.

Técnicamente, esto representa: separar el desarrollo del comportamiento real.

El nuevo harness externo permite ejecutar conversaciones multi-turno con perfiles ficticios, manteniendo memoria y datos aislados. También corregimos la resolución de consultas de doctrina y reorganizamos la documentación alrededor de arquitectura, estado y guías de sistema.

---

Entrega y comportamiento conversacional — 2026-08-20

Una respuesta técnicamente correcta todavía puede sentirse artificial si llega como un bloque de texto o con un ritmo extraño.

Técnicamente, esto representa: tratar la entrega como parte del comportamiento conversacional, no como una operación secundaria.

- Las respuestas se dividen naturalmente por párrafos.
- Las entregas largas muestran progreso.
- Los errores tipográficos y autocorrecciones dependen del contexto.
- Corregimos además un bloqueo de arranque relacionado con el backfill de memoria.

---

Saludo cognitivo — 2026-08-16

No tenía sentido ejecutar todo el pipeline para un simple saludo.

Técnicamente, esto representa: permitir rutas cognitivas especializadas cuando el problema es suficientemente simple, sin perder trazabilidad ni las garantías de entrega.

Los saludos claros pueden utilizar una plantilla preparada y, cuando el nivel de confianza lo permite, enviarse automáticamente manteniendo las reglas de seguridad.

---

Control de calidad, Lucien y control administrativo — 2026-08-16

Quería que el criterio de la dueña no desapareciera después de corregir una respuesta y que Diana pudiera aprender de esas correcciones.

Técnicamente, esto representa: convertir el feedback humano y los eventos externos en partes formales del sistema.

Incorporamos destacar/reprender, banco de ejemplos prioritario, eventos de Lucien, contexto temporal, feedback de entrega, manejo de mensajes editados y recuperación tras reinicios. El menú administrativo pasó a ser la superficie principal de control.

---

Panel de personalidad y reglas — 2026-08-04

Antes, la voz de Diana vivía en un archivo de configuración. Cualquier ajuste de tono o de estilo —hablar más corto, cambiar una muletilla, corregir un dato personal— requería editar ese archivo y reiniciar el bot. Quería que la dueña pudiera decidir cómo habla Diana directamente desde el panel, sin depender de un desarrollador y sin perder la posibilidad de volver atrás.

Técnicamente, esto representa: convertir la personalidad de Diana en un catálogo versionado que la dueña edita desde Telegram, con aplicación en caliente y restauración de versiones.

- Nueva sección del menú "🎭 Personalidad y reglas", protegida por el flag `FEATURE_PERSONA_ADMIN_ENABLED`.
- La dueña puede ver y editar cómo habla Diana: la descripción base, las reglas de tono y estilo, los datos personales, los patrones de voz, las políticas de conducta y la agenda (bloques, respuestas libres y zona horaria).
- Cada cambio se guarda como versión nueva en la base de datos y aplica al instante: el siguiente mensaje que procesa el bot ya usa la personalidad editada, sin reiniciar nada.
- El historial muestra las versiones guardadas y permite restaurar cualquiera en un toque; el catálogo de fábrica queda intacto como versión cero.
- La personalidad se administra por canal: VIP y Atención tienen versiones activas independientes.
- Solo la dueña puede editar; una edición mal formada no se guarda y muestra el motivo para corregirla.
- Con la sección apagada, el bot se comporta exactamente como antes: catálogo estático, sin consultas extra a la base.

---

Evolución del agente: modo sombra — 2026-08-07

Antes de hablar de autonomía necesitábamos observar a Diana como agente: cómo interpreta emociones, cómo clasifica turnos, cómo cambia la confianza por VIP y cómo habría decidido frente a una conversación real.

Técnicamente, esto representa: construir una capa de medición antes de construir una capa de acción.

El modo sombra registra señales emocionales, clasificación de turnos, evolución de perfiles, estado de ánimo, confianza y correcciones sin interferir en las conversaciones reales.

La confianza se mide con números fijos, el presupuesto de confianza: cada VIP y categoría de conversación arranca en 0,20, cada acierto suma +0,05 y cada corrección o señal negativa resta −0,20; los casos conservadores y las señales neutrales no cambian el valor. La asimetría es intencional: un solo error de Diana cuesta lo que ganan cuatro aciertos. Además, si las siete puntuaciones de un borrador están muy dispersas (desviación mayor a 0,25), Diana no lo considera confiable para enviar sola.

---

Base conversacional, memoria y supervisión

Las primeras capas de Diana establecieron la arquitectura sobre la que hemos ido construyendo todo lo demás:

- memoria automática;
- perfiles VIP;
- canal de atención;
- congelación y pausa de VIPs;
- sandbox;
- cola de revisión;
- métricas y trazabilidad;
- recontacto;
- recuperación ante reinicios;
- entrega humanizada;
- aislamiento de datos;
- controles de seguridad y acceso.

Técnicamente, esto representa: construir primero una infraestructura conversacional supervisable y después añadir capacidades de aprendizaje y autonomía sobre ella.

La decisión fundamental fue mantener separadas memoria, generación, evaluación, decisión y supervisión humana. Esa separación es la que nos ha permitido seguir incorporando capacidades sin convertir cada cambio en una modificación del sistema completo.

---

La dirección del proyecto

Viendo la evolución completa, las funcionalidades no son piezas independientes.

La memoria existe para que Diana tenga contexto.

Los perfiles existen para que ese contexto pueda evolucionar.

El feedback existe para que las correcciones humanas no se pierdan.

El modo sombra existe para medir si Diana está preparada para actuar sola.

La zona gris existe para que la falta de conocimiento no se convierta en una respuesta inventada.

El sandbox existe para que podamos experimentar sin utilizar clientes reales.

El filtrado de PII y la visión local existen para que añadir capacidades no implique abandonar nuestras garantías de privacidad.

Y la supervisión existe porque, por ahora, la autonomía tiene que ganarse.

Ese es el hilo que conecta todo el desarrollo de Diana.
