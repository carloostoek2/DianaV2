DianaV2
Carlos Ortega
Lead Developer

Construí Diana alrededor de una idea bastante sencilla:

«Una conversación no debería sentirse como una sucesión de mensajes aislados.»

Desde el principio, mi objetivo no fue hacer otro bot de Telegram que recibiera un mensaje y devolviera una respuesta. Quería construir una infraestructura conversacional capaz de mantener contexto, recordar lo importante, adaptarse a cada VIP y, sobre todo, saber cuándo debía intervenir una persona antes de tomar una decisión.

Por eso Diana combina memoria, contexto, comportamiento, aprendizaje y supervisión humana. Cada una de esas piezas existe por una razón: conseguir que la conversación sea más consistente y personal sin convertir la autonomía en una caja negra.

La regla que he intentado mantener durante todo el desarrollo es sencilla: cada nueva capacidad tiene que poder incorporarse sin romper las garantías que ya tenemos.

---

¿Qué hace Diana?

Diana gestiona conversaciones privadas de clientes VIP y acompaña prácticamente todo el ciclo de una conversación.

Cuando llega un mensaje, no quiero que el sistema se limite a contestar. Quiero que primero entienda qué está pasando, determine qué información necesita, construya el contexto adecuado, genere un borrador, lo evalúe y finalmente decida qué acción corresponde.

Por eso hoy Diana cuenta con:

- Conversaciones contextualizadas — utilizamos historial, memoria, perfil y contexto temporal para construir cada respuesta.
- Memoria por VIP — conservamos información relevante sobre preferencias, intereses, límites, contexto personal y otros datos útiles para futuras conversaciones.
- Perfiles evolutivos — sintetizamos tendencias, rasgos estables y sensibilidades a medida que evoluciona una conversación.
- Comportamiento humanizado — la entrega incorpora lectura, escritura, pausas, ritmo y división natural de mensajes.
- Decisiones antes de responder — no quiero que el sistema genere primero y se pregunte después si debía enviar. Primero analizamos el turno y determinamos la acción.
- Supervisión humana — una conversación puede pasar por aprobación, corrección o escalación antes de llegar al VIP.
- Personalidad y reglas editables — la dueña define cómo habla Diana (tono, estilo, patrones de voz y agenda) desde el panel, con historial de versiones y restauración en un toque.
- Zona gris y reglas propuestas — si Diana no tiene una regla de negocio suficiente para decidir, no quiero que improvise. Congela la conversación y pide criterio a la dueña, pudiendo además proponer una regla como ayuda.
- Sandbox — podemos probar comportamiento con perfiles ficticios sin contaminar los datos reales.
- Métricas y trazabilidad — la dueña puede revisar qué ocurrió durante un turno y cómo está evolucionando el sistema.
- Aprendizaje mediante feedback — una respuesta correcta puede convertirse en ejemplo y una respuesta incorrecta puede transformarse en una lección reutilizable.
- Contexto temporal — podemos introducir acontecimientos que solo deben influir durante una ventana de tiempo determinada.
- Contexto de una sola regeneración — si el borrador falló por falta de información, la dueña puede aportar ese contexto (💡 Contexto para regen), regenerar sin calificar al modelo y no ensuciar la confianza.
- Integración con otros bots — Diana puede recibir eventos de otros componentes del ecosistema, como Lucien, y pedir a la dueña que decida qué hacer.
- Visión de imágenes — desde el 26 de agosto de 2026, Diana también puede interpretar determinadas fotos entrantes, siempre pasando primero por nuestro filtro local de privacidad.

---

No quería que Diana tratara a todos los VIPs igual

Uno de los primeros problemas que quise resolver fue el de una conversación basada únicamente en el historial.

El historial dice qué se dijo. No necesariamente dice qué significa ese historial para la conversación actual.

Por eso construí Diana alrededor de varias capas de información. Para cada VIP trabajamos con el historial de conversación, la memoria procesada y un perfil evolutivo. A eso añadimos el contexto temporal y las reglas de negocio que correspondan.

El turno sigue una secuencia deliberadamente separada:

analizar → planificar → recuperar conocimiento → construir contexto → generar → evaluar → decidir.

La separación no es accidental. Para mí es importante que el componente que escribe una respuesta no sea el mismo componente que decide si esa respuesta debería enviarse.

