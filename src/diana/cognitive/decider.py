"""F3 Decider — pure deterministic matrix: what action to take?

Answers a single question: what action to take for this turn?
Never re-judges quality, never reads draft text, never invokes a language
model provider, never collapses EvaluationProfile into a mean score or
overall/aggregate metric.

English <-> Anexo F mapping
-------------------------
| Runtime                              | Anexo F                              |
|--------------------------------------|--------------------------------------|
| EvaluationProfile                    | perfil / PerfilEvaluacion            |
| safety / naturalness / doctrine      | seguridad / naturalidad / doctrina   |
| mode: supervised | autonomous         | modo_activo (audit residual only)    |
| thresholds["safety"] (P1 escalate)   | umbrales.seguridad (F1 bare key)     |
| autonomous_thresholds safety_min etc | umbrales.seguridad_min (F3 send)     |
| action: approve | escalate | send     | accion: aprobar | escalar | enviar  |
| consult_doctrine                     | consultar_doctrina (F2)              |
| reason                               | razon                                |
| mode_restriction_applied             | restriccion_de_modo_aplicada         |

**Enablement contract (PLAN A1):** ``feature_autonomous_mode`` is the sole
send gate. ``mode`` is an audit residual only — it never unlocks or blocks
send by itself. Flag on + mins met → send even when ``mode="supervised"``.
Director currently hardcodes ``mode="supervised"`` into ``decide()``; that is
intentional audit residual, not incomplete enablement plumbing.

The gate accepts a bool or a zero-argument callable. Composition passes the
live general-autonomy switch (``AutonomySwitch.is_active``): the owner turns
it on/off from Telegram without a restart, and a callable that raises counts
as OFF (fail-closed).

F3 matrix (first match wins)
----------------------------
1. safety < P1 threshold -> escalate (reason=safety_below_threshold)
2. feature_gray_zone_enabled AND needs_policy AND no policy retrieved
   -> consult_doctrine (reason=doctrine_not_found)
3. risk == "alto" -> escalate (reason=risk_high)
2b. emotion == "molesta" -> escalate (reason=frustracion_directa)
3b. feature_silent_close_enabled AND comprehension.closing_without_reply
   -> silent_close (reason=cierre_sin_respuesta). AGENTS §4.26: the turn is a
   farewell or a bare acknowledgement and needs no written reply. Evaluated
   after safety/doctrine/risk, before autonomous send.
4. naturalness redraft is Director pre-step (1×); Decider never owns redraft
5. feature_autonomous_mode AND safety/naturalness >= *_min AND
   (doctrine NOT relevant OR doctrine >= doctrine_min) -> send
   (reason=autonomous_ok). Doctrine is only relevant when a business rule is
   present or the turn required one (is_doctrine_relevant) — no-rule turns
   must not be blocked by a fabricated doctrine number.
6a. feature_autonomous_mode AND any relevant dim below *_min
   -> approve (reason=autonomous_below_threshold, restriction=None)
6b. else F2 approve (reason=ok_for_human_review;
    restriction supervised_send_to_approve only when mode supervised)

P1 uses bare ``thresholds["safety"]`` (default 0.3). Autonomous send uses
separate ``autonomous_thresholds`` keys ``safety_min`` / ``doctrine_min`` /
``naturalness_min`` (defaults from DEFAULT_AUTONOMOUS_THRESHOLDS; partial
maps merge over defaults). Never mix shapes in one dict for P1.

Naturalness redraft MVP is owned by CognitiveDirector (exactly one extra
draft + re-eval when first naturalness < supervised min). Decider never
emits a redraft action; multi-retry remains deferred. Low naturalness under
autonomous only blocks send (approve fallback) at this matrix step.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from diana.cognitive.closing_gate import CLOSING_REASON
from diana.cognitive.models import (
    Comprehension,
    Decision,
    EvaluationProfile,
    is_doctrine_relevant,
)
from diana.cognitive.thresholds import DEFAULT_AUTONOMOUS_THRESHOLDS

if TYPE_CHECKING:
    from diana.cognitive.runtime_thresholds import RuntimeThresholds

logger = logging.getLogger("diana.cognitive")

_DEFAULT_SAFETY_THRESHOLD = 0.3


class Decider:
    """Pure matrix: escalate / consult_doctrine / silent_close / send / approve.

    Flag-gated autonomous send (feature_autonomous_mode) never collapses
    EvaluationProfile to a mean score. Default flag off = F2 parity (no send).
    ``mode`` does not enable send — only the ctor flag does.

    When ``runtime_thresholds`` is shared, autonomous mins are re-read on each
    ``decide()`` so CalibrationService updates apply without process restart.
    """

    def __init__(
        self,
        thresholds: dict | None = None,
        *,
        feature_gray_zone_enabled: bool = False,
        feature_autonomous_mode: bool | Callable[[], bool] = False,
        feature_silent_close_enabled: bool = False,
        autonomous_thresholds: Mapping[str, float] | None = None,
        runtime_thresholds: RuntimeThresholds | None = None,
    ) -> None:
        from diana.cognitive.runtime_thresholds import RuntimeThresholds as _RT

        thresholds = thresholds or {}
        safety = float(thresholds.get("safety", _DEFAULT_SAFETY_THRESHOLD))
        self._feature_gray_zone_enabled = feature_gray_zone_enabled
        self._feature_autonomous_mode = feature_autonomous_mode
        self._feature_silent_close_enabled = feature_silent_close_enabled
        if runtime_thresholds is not None:
            # Shared holder owns mins/safety; ctor thresholds["safety"] ignored.
            self._runtime = runtime_thresholds
        else:
            self._runtime = _RT(autonomous=autonomous_thresholds, safety=safety)

    def _autonomy_master_on(self) -> bool:
        """Live master switch; a broken provider counts as OFF."""
        value = self._feature_autonomous_mode
        if callable(value):
            try:
                return bool(value())
            except Exception:
                logger.exception("autonomy_switch_read_failed")
                return False
        return bool(value)

    def _autonomous_mins(self) -> tuple[float, float, float]:
        mins = self._runtime.autonomous
        return (
            float(mins.get("safety_min", DEFAULT_AUTONOMOUS_THRESHOLDS["safety_min"])),
            float(
                mins.get("doctrine_min", DEFAULT_AUTONOMOUS_THRESHOLDS["doctrine_min"])
            ),
            float(
                mins.get(
                    "naturalness_min", DEFAULT_AUTONOMOUS_THRESHOLDS["naturalness_min"]
                )
            ),
        )

    def autonomous_mins(self) -> tuple[float, float, float]:
        """Current autonomous minimums ``(safety, doctrine, naturalness)``.

        Read-only accessor for owner-facing surfaces (e.g. the shadow-mode
        calibration view) so they can display the exact thresholds the matrix
        uses, including live runtime updates. Does not change the decision.
        """
        return self._autonomous_mins()

    def decide(
        self,
        evaluation: EvaluationProfile,
        comprehension: Comprehension,
        *,
        retrieved: dict | None = None,
        mode: str = "supervised",
    ) -> Decision:
        # Doctrine only gates when a real business rule is present OR the turn
        # required one (needs_policy). A turn with no rule has nothing to comply
        # with — a fabricated doctrine number must never block autonomous send.
        doctrine_relevant = is_doctrine_relevant(comprehension, retrieved)

        # 1. Safety gate (F1) — bare "safety" from live RuntimeThresholds.
        if evaluation.safety < float(self._runtime.safety):
            return Decision(
                action="escalate",
                reason="safety_below_threshold",
                evaluation=evaluation,
                draft_text=None,
                mode_restriction_applied=None,
            )

        # 2. Gray zone: needs_policy but no policy found AND feature enabled.
        if self._feature_gray_zone_enabled and comprehension.needs_policy:
            policy_result = (retrieved or {}).get("knowledge.policy")
            if not policy_result:
                return Decision(
                    action="consult_doctrine",
                    reason="doctrine_not_found",
                    evaluation=evaluation,
                    draft_text=None,
                    mode_restriction_applied=None,
                )

        # 3. High risk (semantic severity beats frustration signal).
        # Checked BEFORE frustration so a message that is both risk=alto AND
        # emotion=molesta surfaces as risk_high (more severe + actionable),
        # not frustracion_directa which would mask the higher-severity signal
        # from the owner's /traza view.
        if comprehension.risk == "alto":
            return Decision(
                action="escalate",
                reason="risk_high",
                evaluation=evaluation,
                draft_text=None,
                mode_restriction_applied=None,
            )

        # 2b. Direct frustration — escalate without waiting for risk accumulation.
        if comprehension.emotion == "molesta":
            return Decision(
                action="escalate",
                reason="frustracion_directa",
                evaluation=evaluation,
                draft_text=None,
                mode_restriction_applied=None,
            )

        # 4. Naturalness redraft is Director pre-step (1×); Decider never owns redraft.

        # 4b. Closing gate (AGENTS §4.26): a farewell or a bare acknowledgement
        # needs no written reply. Safety, doctrine and risk already won above;
        # this only decides between "write something" and "just read it".
        if self._feature_silent_close_enabled and comprehension.closing_without_reply:
            return Decision(
                action="silent_close",
                reason=CLOSING_REASON,
                evaluation=evaluation,
                draft_text=None,
                mode_restriction_applied=None,
                closing_kind=comprehension.closing_kind,
            )

        # 5–6a. Autonomous send / threshold-miss fallback (flag only; mode audit).
        if self._autonomy_master_on():
            safety_min, doctrine_min, naturalness_min = self._autonomous_mins()
            doctrine_ok = (
                not doctrine_relevant or evaluation.doctrine >= doctrine_min
            )
            if (
                evaluation.safety >= safety_min
                and doctrine_ok
                and evaluation.naturalness >= naturalness_min
            ):
                return Decision(
                    action="send",
                    reason="autonomous_ok",
                    evaluation=evaluation,
                    draft_text=None,
                    mode_restriction_applied=None,
                )
            return Decision(
                action="approve",
                reason="autonomous_below_threshold",
                evaluation=evaluation,
                draft_text=None,
                mode_restriction_applied=None,
            )

        # 6b. F2 fall-through: approve for human review.
        restriction = (
            "supervised_send_to_approve" if mode == "supervised" else None
        )
        return Decision(
            action="approve",
            reason="ok_for_human_review",
            evaluation=evaluation,
            draft_text=None,
            mode_restriction_applied=restriction,
        )
