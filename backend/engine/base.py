from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class WordTranslation:
    source: str
    translated: str
    found: bool = True


@dataclass
class TranslationResult:
    source_text: str
    translated_text: str
    source_language: str
    confidence: float = 0.0
    word_translations: list[WordTranslation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    engine: str = ""
    verified_alternatives: list[str] = field(default_factory=list)


def ambiguous_translation(text: str, language: str, dictionary_candidates: frozenset[str]) -> TranslationResult:
    """Do not pick a default or publish candidates from private guidance or the corpus."""
    return TranslationResult(
        source_text=text, source_language=language, translated_text="",
        engine="translation-unavailable",
        warnings=["Plusieurs traductions vérifiées diffèrent : contexte nécessaire."],
        verified_alternatives=sorted(dictionary_candidates, key=lambda value: (value.casefold(), value))
        if len(dictionary_candidates) > 1 else [],
    )


class TranslationEngine(ABC):
    @abstractmethod
    def translate(self, text: str, source_language: str) -> TranslationResult:
        ...

    @abstractmethod
    def reload(self) -> None:
        """Reload internal data (e.g. dictionary cache) without restart."""
        ...
