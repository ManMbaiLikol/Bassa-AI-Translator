"""Grammatical transformation rules for Bassa translation."""
import re

from backend.engine.tokenizer import is_number_token, tokenize_french


# Construction labels are not translation templates. Negation placement depends
# on the verb/auxiliary and mood; the lexical fallback cannot check either.
# Observed contrasts: Jean 4; 1 Jean 4:1; Jean 7:30,39; Jean 16:10,16,21.
_FRENCH_NEGATIVE_LABELS = {
    "pas": "négation simple",
    "plus": "arrêt ou disparition",
    "jamais": "négation temporelle",
    "ni": "négation coordonnée",
    "rien": "négation d’objet",
    "aucun": "absence",
    "aucune": "absence",
}
_CLAUSE_BOUNDARY = re.compile(r"(?<!\d)[.,;:!?]|[.,;:!?](?!\d)|\n")


def french_unresolved_negation(text: str) -> str | None:
    """Identify clear cases before the dictionary breaks the sentence into words."""
    for clause in _CLAUSE_BOUNDARY.split(text):
        tokens = tokenize_french(clause)
        if tokens[:2] == ["pas", "encore"]:
            return "action pas encore accomplie"
        if "ne" not in tokens:
            continue
        pos = tokens.index("ne")
        tail = tokens[pos + 1:]
        for index, token in enumerate(tail):
            if token in {"ne", "que"}:
                # A restriction or a new clause is not a simple negation.
                break
            if token == "pas" and tail[index + 1:index + 2] == ["encore"]:
                return "action pas encore accomplie"
            if token == "pas" and pos == 0 and "?" not in text:
                return "interdiction ou consigne négative"
            if token in _FRENCH_NEGATIVE_LABELS:
                return _FRENCH_NEGATIVE_LABELS[token]
        return "construction avec « ne » à vérifier"
    return None


def apply_db_rules(word_results: list[dict], rules: list[dict]) -> list[dict]:
    """Apply admin-defined DB rules (GrammaticalRule) to the token list.

    Each rule's `pattern` is a regex matched against the source token.
    If it matches, `transformation` becomes the Bassa translation and the
    token is marked found=True — so hardcoded preposition-removal rules
    that only drop unfound tokens will preserve it.
    """
    result = list(word_results)
    for rule in rules:
        pattern = rule.get("pattern", "").strip()
        transformation = rule.get("transformation", "").strip()
        if not pattern:
            continue
        try:
            compiled = re.compile(f"^(?:{pattern})$", re.IGNORECASE | re.UNICODE)
        except re.error:
            continue
        for t in result:
            if not is_number_token(t["source"]) and compiled.match(t["source"]):
                t["translated"] = transformation
                t["found"] = True
    return result


def apply_french_rules(tokens: list[str], translated_tokens: list[dict]) -> list[dict]:
    """Apply French-to-Bassa grammatical transformations.

    Each token dict has: source, translated, found
    """
    result = list(translated_tokens)

    # Rule 1: Remove articles (le, la, les, un, une, des, du) - they don't exist in Bassa
    articles = {"le", "la", "les", "un", "une", "des", "du"}
    result = [t for t in result if t["source"] not in articles]

    # Rule 2: Remove prepositions that Bassa handles differently
    # "de" and "à" are removed; others like "avec", "dans", "pour" are kept if found in dict
    skip_prepositions = {"de", "à", "d"}
    result = [t for t in result if t["source"] not in skip_prepositions or t["found"]]

    # Rule 2b: Marqueur locatif — "au" / "aux" (à + le/les) → "i" en Bassa
    # En Bassa le déplacement vers un lieu se marque par le préfixe locatif "i",
    # jamais par l'article français contracté "au/aux".
    for t in result:
        if t["source"] in ("au", "aux") and not t["found"]:
            t["translated"] = "i"
            t["found"] = True

    return result


def apply_english_rules(tokens: list[str], translated_tokens: list[dict]) -> list[dict]:
    """Apply English-to-Bassa grammatical transformations."""
    result = list(translated_tokens)

    # Rule 1: Remove articles
    articles = {"the", "a", "an"}
    result = [t for t in result if t["source"] not in articles]

    # Rule 2: Remove auxiliary verbs that don't translate
    auxiliaries = {"is", "are", "was", "were", "do", "does", "did", "am"}
    result = [t for t in result if t["source"] not in auxiliaries]

    # Rule 3: Remove prepositions that don't map; keep those found in dict
    skip_preps = {"of", "to", "at"}
    result = [t for t in result if t["source"] not in skip_preps or t["found"]]

    return result


def apply_rules(tokens: list[str], translated_tokens: list[dict], language: str) -> list[dict]:
    if language == "fr":
        return apply_french_rules(tokens, translated_tokens)
    return apply_english_rules(tokens, translated_tokens)