Eso nos permite corregir, medir y supervisar cada parte del proceso de forma independiente.

---

¿Cuánto tarda Diana en pensar?

Quise que la trazabilidad no fuera simplemente un registro de errores. También quería poder ver dónde se está gastando realmente el tiempo.

Cada turno mide sus propias etapas y conserva esos tiempos en la trazabilidad.

Esta es una muestra real de un turno completo del sistema:

Etapa| Qué hace| Tiempo
Analista| Entiende intención, emoción, urgencia y riesgo| ~1,27 s
Planificador| Decide qué conocimiento se necesita| ~0,02 ms
Recuperación de memoria| Busca lo que Diana recuerda de ese VIP| ~73 ms
Recuperación de políticas| Busca reglas aplicables| 0 ms
Recuperación de ejemplos| Busca respuestas de referencia| ~607 ms
Hechos de persona| Busca rasgos de personalidad activa| 0 ms
Patrones de voz| Busca patrones de estilo del canal| ~0,05 ms
Construcción de contexto| Arma el contexto final| ~0,16 ms
Generador| Escribe el borrador| ~2,05 s
Evaluador| Evalúa naturalidad, seguridad, cobertura y empatía| ~0,97 s
Decisor| Determina la acción final| ~0,03 ms
Total| | ~4,97 s

Además del pensamiento, en esta muestra la escritura simulada duró 15 s.

Este tipo de medición nos dejó una conclusión bastante clara: el cuello de botella está en el modelo de lenguaje, principalmente en analizar, generar y evaluar. La recuperación de conocimiento explica prácticamente todo el resto del tiempo.

Las etapas deterministas —planificación, construcción del contexto y decisión— son prácticamente instantáneas.

Y eso es importante porque me permite optimizar donde realmente importa, en lugar de intentar acelerar componentes que ya están tardando menos de un milisegundo.

Los tiempos cambian según el modelo, la conversación y la información recuperada, pero la distribución general se mantiene bastante estable.

---

Supervisión antes que autonomía

Desde el principio tuve claro que Diana debía poder evolucionar hacia una mayor autonomía.

Lo que no quería era un botón de:

"activar autonomía y esperar que todo salga bien".

La autonomía tiene que ganarse.

Por eso construimos una capa de observación en sombra que mide cómo habría actuado Diana mientras la dueña continúa atendiendo las conversaciones reales. El sistema puede comparar la decisión potencial de Diana con la decisión que realmente tomó la dueña, registrar correcciones y construir un historial de confianza.

También medimos señales emocionales, calidad de las respuestas, categorías de conversación, confianza por VIP y por categoría, comportamiento histórico y las distintas dimensiones de evaluación.

Mi principio aquí es conservador y se traduce en números fijos, el presupuesto de confianza:

| Qué ocurre | Efecto en la confianza del VIP |
|---|---|
| Acierto: Diana habría enviado y la dueña aprobó sin cambios | +0,05 |
| Señal positiva del VIP (reacción favorable) | +0,05 |
| Corrección leve: ajuste de tono (🎨 Tono) | −0,08 |
| Corrección habitual: contenido (📋 Contenido) | −0,20 |
| Corrección grave: doctrina o seguridad (⚠️ Doctrina/Seguridad) | −0,35 |
| Señal negativa del VIP (reacción desfavorable) | −0,20 |
| Caso conservador (Diana no habría enviado) o señal neutral | 0 (no cambia) |

Cada VIP y categoría de conversación arranca con 0,20 de confianza, y el umbral para que Diana pueda actuar sola es 0,90. La asimetría es deliberada: en el nivel habitual (Contenido), un error resta cuatro veces más de lo que suma un acierto, es decir, un solo desacuerdo borra el equivalente a cuatro aciertos; un incumplimiento grave cuesta siete aciertos y un ajuste de tono, menos de dos.

Desde el 28 de agosto de 2026, además, la corrección puede distinguir su gravedad. No quería que un ajuste de tono pesara igual que un incumplimiento doctrinal. Al corregir, la dueña indica con un toque si fue 🎨 Tono, 📋 Contenido o ⚠️ Doctrina/Seguridad; el sistema preselecciona una opción según la evidencia del turno —zona gris, doctrina o seguridad por debajo del umbral, o un gate de seguridad—, pero la dueña siempre tiene la última palabra y el botón nunca bloquea la entrega de la corrección. Cada nivel tiene su propio castigo: Tono resta −0,08, Contenido −0,20 y Doctrina/Seguridad −0,35. El mínimo castigo sigue pesando más que el premio, y la gravedad queda registrada en el historial del turno y en la ficha del VIP para entender por qué cambia la confianza.

