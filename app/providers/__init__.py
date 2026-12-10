from __future__ import annotations

from app.config import Settings
from app.core.classification import Classifier, HeuristicClassifier
from app.providers.llm import LLMClassifier


def build_classifier(settings: Settings) -> Classifier:
    if settings.provider == "openai":
        if not settings.llm_api_key:
            raise ValueError(
                "LLM_API_KEY is required when PROVIDER=openai. "
                "Set it in the environment or use PROVIDER=heuristic."
            )
        return LLMClassifier(settings)
    return HeuristicClassifier()
