"""Texto del turno para la media ya analizada (foto o video).

Vive en la capa de aplicación porque lo usan dos caminos que no se conocen
entre sí: el handler de negocio (media que llega en vivo) y el importador de
historial (media que el VIP mandó antes de estar en la lista).

El caption nunca participa en la decisión de privacidad: viaja como texto
normal y lo procesa el control de seguridad del pipeline, igual que cualquier
mensaje del VIP.
"""

from __future__ import annotations

from diana.application.audio_transcription_service import AudioTranscriptionResult
from diana.application.image_vision_service import ImageVisionResult
from diana.application.video_vision_service import VideoVisionResult

# Se agrega a la etiqueta cuando el filtro local marcó la media como sensible:
# no fue al proveedor y la dueña la revisa a mano.
SENSITIVE_MARK = "⚠️ contiene información sensible (no analizada)"


def media_without_description(
    result: ImageVisionResult | VideoVisionResult,
) -> bool:
    """True cuando la media llegó sin descripción (nada que leer ni contar).

    Cubre los tres caminos en que el modelo no puede saber qué mostraba la
    media: la visión estaba apagada, el filtro local la marcó sensible (nunca
    salió del servidor) o el proveedor no respondió (fail-open). Es la señal
    que impide que un turno con media no verificada se envíe solo.
    """
    return not (
        result.enabled and not result.sensitive and bool(result.description)
    )


def compose_media_text(
    result: ImageVisionResult | VideoVisionResult,
    *,
    tag: str,
    caption: str = "",
) -> str:
    """Arma el texto del turno a partir del resultado de visión."""
    if not result.enabled:
        text = f"[{tag}]"
    elif result.sensitive:
        text = f"[{tag}] {SENSITIVE_MARK}"
    elif result.description:
        text = f"[{tag}: {result.description}]"
    else:
        text = f"[{tag}]"
    if caption:
        text = f"{text} {caption}"
    return text


def audio_without_transcript(result: AudioTranscriptionResult) -> bool:
    """True cuando el audio no tiene transcripción utilizable.

    Un video circular sin pista de audio (``no_audio=True``) no cuenta como
    pendiente de transcripción.
    """
    if result.no_audio:
        return False
    return not (result.enabled and bool((result.transcript or "").strip()))


def compose_audio_text(
    result: AudioTranscriptionResult,
    *,
    tag: str,
    caption: str = "",
) -> str:
    """Arma el texto del turno para una nota de voz o archivo de audio."""
    clean = (result.transcript or "").strip() if result.enabled else ""
    if clean:
        text = f'[{tag}: "{clean}"]'
    else:
        text = f"[{tag}]"
    if caption:
        text = f"{text} {caption}"
    return text


def compose_video_note_text(
    *,
    vision_result: VideoVisionResult | None,
    audio_result: AudioTranscriptionResult | None,
    tag: str,
    caption: str = "",
) -> str:
    """Combina visión y transcripción de audio para un video circular."""
    is_sensitive = bool(
        vision_result and vision_result.enabled and vision_result.sensitive
    )
    visual_desc = (
        (vision_result.description or "").strip()
        if (vision_result and vision_result.enabled and not is_sensitive)
        else ""
    )
    transcript = (
        (audio_result.transcript or "").strip()
        if (audio_result and audio_result.enabled and not audio_result.no_audio)
        else ""
    )
    audio_part = f'audio: "{transcript}"' if transcript else ""

    if is_sensitive and audio_part:
        text = f"[{tag}] {SENSITIVE_MARK} | {audio_part}"
    elif is_sensitive:
        text = f"[{tag}] {SENSITIVE_MARK}"
    elif visual_desc and audio_part:
        text = f"[{tag}: {visual_desc} | {audio_part}]"
    elif visual_desc:
        text = f"[{tag}: {visual_desc}]"
    elif audio_part:
        text = f"[{tag}: {audio_part}]"
    else:
        text = f"[{tag}]"

    if caption:
        text = f"{text} {caption}"
    return text


def is_audio_transcribed_text(text: str, audio_kind: str | None) -> bool:
    """True when saved inbound text carries a real transcript for ``audio_kind``."""
    if not text or not audio_kind:
        return False
    if audio_kind == "voice":
        return '[voz: "' in text
    if audio_kind == "audio":
        return '[audio: "' in text
    if audio_kind == "video_note":
        return 'audio: "' in text
    return False


__all__ = [
    "SENSITIVE_MARK",
    "audio_without_transcript",
    "compose_audio_text",
    "compose_media_text",
    "compose_video_note_text",
    "is_audio_transcribed_text",
    "media_without_description",
]