«Las conversaciones sensibles nunca entran en autonomía.»

No quiero que la autonomía sea simplemente una característica técnica. Quiero que sea el resultado de suficiente evidencia.

Por eso cada VIP tiene que demostrar consistencia y seguridad antes de que Diana pueda actuar sola.

Además, cada borrador se evalúa en siete dimensiones: naturalidad, precisión, doctrina, consistencia, seguridad, cobertura y empatía. Los umbrales son más exigentes cuando Diana podría enviar sola: en modo autónomo exige seguridad ≥ 0,9, doctrina ≥ 0,8 y naturalidad ≥ 0,7, mientras que en modo supervisado basta con 0,5, 0,4 y 0,5. Si la seguridad baja de 0,3, Diana nunca envía: siempre escala.

---

La dueña sigue teniendo el control

Una de las decisiones de arquitectura más importantes fue no intentar sustituir el criterio de la persona que administra el sistema.

La dueña sigue teniendo la última palabra en las partes importantes.

Desde el panel administrativo de Telegram puede administrar VIPs, consultar y editar perfiles, revisar memoria, aprobar información sensible, aprobar o corregir respuestas, escalar conversaciones, congelar o pausar VIPs, utilizar el sandbox, consultar métricas, inspeccionar trazabilidad, administrar personalidad y reglas, gestionar eventos temporales, destacar o reprender respuestas y decidir cómo actuar ante eventos externos.

El menú administrativo se convirtió en la superficie principal del producto. Los comandos tradicionales siguen disponibles como atajos.

Esta estructura también nos permite evolucionar el sistema sin convertir cada nueva capacidad en una acción irreversible.

---

La dueña decide cómo habla Diana

Durante mucho tiempo, la personalidad de Diana vivió en un archivo de configuración. Cualquier ajuste de tono o de estilo —responde más corto, cambia una muletilla, corrige un dato personal— requería editar ese archivo y esperar un reinicio. Algo tan simple como "responde más corto" se convertía en una operación de desarrollo.

Eso era exactamente lo que no quería.

Por eso construí el panel de "🎭 Personalidad y reglas".

Desde el menú, la dueña puede revisar y editar:

- Cómo habla Diana — la descripción base que define quién es y cómo se expresa.
- Reglas de tono y estilo — reglas simples y concretas, como "máximo 2-3 líneas por mensaje".
- Datos personales — hechos de la vida de Diana que pueden aparecer en la conversación.
- Patrones de voz — muletillas y formas características de hablar.
- Políticas de conducta — los límites de lo que Diana puede decir o hacer.
- Agenda — bloques de actividad, respuestas libres y zona horaria.
- Historial — todas las versiones guardadas, con restauración en un toque.

El criterio es el mismo que uso en el resto del sistema: control sin riesgo.

Cada cambio se guarda como una versión nueva. Si algo no queda como se esperaba, se puede volver a cualquier versión anterior en un toque, y el catálogo de fábrica queda intacto como punto de partida. El cambio aplica al instante: el siguiente mensaje que procesa el bot ya usa la nueva personalidad, sin reiniciar nada.

Diana también distingue cómo habla en cada canal: la personalidad del canal VIP y la del canal de Atención son independientes y se editan por separado.

Y con la sección apagada, Diana se comporta exactamente como antes: la personalidad estática de siempre, sin consultas extra.

---

Quise poder probar inteligencia artificial sin experimentar con clientes reales

Una de las piezas que considero fundamentales es el Sandbox.

No quería que la única manera de descubrir cómo se comporta una modificación fuera ponerla delante de un VIP real.

El sandbox permite ejecutar conversaciones contra perfiles ficticios y comprobar el comportamiento del pipeline antes de modificar el comportamiento real.

Los perfiles de prueba contemplan escenarios como:

- usuario nuevo;
- VIP cercano;
- VIP reservado;
- VIP emocional;
- VIP con historial extenso;
- contexto adversarial.

Todo permanece aislado de la memoria, el aprendizaje y los datos reales.

