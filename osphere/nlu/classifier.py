"""Stage 3 orchestrator: rules first, LLM only when needed."""

from __future__ import annotations

from osphere.commands.registry import allowed_app_names
from osphere.config import Config
from osphere.intents import Understanding, unknown
from osphere.nlu import rules
from osphere.nlu.llm import understand_with_llm


class IntentClassifier:
    """Turn a transcript into an :class:`Understanding`.

    The rule engine answers immediately when it is confident.  Otherwise the
    LLM (if configured) gets a second opinion, and if that fails too we return
    whatever the rules guessed - or ``UNKNOWN``.
    """

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()

    def understand(self, text: str) -> Understanding:
        text = (text or "").strip()
        if not text:
            return unknown(text)

        rule_result = rules.classify(text)
        if rule_result and rule_result.confidence >= self.config.llm_min_rule_confidence:
            return rule_result

        if self.config.llm_enabled and self.config.llm_api_key:
            llm_result = understand_with_llm(text, self.config, allowed_app_names())
            if llm_result and llm_result.intent.value != "UNKNOWN":
                return llm_result

        return rule_result or unknown(text)
