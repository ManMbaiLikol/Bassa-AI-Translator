import re
import unicodedata

# Common French contractions and their expansions
FR_CONTRACTIONS = {
    "l'": "le ",
    "d'": "de ",
    "j'": "je ",
    "n'": "ne ",
    "c'": "ce ",
    "s'": "se ",
    "m'": "me ",
    "t'": "te ",
    "qu'": "que ",
    "aujourd'hui": "aujourd'hui",  # Keep as single token
}

# French stop words that may be skipped in translation
FR_STOP_WORDS = {"le", "la", "les", "un", "une", "des", "du", "de", "à", "et", "est", "en", "que", "qui", "dans", "pour", "ce", "se"}

# English stop words
EN_STOP_WORDS = {"the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "to", "for", "of", "and", "it", "this", "that"}

# Dates, heures et décimaux sont des unités à recopier, pas des mots à traduire.
# Preserve compact/typographic clock expressions as one unit. A bare
# "2 h" may be a duration or an hour; do not infer which from the spelling.
_CLOCK_H = r"(?<![\w+−-])(?:[01]?\d|2[0-3])[ \u00a0\u202f]*h[ \u00a0\u202f]*[0-5]\d(?!\w)"
_HOUR_UNIT = r"(?<![\w+−-])\d+[ \u00a0\u202f]*h\b(?![ \u00a0\u202f]*\d)"
_SCALAR = r"[+−-]?\d+(?:(?<=\d)[,.:/\-]\d+|[ \u00a0\u202f]\d{3}(?!\d))*(?:[%‰])?"
_NUMBER = rf"(?:{_CLOCK_H}|{_HOUR_UNIT}|{_SCALAR})"
_NUMBER_RE = re.compile(_NUMBER)
_RE_FR = re.compile(_NUMBER + r"|[a-zà-ÿ']+")
_RE_EN = re.compile(_NUMBER + r"|[a-z']+")
_RE_BAS = re.compile(_NUMBER + r"|[^\W\d_]+(?:['’][^\W\d_]+)*")


def is_number_token(token: str) -> bool:
    return _NUMBER_RE.fullmatch(token) is not None


def numeric_literals(text: str) -> list[str]:
    return _NUMBER_RE.findall(text)


def comparable_numeric_literal(token: str) -> str:
    """Compare equivalent complete clock spellings without guessing durations."""
    hour = re.fullmatch(r"(\d{1,2})\s*(?:h|:)\s*([0-5]\d)", token)
    if hour and int(hour.group(1)) < 24:
        return f"{int(hour.group(1)):02d}:{hour.group(2)}"
    return re.sub(r"\s+", "", token).replace("−", "-")


def tokenize_bassa(text: str) -> list[str]:
    return _RE_BAS.findall(text)


# Pre-sorted contractions (longest first) without the "aujourd'hui" special case
_FR_CONTRACTIONS_SORTED = sorted(
    [(k, v) for k, v in FR_CONTRACTIONS.items() if k != "aujourd'hui"],
    key=lambda x: len(x[0]),
    reverse=True,
)


_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'"})

def normalize_source_text(text: str) -> str:
    # Keep accents and numeric separators; normalise only the apostrophe glyph.
    return unicodedata.normalize("NFC", text.translate(_APOSTROPHES)).lower()

def source_lookup_key(text: str) -> str:
    return " ".join(normalize_source_text(text).split())


def tokenize_french(text: str) -> list[str]:
    """Tokenize French text, expanding contractions."""
    text = normalize_source_text(text).strip()

    # Expand contractions (pre-sorted by length, no re-sort on each call)
    for key, replacement in _FR_CONTRACTIONS_SORTED:
        text = text.replace(key, replacement)

    # Split into words using the pre-compiled pattern
    return _RE_FR.findall(text)


def tokenize_english(text: str) -> list[str]:
    """Tokenize English text."""
    text = normalize_source_text(text).strip()
    return _RE_EN.findall(text)


def tokenize(text: str, language: str) -> list[str]:
    if language == "fr":
        return tokenize_french(text)
    return tokenize_english(text)