«Probar una inteligencia artificial directamente sobre clientes reales es una estrategia de desarrollo que merece, como mínimo, una ceja levantada.»

Para mí, el sandbox no es solamente una herramienta de testing. Es una condición para poder desarrollar Diana con cierta tranquilidad.

---

Feedback de calidad

También necesitaba que el criterio humano no desapareciera después de resolver un turno.

Por eso incorporamos un mecanismo explícito de feedback.

En los borradores VIP, la dueña puede:

- Destacar una respuesta que considera un buen ejemplo y decidir si debe aplicarse a ese VIP o convertirse en conocimiento global.
- Reprender una respuesta, corregirla y enviar inmediatamente la versión corregida. Después puede decidir si esa corrección debe convertirse en una regla o lección para ese VIP o para todo el sistema.

Los ejemplos destacados tienen prioridad durante la recuperación.

Así vamos construyendo un banco de referencias basado en lo que realmente funciona, en lugar de depender únicamente de instrucciones estáticas.

---

Cuando el fallo es del contexto, no del modelo

Había un caso que me parecía injusto en la supervisión.

A veces el borrador sale mal no porque Diana haya razonado mal, sino porque al modelo le faltaba información que la dueña sí tenía: un horario, un cierre, un detalle concreto del negocio. Si en ese momento usabas los botones de corrección (🎨 Tono, 📋 Contenido, ⚠️ Doctrina/Seguridad), el sistema restaba confianza al modelo por un error que no era suyo —era del contexto que se le había dado.

No quería ensuciar la calificación por eso.

Por eso el teclado del borrador tiene **💡 Contexto para regen**, aparte de **📝 Agregar nota**.

Si la dueña identifica que faltó información, escribe lo que el modelo necesitaba saber. Diana lo guarda solo en ese turno, regenera sola —sin pedir que pulses 🔄— y el contexto entra al prompt como bloque efímero de un solo uso. No hay calificación ni castigo de confianza: se rehace el turno con la información que el borrador debería haber tenido. Cuando la regeneración termina bien —o si apruebas, anulas o cancelas— el hint desaparece.

- El límite es de unos 800 caracteres; si se pasa, se trunca y se avisa.
- Ese texto no sale en el mensaje al VIP: solo alimenta la regeneración.
- La nota permanente del VIP no cambia; tampoco los eventos temporales del panel.

Así se separa «el modelo se equivocó» de «al modelo le faltó contexto» —y solo el primero afecta la confianza.

Ahora Diana también puede ver imágenes

Otra capacidad que incorporamos, a partir del 26 de agosto de 2026, Diana puede recibir una foto enviada por un VIP y entender, cuando la imagen es segura para analizar, qué aparece en ella para poder responder en función de ese contenido.

Pero aquí decidí que la visión no podía implementarse simplemente conectando la foto directamente a un modelo externo.

Primero necesitábamos resolver el problema de privacidad.

Por eso construimos un filtro local que funciona antes de que la imagen abandone nuestro servidor.

El flujo es el siguiente.

1. Primero analizamos localmente

Un lector OCR corre en nuestro propio servidor y extrae el texto y los números visibles en la imagen.

En esta etapa la imagen no se envía a ningún proveedor externo.

2. Después decidimos si la imagen puede salir

El filtro busca señales de información sensible, incluyendo:

- tarjetas de crédito o débito;
- facturas y recibos;
- documentos de identidad;
- credenciales y claves de acceso;
- cuentas bancarias.

También contemplamos los casos en los que no podemos estar seguros.

Si la imagen es ilegible o el OCR no está disponible, la tratamos como sensible.

Preferimos bloquear una imagen segura antes que enviar accidentalmente una imagen sensible.

La privacidad gana cuando hay duda.

3. Tenemos tres caminos

Si la imagen es segura, la enviamos al modelo de visión y obtenemos una descripción breve en español.

Si contiene un dato fuerte —una tarjeta, una cuenta bancaria o una clave—, aplicamos el mismo criterio que ya usamos con el texto: enmascarar antes de externalizar. El OCR local ubica las líneas exactas que contienen el dato, las pinta de negro con un margen de seguridad y vuelve a analizar la imagen tapada. Solo viaja la imagen tapada cuando la verificación confirma que ya no se lee nada sensible; si todavía se lee algo, no sale y pasa a revisión de la dueña. Los documentos de identidad nunca salen, ni siquiera tapados. Las facturas y los recibos viajan tal cual: el importe queda visible porque es el comprobante de pago.

