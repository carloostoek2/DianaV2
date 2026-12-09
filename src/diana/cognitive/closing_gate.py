"""ClosingGate — pure, deterministic "does this turn need an answer?" filter (H8).

Answers a single question: **is this turn a closing or a bare acknowledgement
that needs no written reply?**

No I/O, no LLM, no persistence. Cognitive Core only — it must not import
``diana.application``, ``diana.telegram`` or ``diana.behavior`` (AGENTS §2.2).
The Decider owns the *action*; this module owns the *fact*.

Two paths, one set of doors
---------------------------
1. **Closed list** — every message of the burst, after stripping its vocatives
   ("hermosa", "mi amor", "Dianita") and an opening greeting ("hola"), must be
   EXACTLY one of the listed phrases. Nothing is ever invented from content:
   ``"gracias, y otra cosa…"`` keeps the normal flow because what remains after
   the strip is not a list phrase.
2. **``model_says_no_reply``** — the Analyst already read the turn and said it
   expects no written reply. It buys the cases no list reaches ("no te
   preocupes", "si ya mucho mejor gracias") and never skips a door below.

Doors (any rejection wins; order matters only for the reported reason):

1. ``media_unverified`` — a photo/video nobody looked at never closes. This
   door exists to stop a BLIND WRITTEN reply; a reaction-only burst (see door
   4) writes nothing, so it is exempt.
2. emotion molesta / triste / ansiosa / urgente, or ``risk != "bajo"``.
3. ``?`` / ``¿`` (or a question emoji) anywhere in the inbound text — a
   question is never a closing, not even an exact farewell (``"ok?"``,
   ``"¿bye?"``). It is checked on the RAW text because :func:`normalize`
   strips those marks from token edges.
4. a reaction-only burst → closing, whatever the conversation state. Two
   forms, each behind its own switch:
   - **emoji-only** (2026-12-05): the message carries emojis and nothing else
     — no words, no digits, only emoji characters, their modifiers and
     punctuation.
   - **sticker-only** (2026-12-09): the whole message is the ``[sticker]`` tag
     the inbound handler writes. A sticker never carries a caption and the
     model cannot see what it depicts, so there is nothing to answer. A burst
     mixing bare stickers with emojis also closes (kind ``sticker``).
   Both are explicit product rules: the VIP gets no written reply, only a read
   receipt (and, when wired, a reaction). This door deliberately skips the
   "conversation already closed" precondition: the message arrives at any
   point in the chat and answering it produces incoherent text. It also skips
   the greeting door — a wave emoji (👋) is acknowledged with the reaction,
   not with generated text. Exception (emoji only): if Diana's last line is a
   question, the emoji is treated as its answer (👍 to "¿te mando el video?")
   and the turn keeps the normal flow, exactly like a text acknowledgement.
   A sticker does not get that exception: nobody can read it, so answering
   would be blind.
5. more than ``max_words`` words — closed-list path only: the cap exists
   because the list cannot read, and the Analyst (path 2) did read.
6. exact farewell → closing. A farewell wins over an OUR open question ("bye"
   after "¿te mando el video?" still closes: the VIP is leaving); that
   outbound-question gate applies to acknowledgements only, never to a
   farewell (same rule as the Product contract in AGENTS §4.26).
7. exact acknowledgement → closing **unless** the last outbound message asked
   a question (an "ok" that answers a question is not a closing).
8. path 2 adds two doors of its own: a greeting (``intent == "saludar"``)
   always deserves its answer, and a turn that mentions money always does.
9. near-miss explanations (money / request / promise tokens) only feed the
   rejection reason when the text did not match exactly.

Nothing here is persisted. The reason explains a rejection in memory/logs; what
survives the turn is the boolean ``comprehension.closing_without_reply`` (plus
``closing_kind``) and the ``silent_close`` decision — production traces do not
store the verdict.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

__all__ = [
    "ACK_PHRASES",
    "CLOSED_WINDOW_HOURS",
    "outbound_is_closing",
    "BLOCKING_EMOTIONS",
    "BLOCKING_INTENTS",
    "CLOSING_REASON",
    "DEFAULT_MAX_WORDS",
    "FAREWELL_PHRASES",
    "GREETING_PHRASES",
    "VOCATIVE_PHRASES",
    "ClosingVerdict",
    "closing_verdict",
    "is_emoji_only",
    "is_sticker_only",
    "normalize",
    "split_burst",
    "REACTION_ONLY_CLOSING_KINDS",
]

#: Techo de palabras (override por ``SILENT_CLOSE_MAX_WORDS``).
DEFAULT_MAX_WORDS = 8

#: Ventana en la que la despedida de Diana sigue "cerrando" la conversación.
#: Pasado este tiempo, lo que llegue (un "buenos días" a la mañana siguiente)
#: reabre la charla y se contesta siempre (2026-11-25).
CLOSED_WINDOW_HOURS = 6

#: ``Decision.reason`` del cierre silencioso (AGENTS §4.26).
#:
#: Single source of truth for the machine token: the Decider emits it and
#: ``application`` compares against it to light the owner's "🤐 Cerrar sin
#: responder" button. Cognitive Core owns it because the Decider is the one
#: that decides the action; a rename in one side alone would silently turn the
#: button off.
CLOSING_REASON = "cierre_sin_respuesta"

#: Closing kinds that are "reaction media" — an emoji-only or sticker-only
#: burst. They close in EVERY mode (AGENTS §4.26): there is no coherent text
#: to generate, so the double door of the autonomous mode does not apply.
#: Single source of truth: the Decider tags the decision with the kind and the
#: application layer compares against this set.
REACTION_ONLY_CLOSING_KINDS: frozenset[str] = frozenset({"emoji", "sticker"})


def _with_enclitic(stems: tuple[str, ...], suffixes: tuple[str, ...]) -> set[str]:
    """Formas del habla del cliente con pronombre pegado (p. ej. pasa+me).

    Se generan desde la raíz a propósito: son vocabulario de los mensajes que
    llegan, no prosa del repositorio.
    """
    return {f"{stem}{suffix}" for stem in stems for suffix in suffixes}


#: Despedidas reconocidas (texto completo, ya normalizado y sin vocativos).
FAREWELL_PHRASES: frozenset[str] = frozenset(
    {
        "adios",
        "bye",
        "byebye",
        "chao",
        "chau",
        "hasta luego",
        "hasta pronto",
        "hasta manana",
        "nos vemos",
        "nos hablamos",
        "un gusto",
        "saludos",
        "que descanses",
        "que descanses bien",
        "descansa",
        # Despedidas de noche al uso en México (2026-11-01): "Pasa buena noche"
        # y "buenas noches" son el cierre más común del chat nocturno y no
        # estaban en la lista, así que Diana contestaba cada despedida.
        "buenas noches",
        "pasa buena noche",
        "pasa linda noche",
        "dulces suenos",
        # Despedidas del DÍA (2026-11-10): la lista tenía solo las de la noche,
        # así que "Pasa buen día" —el cierre más común de la mañana— no
        # cerraba nunca. Solo las formas con verbo: un "Buen día" suelto es un
        # saludo y espera respuesta, y ese lo decide el camino del Analyst.
        "pasa buen dia",
        "pasa buena tarde",
        "pasa un buen dia",
        "pasa buena semana",
        "que tengas buen dia",
        "que tengas lindo dia",
        "que tengas bonita semana",
        "que tengas buena noche",
        "que tengas buen fin",
        "feliz noche",
        "feliz dia",
    }
    | _with_enclitic(("cuida",), ("te",))
)

#: Acuses reconocidos (texto completo, ya normalizado y sin vocativos).
ACK_PHRASES: frozenset[str] = frozenset(
    {
        "ok",
        "oki",
        "okey",
        "okay",
        "va",
        "vale",
        "dale",
        "de una",
        "listo",
        "perfecto",
        "genial",
        "excelente",
        "gracias",
        "mil gracias",
        "muchas gracias",
        "jaja",
        "jeje",
        "👍",
        "❤",
        "🙏",
        "😊",
        "😘",
        # Acuses de conversación (2026-11-10): faltaban los que el cliente usa
        # para asentir sin pedir nada. Se dejan fuera a propósito los ambiguos
        # ("si", "no", "claro", "igual"), que solo cierran por el camino del
        # Analyst porque también pueden ser la respuesta a una pregunta.
        "que bueno",
        "que bien",
        "muy bien",
        "que rico",
        "de nada",
        "con gusto",
        "me alegra",
        "que gusto",
        "ok gracias",
    }
)

#: Vocativos: apodos con los que el cliente acompaña casi todas sus frases.
#: Se quitan ANTES de comparar contra la lista. "Pasa buena noche hermosa" es
#: la misma despedida que "Pasa buena noche"; hasta 2026-11-10 el adjetivo
#: bastaba para que no cerrara, y con estos clientes SIEMPRE viene el adjetivo.
VOCATIVE_PHRASES: frozenset[str] = frozenset(
    {
        "mi vida",
        "mi amor",
        "mi reina",
        "mi corazon",
        "mi cielo",
        "mi bella",
        "mi nina",
        "mi bella dianita",
        "mi hermosa dianita",
        "mi querida dianita",
        "mi dianita",
        "dianita hermosa",
        "hermosa dianita",
        "bella diana",
        "hermosa diana",
        "bella dama",
        "amor",
        "hermosa",
        "bella",
        "preciosa",
        "linda",
        "guapa",
        "corazon",
        "reina",
        "princesa",
        "cielo",
        "dianita",
        "diana",
        "bebe",
        "muneca",
        "munequita",
        "nena",
        "senorita",
    }
)

#: Saludos que pueden abrir el mensaje ("Hola amor, buenas noches"). Se quitan
#: solo del INICIO: un saludo suelto es un saludo, no un cierre, y si al
#: quitarlo no queda nada el turno vuelve al flujo normal.
GREETING_PHRASES: frozenset[str] = frozenset(
    {"hola", "holaa", "holis", "hello", "hey", "buenos dias", "buen dia", "buenas"}
)

#: Encabezado de ráfaga que arma el pipeline antes de llegar aquí.
_BURST_HEADER_RE = re.compile(
    r"\(\s*el vip envi[oó] [^)]*mensajes seguidos\s*\)", re.IGNORECASE
)
#: Prefijo "[N/M] " de cada mensaje dentro de la ráfaga.
_BURST_PREFIX_RE = re.compile(r"^\[\s*\d+\s*/\s*\d+\s*\]")

#: Relleno admisible alrededor de una frase de la lista: un vocativo o un
#: saludo, de frase más larga a más corta ("mi vida" antes que "mi").
_FILLER_PHRASES_LONGEST_FIRST: tuple[tuple[str, ...], ...] = tuple(
    sorted(
        (tuple(p.split()) for p in VOCATIVE_PHRASES | GREETING_PHRASES),
        key=len,
        reverse=True,
    )
)
#: Frases de la lista, de la más larga a la más corta, para que la más
#: específica gane cuando dos podrían encajar.
_LIST_PHRASES_LONGEST_FIRST: tuple[tuple[str, str], ...] = tuple(
    sorted(
        [(p, "farewell") for p in FAREWELL_PHRASES]
        + [(p, "ack") for p in ACK_PHRASES],
        key=lambda item: len(item[0].split()),
        reverse=True,
    )
)

#: Emociones que nunca cierran (contrato del Analyst, A.3).
BLOCKING_EMOTIONS: frozenset[str] = frozenset(
    {"molesta", "triste", "ansiosa", "urgente"}
)

#: Intents que piden algo y por tanto nunca son un cierre, aunque el texto
#: coincida con un acuse (catálogo cerrado del Analyst, ``analyst.py``).
BLOCKING_INTENTS: frozenset[str] = frozenset(
    {
        "preguntar_actividad",
        "recordar_evento",
        "solicitar_contenido",
        "consultar_politica",
        "confirmar_entrega",
        "pedir_consejo",
        "queja",
    }
)

_INTERROGATIVE_TOKENS: frozenset[str] = frozenset(
    {"que", "como", "cuanto", "cuando", "donde", "quien", "cual", "porque"}
)
_REQUEST_TOKENS: frozenset[str] = frozenset(
    {
        "manda",
        "mandas",
        "envia",
        "envias",
        "pasa",
        "pasas",
        "avisa",
        "avisas",
        "dime",
        "cuentame",
        "puedes",
        "podrias",
        "ayudame",
        "necesito",
        "quiero",
        "pides",
    }
    | _with_enclitic(("manda", "envia", "pasa", "avisa", "pide"), ("me", "lo", "la"))
)
_PROMISE_TOKENS: frozenset[str] = frozenset(
    {
        "manana",
        "luego",
        "despues",
        "ahorita",
        "lunes",
        "martes",
        "miercoles",
        "jueves",
        "viernes",
        "sabado",
        "domingo",
        "semanas",
    }
)
_MONEY_TOKENS: frozenset[str] = frozenset(
    {
        "pago",
        "pagar",
        "pague",
        "transferencia",
        "transferir",
        "deposito",
        "tarjeta",
        "precio",
        "banco",
        "cuenta",
        "cuanto",
        "dinero",
    }
)

_STRIP_CHARS = ".,;:!¡?¿\"'«»“”‘’()[]{}—–-…~`´"
#: Invisibles que ensucian la comparación (variation selectors, ZWJ).
_INVISIBLE = "️︎‍⃣"
_SKIN_TONES = range(0x1F3FB, 0x1F400)


def _strip_invisible(text: str) -> str:
    """Drop skin-tone modifiers, variation selectors and joiners."""
    kept = "".join(ch for ch in text if ord(ch) not in _SKIN_TONES)
    return "".join(ch for ch in kept if ch not in _INVISIBLE)


#: Bloques Unicode que Telegram presenta como emoji. La lista es deliberadamente
#: conservadora: un carácter fuera de estos rangos (una letra, un dígito, ``$``)
#: mantiene el turno en el flujo normal. Las variantes de presentación, los
#: tonos de piel, los selectores de variación y los ZWJ se aceptan como parte
#: de una secuencia emoji.
_EMOJI_RANGES: tuple[tuple[int, int], ...] = (
    (0x1F000, 0x1FAFF),  # pictogramas, emoticonos, transporte, símbolos, banderas
    (0x2600, 0x27BF),  # símbolos misceláneos y dingbats (❤, ✅, ✨, ☺)
    (0x2B00, 0x2BFF),  # estrellas, flechas y formas con presentación emoji
    (0x2194, 0x2199),  # flechas ↔ ↕
    (0x21A9, 0x21AA),  # ↩ ↪
    (0x231A, 0x231B),  # ⌚ ⌛
    (0x2328, 0x2328),  # ⌨
    (0x23CF, 0x23CF),  # ⏏
    (0x23E9, 0x23F3),  # ⏩ … ⏳
    (0x23F8, 0x23FA),  # ⏸ ⏹ ⏺
    (0x24C2, 0x24C2),  # Ⓜ
    (0x25AA, 0x25AB),  # ▪ ▫
    (0x25B6, 0x25B6),  # ▶
    (0x25C0, 0x25C0),  # ◀
    (0x25FB, 0x25FE),  # ◻ … ◾
    (0x2934, 0x2935),  # ⤴ ⤵
    (0x3030, 0x3030),  # 〰
    (0x303D, 0x303D),  # 〽
    (0x3297, 0x3297),  # ㊗
    (0x3299, 0x3299),  # ㊙
    (0x203C, 0x203C),  # ‼
    (0x2049, 0x2049),  # ⁉
)
#: Componentes de una secuencia emoji: selectores de variación, ZWJ, keycap y
#: etiquetas de subdivisiones (banderas compuestas).
_EMOJI_COMPONENTS = frozenset(
    {0x200D, 0x20E3, 0xFE0E, 0xFE0F} | set(range(0xE0020, 0xE0080))
)
#: Emojis que preguntan: el turno no se cierra aunque no traiga ``?``.
_QUESTION_EMOJIS = frozenset({"❓", "❔", "⁉"})
#: Puntuación que puede acompañar a un emoji sin convertirlo en texto.
_EMOJI_ONLY_PUNCTUATION = frozenset(_STRIP_CHARS) - frozenset("?¿")
#: Keycaps (1️⃣, #️⃣): el dígito base solo cuenta como emoji cuando lo sigue
#: el selector de variación y el U+20E3. Un "1" suelto sigue siendo texto.
_KEYCAP_BASES = frozenset("0123456789#*")
_KEYCAP_SUFFIX = "⃣"
_KEYCAP_SUFFIX_VS16 = "️⃣"


def _is_emoji_codepoint(char: str) -> bool:
    code_point = ord(char)
    if code_point in _EMOJI_COMPONENTS:
        return True
    return any(start <= code_point <= end for start, end in _EMOJI_RANGES)


def is_emoji_only(text: str) -> bool:
    """True when the message is nothing but emojis (no words, no digits).

    Used by the closing gate as an explicit product rule (2026-12-05): a VIP
    who sends only emojis gets no written reply. Punctuation around the emojis
    is ignored (``"❤️!"`` is still emoji-only); anything alphanumeric keeps the
    turn in the normal pipeline. Keycap sequences (``"1️⃣"``) count as emojis;
    a bare digit never does.
    """
    if not text:
        return False
    chars = str(text)
    index = 0
    found = False
    while index < len(chars):
        char = chars[index]
        if char.isspace() or char in _EMOJI_ONLY_PUNCTUATION:
            index += 1
            continue
        if char in _KEYCAP_BASES:
            if chars[index + 1 : index + 3] == _KEYCAP_SUFFIX_VS16:
                found = True
                index += 3
                continue
            if chars[index + 1 : index + 2] == _KEYCAP_SUFFIX:
                found = True
                index += 2
                continue
            return False
        if _is_emoji_codepoint(char):
            found = True
            index += 1
            continue
        return False
    return found


#: Etiquetas que el pipeline escribe para un sticker (``telegram/media_tags``).
#: Un sticker nunca trae caption, así que el mensaje entero es la etiqueta; el
#: sufijo de álbum se acepta por defensa (los stickers no forman álbumes).
_STICKER_TAGS: frozenset[str] = frozenset(
    {"[sticker]", "[sticker parte de álbum]"}
)


def is_sticker_only(text: str) -> bool:
    """True when the message is nothing but the bare sticker tag.

    A sticker is reaction media, the twin of an emoji (2026-12-09): the
    inbound handler writes ``[sticker]`` and nothing else (a sticker carries
    no caption), and the model cannot see what it depicts. Assigning text to
    it is what produced forced, incoherent replies.
    """
    return str(text or "").strip().lower() in _STICKER_TAGS



def _normalize_token(token: str) -> str:
    """Lowercase token with laughs folded and 3+ char runs collapsed.

    ``jajaja`` → ``jaja`` · ``jejeje`` → ``jeje`` · ``okkk`` → ``ok`` ·
    ``graciasss`` → ``gracias``.
    """
    if re.fullmatch(r"(?:ja){2,}", token):
        return "jaja"
    if re.fullmatch(r"(?:je){2,}", token):
        return "jeje"
    return re.sub(r"(.)\1{2,}", r"\1", token)


def normalize(text: str) -> str:
    """Normalize text for exact comparison against the closed lists.

    Lowercase, accents stripped, invisible marks removed, punctuation removed
    from token edges, whitespace collapsed. Emojis survive so ``👍`` matches.
    """
    if not text:
        return ""
    stripped = _strip_invisible(str(text))
    decomposed = unicodedata.normalize("NFKD", stripped)
    without_marks = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    )
    tokens: list[str] = []
    for raw in without_marks.lower().split():
        token = raw.strip(_STRIP_CHARS)
        if token:
            tokens.append(_normalize_token(token))
    return " ".join(tokens)


@dataclass(frozen=True, slots=True)
class ClosingVerdict:
    """Result of the guard: would this turn close without a written reply?"""

    is_closing: bool
    reason: str
    kind: str | None = None  # farewell | ack | emoji | sticker | model


def _last_line_asks(text: str | None) -> bool:
    """True when the last non-empty outbound line contains a question mark."""
    if not text:
        return False
    for line in reversed(str(text).splitlines()):
        line = line.strip()
        if line:
            return "?" in line or "¿" in line
    return False


def split_burst(text: str) -> list[str]:
    """Split the coalesced turn text into the individual messages it carries.

    The orchestrator merges an open burst into ONE text with a header
    ("(el VIP envió N mensajes seguidos)") and a "[N/M] " prefix per message.
    Bubbles can nest (a stored row may already carry an older burst), so the
    header and the prefix are stripped repeatedly.

    Why per message: the closing decision belongs to each message — "Me quedé
    esperando el video / Descansa" is NOT a closing, because the first line
    asks for something. Comparing the merged block against the closed list, as
    the first version did, made every burst impossible to close (more than half
    of the turns).
    """
    messages: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        while line:
            without_prefix = _BURST_PREFIX_RE.sub("", line, count=1).strip()
            without_header = _BURST_HEADER_RE.sub("", without_prefix, count=1).strip()
            if without_header == line:
                break
            line = without_header
        if line:
            messages.append(line)
    return messages


def _is_filler(tokens: list[str]) -> bool:
    """True when ``tokens`` is nothing but vocatives and greetings."""
    index = 0
    while index < len(tokens):
        for phrase in _FILLER_PHRASES_LONGEST_FIRST:
            size = len(phrase)
            if tuple(tokens[index : index + size]) == phrase:
                index += size
                break
        else:
            return False
    return True


def _match_list(normalized: str) -> ClosingVerdict | None:
    """Match a listed phrase with only vocatives/greetings around it.

    The phrase itself must appear CONTIGUOUS and complete, and every token
    outside it must be filler. That is what lets "Pasa buena noche hermosa"
    close (the farewell is intact, "hermosa" is just a vocative) while
    "no te preocupes linda" does not (there is no farewell to recognise: the
    vocative is stripped, never the message).
    """
    tokens = normalized.split()
    for phrase, kind in _LIST_PHRASES_LONGEST_FIRST:
        words = phrase.split()
        size = len(words)
        for start in range(len(tokens) - size + 1):
            if tokens[start : start + size] != words:
                continue
            if _is_filler(tokens[:start] + tokens[start + size :]):
                return ClosingVerdict(True, kind, kind)
    return None


def _message_verdict(
    message: str, *, intent: str, last_outbound_text: str | None, max_words: int
) -> ClosingVerdict:
    """Classify ONE message of the burst against the closed list."""
    normalized = normalize(message)
    if not normalized:
        return ClosingVerdict(False, "empty")
    tokens = normalized.split()
    if len(tokens) > max(1, int(max_words)):
        return ClosingVerdict(False, "too_long")
    match = _match_list(normalized)
    if match is None:
        return ClosingVerdict(False, _near_miss_reason(tokens))
    if str(intent or "").strip().lower() in BLOCKING_INTENTS:
        return ClosingVerdict(False, "intent")
    # A farewell wins over an open question: the VIP is leaving.
    if match.kind == "farewell":
        return match
    if _last_line_asks(last_outbound_text):
        return ClosingVerdict(False, "open_question")
    return match


def closing_verdict(
    text: str,
    *,
    intent: str = "",
    emotion: str = "neutral",
    risk: str = "bajo",
    media_unverified: bool = False,
    last_outbound_text: str | None = None,
    max_words: int = DEFAULT_MAX_WORDS,
    model_says_no_reply: bool = False,
    outbound_closed: bool = False,
    emoji_only_enabled: bool = True,
    sticker_only_enabled: bool = True,
) -> ClosingVerdict:
    """Decide whether ``text`` closes the turn without a written reply.

    Pure and side-effect free. Any doubt returns ``is_closing=False`` with a
    reason the trace can show — the normal pipeline is always the safe path.

    Precondition (2026-11-25): ``outbound_closed`` — Diana's last message was
    itself a farewell, recent enough (see :func:`outbound_is_closing` and
    :data:`CLOSED_WINDOW_HOURS`). Without it nothing closes: the VIP's first
    farewell is answered with a short farewell.

    Exception (2026-12-05 / 2026-12-09): a reaction-only turn — emoji-only
    (``emoji_only_enabled``) or sticker-only (``sticker_only_enabled``) —
    closes regardless of ``outbound_closed`` and of ``media_unverified``. It
    is not a discretionary silence: there are no words to answer, the bot
    answers with a read receipt and a reaction instead of generated text that
    cannot be coherent, and a close sends nothing, so the blind-reply door
    does not apply.

    Two paths (AGENTS §4.26):

    * **closed list** — every message of the burst, with its vocatives and
      opening greeting stripped, is exactly a farewell or an acknowledgement;
    * **``model_says_no_reply``** — the Analyst judged that the turn expects no
      written reply. It never skips a door: questions, money, blocking intents,
      greetings, high risk, upset emotions and unseen media all still reject.
    """
    messages = split_burst(text)
    if not messages:
        return ClosingVerdict(False, "empty")

    # Reaction media (2026-12-05 / 2026-12-09): a burst made only of emojis
    # and/or bare stickers is never answered with text. Computed BEFORE the
    # media door because a sticker sets ``media_unverified`` upstream — that
    # door forbids a blind WRITTEN reply, and a silent close writes nothing.
    # Only stickers earn the exemption: an emoji burst flagged as unverified
    # media is contradictory input, and the safe reading is the written reply.
    has_sticker = any(is_sticker_only(message) for message in messages)
    reaction_only = all(
        (emoji_only_enabled and is_emoji_only(message))
        or (sticker_only_enabled and is_sticker_only(message))
        for message in messages
    )

    if media_unverified and not (reaction_only and has_sticker):
        return ClosingVerdict(False, "media_unverified")
    if str(emotion or "").strip().lower() in BLOCKING_EMOTIONS:
        return ClosingVerdict(False, "emotion")
    if str(risk or "").strip().lower() != "bajo":
        return ClosingVerdict(False, "risk")
    # A question is doubt, and silence is worse than answering: never close on
    # a message that asks something, not even an exact farewell ("¿bye?").
    # Raw text on purpose — ``normalize`` strips ``?``/``¿`` from token edges.
    raw = str(text or "")
    if "?" in raw or "¿" in raw or any(ch in raw for ch in _QUESTION_EMOJIS):
        return ClosingVerdict(False, "question")

    # This door runs BEFORE the "conversation already closed" precondition:
    # these messages can arrive at any point, and answering them is what
    # produced incoherent replies. Safety doors above still win.
    #
    # Exception (emojis only): when Diana's last message ASKED something, the
    # emoji is an answer (👍 to "¿te mando el video?"), not a bare reaction.
    # Losing a yes/no answer would be worse than writing a short reply. A
    # sticker gets no such exception: nobody can read its content, so the
    # answer would be blind.
    if reaction_only:
        pure_emoji = all(is_emoji_only(message) for message in messages)
        if pure_emoji and _last_line_asks(last_outbound_text):
            return ClosingVerdict(False, "open_question")
        kind = "emoji" if pure_emoji else "sticker"
        return ClosingVerdict(True, f"{kind}_only", kind)

    # 2026-11-25: silence only closes a conversation Diana ALREADY closed. The
    # first farewell of the VIP gets a short farewell back; only the VIP's
    # reply to that farewell ("bye", "gracias igual") is read in silence.
    if not outbound_closed:
        return ClosingVerdict(False, "conversation_open")
    # A greeting always deserves its answer, whatever the list says.
    if str(intent or "").strip().lower() == "saludar":
        return ClosingVerdict(False, "greeting")

    verdicts = [
        _message_verdict(
            message,
            intent=intent,
            last_outbound_text=last_outbound_text,
            max_words=max_words,
        )
        for message in messages
    ]
    # The burst closes only when EVERY message closes: one line that asks for
    # something keeps the whole turn in the normal flow.
    if all(verdict.is_closing for verdict in verdicts):
        kind = "farewell" if any(v.kind == "farewell" for v in verdicts) else "ack"
        return ClosingVerdict(True, kind, kind)

    first_open = next(v for v in verdicts if not v.is_closing)
    if model_says_no_reply:
        model_verdict = _model_verdict(
            raw, intent=intent, last_outbound_text=last_outbound_text
        )
        if model_verdict.is_closing:
            return model_verdict
        # The door that rejected the Analyst's suggestion is the one the trace
        # must show: "the list did not match" is true but useless when the real
        # reason was money, a greeting or an open question.
        return ClosingVerdict(False, model_verdict.reason)
    return ClosingVerdict(False, first_open.reason)


def _model_verdict(
    raw: str, *, intent: str, last_outbound_text: str | None
) -> ClosingVerdict:
    """Second path: the Analyst says the turn expects no written reply.

    Same safety doors as the list path, minus the word cap (the Analyst read
    the whole burst; the cap only exists because the list cannot read), plus
    two of its own: a greeting always deserves its answer, and a turn that
    mentions money always deserves one too.
    """
    normalized = normalize(raw)
    if not normalized:
        return ClosingVerdict(False, "empty")
    label = str(intent or "").strip().lower()
    if label == "saludar":
        return ClosingVerdict(False, "greeting")
    if label in BLOCKING_INTENTS:
        return ClosingVerdict(False, "intent")
    if set(normalized.split()) & _MONEY_TOKENS:
        return ClosingVerdict(False, "money")
    if _last_line_asks(last_outbound_text):
        return ClosingVerdict(False, "open_question")
    return ClosingVerdict(True, "model", "model")


#: Cierres propios de Diana además de las despedidas de la lista
#: ("Igualmente amor, descansa 😘", "Besitos").
_OUTBOUND_CLOSING_EXTRAS: frozenset[str] = frozenset(
    {"igualmente", "besos", "besitos", "un beso", "te mando un beso"}
)


def outbound_is_closing(text: str | None) -> bool:
    """True when Diana's last message already closed the conversation.

    Its last non-empty line asks nothing and contains a farewell (any listed
    farewell phrase or a closing extra like "igualmente" / "besitos").
    """
    if not text or _last_line_asks(text):
        return False
    tokens = normalize(text).split()
    for phrase in FAREWELL_PHRASES | _OUTBOUND_CLOSING_EXTRAS:
        words = phrase.split()
        size = len(words)
        for start in range(len(tokens) - size + 1):
            if tokens[start : start + size] == words:
                return True
    return False


def _near_miss_reason(tokens: list[str]) -> str:
    """Why a text that looked like a closing is not one (trace/explanation only).

    Ordered from the most actionable signal to the least: money and requests
    are what the owner most needs to see when a "gracias" did not close.
    """
    token_set = set(tokens)
    if token_set & _MONEY_TOKENS:
        return "money"
    if token_set & _REQUEST_TOKENS:
        return "request"
    if token_set & _PROMISE_TOKENS:
        return "promise"
    if token_set & _INTERROGATIVE_TOKENS:
        return "question"
    return "no_exact_match"
