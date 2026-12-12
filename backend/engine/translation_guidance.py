"""Mémoire de traduction explicite et vérifications minimales de sortie."""
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata

from backend.engine.rule_transform import french_unresolved_negation
from backend.engine.tokenizer import comparable_numeric_literal, numeric_literals, tokenize_bassa

ABSTAIN = "[TRADUCTION_INDISPONIBLE]"
_WORDS = re.compile(r"[^\W_]+")
_STOP = set("le la les un une des de du au aux à en que qui et est ce je tu il elle on nous vous ils elles a the an of to and in is are i you he she it we they".split())
_NEGATION = set("ne pas jamais aucun aucune rien ni not no never nothing neither nor".split())


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).lower().replace("’", "'").split())


def _terms(text: str) -> tuple[str, ...]:
    return tuple(t for t in _WORDS.findall(_key(text)) if t not in _STOP and not t.isdecimal())


@dataclass(frozen=True, slots=True)
class Example:
    source_language: str
    source_text: str
    bassa_text: str
    approved_for_provider: bool
    provenance: str


class GuidanceMemory:
    """Le corpus général et les retours des utilisateurs ne sont pas importés ici."""

    def __init__(self, examples: tuple[Example, ...] = ()):
        self._exact: dict[tuple[str, str], set[str]] = {}
        indexed = []
        for ex in examples:
            self._exact.setdefault((ex.source_language, _key(ex.source_text)), set()).add(ex.bassa_text)
            if ex.approved_for_provider:
                terms = _terms(ex.source_text)
                indexed.append((ex, set(terms), set(zip(terms, terms[1:]))))
        self._indexed = tuple(indexed)

    @classmethod
    def load(cls, path: Path):
        examples = []
        with path.open(encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                if len(line) > 8000 or len(examples) >= 10000:
                    raise ValueError(f"Mémoire trop volumineuse (ligne {line_no}).")
                row = json.loads(line)
                if not isinstance(row, dict) or row.get("source_language") not in ("fr", "en"):
                    raise ValueError(f"Langue d'exemple invalide (ligne {line_no}).")
                if row.get("human_reviewed") is not True or type(row.get("approved_for_provider")) is not bool:
                    raise ValueError(f"Validation ou droits manquants (ligne {line_no}).")
                if any(not isinstance(row.get(key), str) or not row[key].strip()
                       or len(row[key]) > 500 for key in ("source_text", "bassa_text", "provenance")):
                    raise ValueError(f"Exemple invalide (ligne {line_no}).")
                examples.append(Example(row["source_language"], row["source_text"].strip(),
                                        unicodedata.normalize("NFC", row["bassa_text"].strip()),
                                        row["approved_for_provider"], row["provenance"].strip()))
        return cls(tuple(examples))

    def exact(self, text: str, lang: str) -> str | None:
        options = self.exact_candidates(text, lang)
        return next(iter(options)) if len(options) == 1 else None

    def exact_candidates(self, text: str, lang: str) -> frozenset[str]:
        return frozenset(self._exact.get((lang, _key(text)), ()))

    def similar(self, text: str, lang: str, limit: int = 4) -> list[dict[str, str]]:
        query = _terms(text)
        words = set(query)
        if len(words) < 2:
            return []
        ordered = set(zip(query, query[1:]))
        polarity = bool(words & _NEGATION) or "n't" in _key(text)
        ranked = []
        for ex, vocab, bigrams in self._indexed:
            if ex.source_language != lang or _key(ex.source_text) == _key(text):
                continue
            if (bool(vocab & _NEGATION) or "n't" in _key(ex.source_text)) != polarity:
                continue
            overlap = len(words & vocab)
            if overlap < 2:
                continue
            score = 2 * overlap / (len(words) + len(vocab)) + 0.15 * len(ordered & bigrams) / max(1, len(ordered))
            if score >= 0.30:
                ranked.append((score, ex))
        ranked.sort(key=lambda row: (-row[0], _key(row[1].source_text), row[1].bassa_text))
        selected, seen = [], set()
        for _, ex in ranked:
            key = _key(ex.source_text)
            if key in seen or len(self._exact[(lang, key)]) != 1:
                continue
            selected.append({"source": ex.source_text, "bassa": ex.bassa_text})
            seen.add(key)
            if len(selected) >= limit:
                break
        return selected


def _fingerprint(text: str) -> tuple[str, ...]:
    return tuple(_WORDS.findall(_key(text)))


def _numbers(text: str) -> Counter:
    return Counter(comparable_numeric_literal(n) for n in numeric_literals(text))


def rejection_reason(source: str, output: str) -> str | None:
    if output.strip() == ABSTAIN or not _fingerprint(output):
        return "la traduction est absente"
    if _fingerprint(output) == _fingerprint(source):
        return "la sortie recopie le texte source"
    if _numbers(source) != _numbers(output):
        return "des données chiffrées ont changé"
    return None


def french_polarity_rejection(source: str, output: str) -> str | None:
    """Conservative check on new outputs only, not proof of a faithful translation."""
    kind = french_unresolved_negation(source)
    if not kind or kind == "construction avec « ne » à vérifier":
        return None
    words = tuple(token.replace("ɓ", "b") for token in tokenize_bassa(_key(output)))
    negative_particle = "bé" in words or "be" in words
    if kind == "interdiction ou consigne négative":
        if not set(words).intersection({"bañ", "bân", "baŋ"}):
            return "l’interdiction n’est pas confirmée"
    elif kind == "arrêt ou disparition":
        if not any(a == "ha" and b in {"bé", "be"} for a, b in zip(words, words[1:])):
            return "la nuance « ne… plus » n’est pas confirmée"
    elif kind == "action pas encore accomplie":
        if not any(a in {"bé", "be", "yè", "yé"} and b in {"ngi", "ŋgi", "ngì", "ŋgì"}
                   for a, b in zip(words, words[1:])):
            return "la nuance « pas encore » n’est pas confirmée"
    elif not negative_particle:
        return "la négation n’est pas confirmée"
    return None