Esa descripción entra al turno como texto.

Esto fue una decisión deliberada: no quise modificar el núcleo cognitivo de Diana solamente porque ahora pueda recibir imágenes. El resto del pipeline continúa funcionando de la misma manera.

Imagen → descripción → turno de texto → comprensión → generación → evaluación → decisión.

Y si la imagen resulta sensible sin remedio, no la enviamos al proveedor externo.

La conversación pasa directamente a revisión de la dueña y Diana genera un borrador prudente a ciegas. La dueña recibe la foto junto con el borrador y decide qué hacer.

Así mantenemos el mismo modelo de supervisión que ya utilizábamos para los casos delicados.

4. La imagen tampoco se convierte en memoria

Otro límite que decidí mantener es que la imagen no se persiste.

No guardamos los bytes de la foto ni los incorporamos a la memoria, a los ejemplos o al perfil del VIP.

Lo que queda en el turno es texto: la descripción de una imagen segura o la marca de que una imagen no pudo analizarse por privacidad.

La funcionalidad está protegida además por "FEATURE_IMAGE_VISION_ENABLED". Si se desactiva, Diana vuelve al comportamiento anterior.

La implementación actual de visión pasó la suite completa con 3349 tests unitarios.

---

Memoria no significa historial

Otra separación que mantuve deliberadamente es la diferencia entre historial y memoria.

El historial contiene la conversación.

La memoria contiene información procesada que consideramos útil conservar.

Diana puede organizar esa información en categorías como identidad, preferencias, comercial, límites, sensible y perfil.

La memoria está asociada al VIP correspondiente y cuenta con deduplicación, control de sensibilidad y trazabilidad.

Sobre todo, la información sensible pendiente de aprobación no entra en el contexto que utilizamos para responder.

Para mí, recordar más no significa necesariamente recordar mejor. El objetivo es recordar con propósito y con límites.

---

Zona gris: cuando Diana no sabe qué regla aplicar

No quiero que Diana invente una política de negocio cuando ninguna de nuestras reglas cubre un caso.

Cuando detecta que falta una regla, el sistema convierte el caso en una zona gris.

La conversación se congela y la dueña debe decidir qué regla corresponde.

Para ayudar en ese proceso, añadimos la capacidad de generar una regla propuesta.

La propuesta puede incluir una regla de negocio sugerida, una respuesta sugerida y un alcance sugerido. Para construirla utilizamos un contexto general y de solo lectura, como políticas globales, ejemplos destacados y el catálogo de persona.

Ese contexto no se convierte automáticamente en memoria ni modifica el banco de ejemplos.

La dueña puede:

- Usar la regla propuesta.
- Escribir su propia regla.
- Escalar y cerrar el caso sin definir una regla.

Si se acepta una regla, Diana regenera el turno utilizándola y el resultado vuelve al flujo normal de aprobación.

La propuesta nunca se convierte directamente en un mensaje enviado al VIP.

Y si Diana sigue sin poder aplicar correctamente la regla, el caso vuelve a resolución de zona gris. No quiero que una regla fallida termine accidentalmente en un mensaje enviado.

---

Evolución del agente

Además de la memoria, construimos una capa específica de evolución del agente.

Esta capa funciona en modo sombra.

Diana observa cómo habría actuado, pero no interfiere en las conversaciones reales.

Mientras la dueña atiende una conversación, podemos medir en paralelo el análisis, la generación, la evaluación y la decisión potencial de Diana. Después comparamos ese comportamiento con lo que realmente ocurrió.

La capa registra, entre otras cosas:

- señales emocionales;
- categorías de turno;
- tendencias del VIP;
- evolución del perfil;
- estado de ánimo;
- presupuesto de confianza;
- correcciones;
- decisiones potencialmente autónomas.

La intención es acumular evidencia antes de permitir que una nueva capacidad se convierta en comportamiento real.

---

Cómo veo el modo sombra

La dueña puede consultar esta información directamente desde su menú.

Tenemos:

- Resumen — turnos medidos, tendencias y correcciones.
- Confianza por VIP — qué tan cerca está cada VIP del umbral (0,90) necesario para actuar de forma autónoma.
- Borradores y decisiones — para cada turno real, podemos volver a evaluarlo con el criterio de autonomía activado y comparar qué habría hecho Diana con lo que decidió realmente la dueña.

Esto nos permite observar el camino hacia la autonomía sin tener que activarla prematuramente.

---

El camino a la autonomía

La autonomía, tal como la estoy planteando en Diana, es un proceso continuo.

Después de cada turno real podemos comparar:

lo que Diana habría hecho
vs.
lo que realmente hizo la dueña.

A partir de ahí acumulamos evidencia.

Los aciertos y las señales positivas aumentan gradualmente la confianza. Las correcciones y las señales negativas la reducen.

El panel de Camino a la autonomía reúne esa información para mostrar preparación global, comparativas, aciertos, desacuerdos y decisiones conservadoras.

Los criterios para recomendar la activación son tres y se miden en una ventana de 14 días:

1. Confianza del VIP ≥ 0,90.
2. Coincidencia global ≥ 95 %, calculada como aciertos ÷ (aciertos + desacuerdos); los casos conservadores no cuentan.
3. Cero escalaciones por seguridad en la ventana.

Además, cada semana Diana recalibra sus propios umbrales de evaluación con los últimos 30 días de turnos: toma el percentil 70 % en modo supervisado y el 90 % en modo autónomo, y suaviza el cambio contra el umbral anterior para evitar saltos bruscos. También detecta deriva de estilo: si su forma de escribir se desvía más de 0,10 respecto a su histórico, se lo avisa a la dueña.

Cuando un VIP cumple los criterios establecidos, el sistema puede recomendar su activación.

Pero la activación sigue siendo una decisión humana.

Diana nunca se activa sola.

---

Sabotear a propósito para saber si una prueba sirve

Hay una trampa en la que es muy fácil caer: ver todas las pruebas en verde y dar por hecho que todo funciona.

Una prueba en verde solo dice que no encontró un problema. No dice si habría sido capaz de encontrarlo. Si una prueba sigue pasando después de quitarle la pieza que dice cuidar, no está protegiendo nada: es decorativa, y su verde da una sensación de seguridad que no es real.

Por eso, desde octubre de 2026, en Diana no basta con que una prueba pase. Tiene que demostrar que puede fallar. A eso le llamamos sabotaje, y lo uso como una técnica de precisión en pruebas: sirve para medir si una prueba detecta exactamente lo que dice detectar.

1. Qué se sabotea

La idea es sencilla. Tomamos la pieza que una prueba dice vigilar, la desconectamos o la rompemos a propósito y volvemos a correr la prueba. Si la prueba cae, sabemos que de verdad mira esa pieza. Si sigue en verde, encontramos una prueba que hay que reescribir.

Algunos ejemplos de lo que se saboteó:

- cortar la conexión que escribe el registro del modo sombra, o hacer que esa pieza falle por dentro;
- encender una bandera donde debía estar apagada, y al revés;
- deshacer el arreglo de septiembre que protege la decisión de la dueña cuando un turno se vuelve a guardar;
- hacer que el motor de huellas —lo que permite encontrar memorias, ejemplos y reglas por parecido— devuelva una huella vacía, que es exactamente lo que ocurrió en agosto sin que nadie se enterara;
- quitarle al vigilante diario su ventana de tiempo, su filtro de sesiones de prueba o su aviso cuando no puede revisar;
- quitar la llamada que dispara el aviso de banderas apagadas al arrancar.

2. Cómo se hace sin poner nada en riesgo

Romper cosas a propósito solo tiene sentido si nunca llega a producción. Por eso el sabotaje sigue reglas estrictas:

- Nunca se hace sobre el código que corre el bot. Se trabaja en una copia descartable que se borra al terminar.
- Se rompe una sola cosa a la vez, y se deshace antes de pasar a la siguiente.
- Si el cambio no cae exactamente en el punto buscado, el sabotaje se cancela. No quiero sabotear «algo parecido» y creer que probé la pieza correcta.
- En la ronda del modo sombra y las huellas, las pruebas usaron el mismo arranque del bot y una copia de la base real. Lo único simulado fue el modelo de lenguaje externo.

3. Cómo se lee el resultado

Cada sabotaje tiene una prueba que debería delatarlo. El resultado se lee así:

- Cae la prueba esperada: la prueba es precisa; detecta lo que promete.
- La prueba sigue en verde: es un falso verde. Se reescribe antes de volver a confiar en ella.
- Caen otras pruebas además de la esperada: no siempre es malo. En una ronda, una prueba que solo debía confirmar «aquí no se escribe nada, por diseño» también delató un fallo silencioso, y eso mostró que distingue un hueco intencional de uno por error.
- Las pruebas que no tienen que ver siguen en verde: también importa, porque confirma que el sabotaje fue puntual.

Con eso, cada promesa del sistema recibe un nivel de evidencia. Una prueba que pasa contra el sistema real es un buen comienzo, pero solo cuenta como verificada cuando además tiene un sabotaje que la tumba. Y si encima hay un vigilante diario que avisa si el efecto deja de ocurrir en producción, llega al nivel más alto.

4. Lo que encontramos

En la ronda dedicada al modo sombra y a las huellas hicimos 12 sabotajes sobre 8 pruebas. Los 12 tumbaron la prueba que debían. Ninguna quedó decorativa.

Después aplicamos lo mismo a lo que vino detrás: 14 sabotajes al vigilante diario de contratos y 7 al aviso de banderas apagadas. Todos hicieron caer su prueba.

Pero lo más útil fue lo que el sabotaje dejó a la vista:

- Al quitar el motor de huellas, «Destacar» guardaba el ejemplo con la huella vacía y sin dejar ningún aviso, mientras que memoria y reglas sí avisaban. Ahora ese camino también deja rastro.
- Una prueba que decía cubrir «un fallo no frena el arranque» era decorativa: no provocaba ningún fallo real. Se reemplazó por dos pruebas que sí lo provocan.
- Algunos sabotajes no funcionaron al primer intento porque la pieza tenía más de un candado: la bandera del modo sombra tiene tres. Eso no era un defecto, sino protección real, y obligó a encontrar el punto correcto.

5. Qué cambia para la dueña y para el equipo

Para el VIP y para la operación no cambia nada: el sabotaje vive en una copia y nunca toca el bot que atiende.

Lo que cambia es cuánto vale un «funciona». Cuando un informe dice que algo está verificado, ya trae la evidencia de que la prueba lo habría notado si se rompiera.

Para el equipo, la regla es clara: sin sabotaje documentado, no hay verde. Una prueba nueva que pasa a la primera es sospechosa hasta que demuestre que puede fallar.

El sabotaje tampoco lo resuelve todo. Dice si una prueba detecta lo que promete, no si existen pruebas para todo: la reacción del VIP o los casos en que la dueña corrige o escala todavía no tienen la suya, y quedan anotados como pendientes, no como verificados. Además, hoy se hace por rondas, como parte de una auditoría; no corre solo con cada cambio.

---

Ecosistema Diana

Tampoco diseñé Diana como un componente completamente aislado.

Existe una integración con Lucien, otro componente del ecosistema de Telegram.

Cuando Lucien expulsa a un suscriptor del canal VIP, Diana puede recibir ese evento y comprobar si esa persona también pertenece a su propia base VIP.

Si existe una coincidencia, Diana no ejecuta una acción destructiva automáticamente.

La dueña recibe las opciones correspondientes:

Expulsar · Inhabilitar · Mantener

y decide cómo proceder.

La misma filosofía aparece aquí que en el resto del sistema: los eventos externos pueden desencadenar una decisión, pero no necesariamente una acción irreversible.

---

Cómo ha evolucionado el proyecto

Diana no apareció completa desde el primer día.

La hemos ido construyendo por capas.

Primero establecimos la base conversacional, la memoria, los perfiles, el control administrativo y la trazabilidad.

Después fuimos incorporando sandbox, feedback de calidad, integración con Lucien, eventos temporales, recontacto, zona gris, reglas de negocio, personalidad editable y evolución del agente.

Más adelante nos concentramos en medir la autonomía sin activarla, mejorar la privacidad y hacer que el sistema fuera operativamente más robusto.

En agosto de 2026 empezamos a cerrar piezas más profundas de infraestructura: embeddings reales para perfiles, contextos persistidos, personalización de recontacto, control de políticas, historial de versiones de personalidad y perfiles, cambio de modelo en caliente y medición de autonomía desde el propio panel.

También reforzamos la frontera de privacidad con el enmascaramiento de PII antes de las llamadas al LLM.

Y el último paso, por ahora, ha sido la visión de imágenes, junto con el refinamiento de la confianza: desde el 28 de agosto de 2026 las correcciones pueden distinguir su gravedad, para que el presupuesto de confianza castigue de forma proporcional y no trate igual un ajuste de tono que un incumplimiento de doctrina.

No la añadimos como una excepción al sistema. La incorporamos respetando la misma arquitectura que venimos siguiendo: aislar la nueva capacidad, poner límites antes de externalizar datos, mantener la supervisión y evitar contaminar la memoria con información que no necesitamos conservar.

En octubre de 2026 también cambiamos la forma de dar algo por verificado: una prueba en verde ya no basta si no se demuestra, saboteando a propósito la pieza que cuida, que esa prueba habría fallado.

---

Filosofía del proyecto

A medida que el sistema ha crecido, estos son los principios que he intentado mantener como guía de desarrollo:

- Contexto antes que respuesta — una respuesta útil depende de comprender la conversación, no solamente del último mensaje.
- Decisión separada de generación — generar texto y decidir si debe enviarse son problemas diferentes.
- Supervisión antes que autonomía — la autonomía debe ganarse mediante evidencia.
- Memoria con límites — recordar información no significa introducirla indiscriminadamente en cada conversación.
- Feedback como conocimiento — una corrección humana no debería desaparecer después de resolver un único turno.
- Aislamiento — los datos de un VIP no deben contaminar los de otro, y la memoria real nunca debe mezclarse con los escenarios de prueba.
- Privacidad antes que comodidad — cuando no podemos determinar si una información es segura para externalizar, no la externalizamos.
- Evolución observable — una nueva capacidad debe poder medirse antes de convertirse en comportamiento real.
- Fail-closed cuando está en juego la seguridad — ante una duda relevante, prefiero detener el flujo antes que asumir un riesgo.
- Un verde tiene que poder ponerse en rojo — una prueba solo cuenta cuando se ha demostrado, con un sabotaje, que detecta lo que dice detectar.

---

Estado actual: contenedores

Desde el 2026-12-17 Diana corre en producción en contenedores Docker dentro del stack `dianav2` (`/home/ubuntu/stacks/dianav2/`). El bot, la base PostgreSQL con pgvector, las migraciones de Alembic y el cierre periódico de ventanas VIP operan como servicios del stack; el bot y el cron del host quedaron deshabilitados/retirados para evitar doble polling y doble escritura.

- El bot corre como un solo proceso activo (`dianav2-bot`); no se escala a varias réplicas.
- La base local tiene los datos restaurados desde Supabase (38 tablas, migraciones al head `039_vip_links`) y respaldos automáticos diarios.
- Los despliegues se versionan con `deploy.sh` y pueden dispararse automáticamente al mergear el PR de release a `main`; las migraciones son one-way.
- La operación diaria, las reglas de seguridad, los respaldos y las validaciones están en [docs/CONTENEDORES.md](docs/CONTENEDORES.md).

---

Documentación

Este README explica cómo entiendo el producto y qué hemos construido hasta ahora.

La documentación técnica contiene el detalle de implementación:

Producto y estado

- "docs/ESTADO-PROYECTO.md" — estado actual del sistema y pendientes reales.
- "docs/PRODUCT_OWNER_ADMIN_SANDBOX.md" — reglas del producto y superficie administrativa.
- "docs/PRODUCT_OWNER_PERSONALIDAD.md" — panel de personalidad y reglas (cómo habla Diana).
- "CHANGELOG.md" — historial de cambios.
- "audit/FASE2-SABOTAJE.md" — informe del sabotaje del modo sombra y las huellas, con la salida real de cada fallo.

Técnica

- "docs/ARCHITECTURE.md" — arquitectura consolidada: capas, módulos y flujos del sistema.
- "docs/CONTENEDORES.md" — operación en contenedores: servicios, datos, despliegue, respaldos y reglas de seguridad.
- "docs/REQUERIMIENTOS.md" — requisitos de producto.
- "docs/SPEC-FASE3.md" — diseño de la Fase 3 (producto completo).
- "AGENTS.md" — límites de módulo y reglas operativas para el desarrollo.
- "wiki/index.md" — conocimiento detallado del sistema: conceptos, contratos, decisiones y operación.
