import pytest

from backend.api import translate
from backend.engine import dictionary_engine
from backend.models.corpus import CorpusPair
from backend.models.dictionary import DictionaryEntry


@pytest.fixture
def engine(client, db, monkeypatch):
    factory = lambda: db.__class__(bind=db.get_bind())
    monkeypatch.setattr(dictionary_engine, "SessionLocal", factory)
    def load(*entries):
        db.add_all(entries)
        db.commit()
        translate.register_engine("dictionary", dictionary_engine.DictionaryEngine())
        return client
    return load


def _translate(client, text, source_language):
    response = client.post("/api/translate", json={"text": text, "source_language": source_language})
    assert response.status_code == 200, response.text
    return response.json()


def test_reverse_respects_distinct_letters_and_tones(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="lune", bassa_word="sôñ"),
        DictionaryEntry(source_language="fr", source_word="boire", bassa_word="nyó"),
    )
    assert _translate(client, "sôñ", "bas")["translated_text"] == "lune"
    assert _translate(client, "soñ", "bas")["translated_text"] == "lune"
    assert _translate(client, "son", "bas")["translated_text"] == "son"
    assert _translate(client, "nyo", "bas")["translated_text"] == "boire"
    assert _translate(client, "nyò", "bas")["translated_text"] == "nyò"


def test_relaxed_tonal_lookup_does_not_pick_an_arbitrary_sense(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="sens A", bassa_word="nyó"),
        DictionaryEntry(source_language="fr", source_word="sens B", bassa_word="nyò"),
    )
    assert _translate(client, "nyó", "bas")["translated_text"] == "sens A"
    assert _translate(client, "nyò", "bas")["translated_text"] == "sens B"
    assert _translate(client, "nyo", "bas")["translated_text"] == "nyo"


@pytest.mark.parametrize("source_language", ["fr", "en", "bas"])
def test_numeric_literals_survive_lexical_fallback(engine, source_language):
    client = engine()
    data = _translate(client, "test 12 500,75 ; 14:30 le 10/12/2026 à -3%", source_language)
    for literal in ("12 500,75", "14:30", "10/12/2026", "-3%"):
        assert literal in data["translated_text"]


def test_corpus_soft_matches_are_examples_only(engine):
    # Artificial tokens exercise ranking independently of linguistic judgments.
    client = engine(CorpusPair(
        source_language="fr", source_text="Traduction de référence",
        bassa_text="téka béna móna déna kóla dóna sóna", is_verified=True,
    ))
    exact = _translate(client, "téka béna móna déna kóla dóna sóna", "bas")
    assert exact["engine"] == "dictionary+corpus"
    assert exact["translated_text"] == "Traduction de référence"
    near = _translate(client, "téka béna móna déna kóla dóna tána", "bas")
    assert near["engine"] == "dictionary"
    assert near["translated_text"] != exact["translated_text"]
    assert any("Exemple proche, pas une traduction" in warning for warning in near["warnings"])
    reversed_words = _translate(client, "sóna dóna kóla déna móna béna téka", "bas")
    assert reversed_words["translated_text"] != exact["translated_text"]
    assert not any("Exemple proche" in warning for warning in reversed_words["warnings"])


def test_corpus_does_not_reuse_unverified_or_conflicting_translations(engine):
    client = engine(
        CorpusPair(source_language="fr", source_text="A", bassa_text="téka béna móna", is_verified=False),
        CorpusPair(source_language="fr", source_text="B", bassa_text="móna déna kóla", is_verified=True),
        CorpusPair(source_language="fr", source_text="C", bassa_text="móna déna kóla", is_verified=True),
    )
    assert _translate(client, "téka béna móna", "bas")["engine"] == "dictionary"
    conflicting = _translate(client, "móna déna kóla", "bas")
    assert conflicting["engine"] == "dictionary"
    assert any("Plusieurs traductions" in warning for warning in conflicting["warnings"])


def test_generation_does_not_claim_a_calibrated_score():
    from types import SimpleNamespace
    from backend.engine.llm_engine import LLMEngine
    from backend.engine.translation_guidance import GuidanceMemory

    llm = LLMEngine.__new__(LLMEngine)
    llm._guidance = GuidanceMemory()
    llm._client = SimpleNamespace(messages=SimpleNamespace(
        create=lambda **_: SimpleNamespace(content=[SimpleNamespace(text="nyó")], stop_reason="end_turn"),
    ))
    llm._dict_engine = SimpleNamespace(reviewed_translations=lambda *_: frozenset(), translate=lambda *_: SimpleNamespace(word_translations=[]))
    output = llm.translate("boire", "fr")
    assert output.engine == "llm-claude"
    assert output.confidence == 0.0
    assert output.translated_text == "nyó"


def test_translation_page_uses_result_origin_instead_of_certainty_bar(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Traduction automatique non vérifiée" in page.text
    assert "Math.round(result.confidence" not in page.text


@pytest.mark.parametrize("source", ["J'ai faim", "J’ai faim", "Jʼai\u00a0faim"])
def test_dictionary_matches_all_mobile_apostrophes(engine, source):
    client = engine(DictionaryEntry(
        source_language="fr", source_word="j'ai faim",
        bassa_word="Djal I Gwé me", is_verified=True,
    ))
    result = _translate(client, source, "fr")
    assert result["source_text"] == source
    assert result["translated_text"] == "Djal I Gwé me"
    assert len(result["word_translations"]) == 1


def test_reverse_reference_is_saved_with_full_language_code(engine, db):
    from backend.models.history import TranslationHistory

    client = engine(DictionaryEntry(
        source_language="fr", source_word="j'ai faim",
        bassa_word="Djal I Gwé me", is_verified=True,
    ))
    result = _translate(client, "Djal I Gwé me", "bas")
    assert result["translated_text"] == "j'ai faim"
    history = db.get(TranslationHistory, result["history_id"])
    assert history.source_language == "bas"
    assert history.source_text == "Djal I Gwé me"


def test_word_by_word_result_is_labelled_even_at_full_coverage(engine):
    client = engine(*[
        DictionaryEntry(source_language="fr", source_word=fr, bassa_word=bas)
        for fr, bas in [("voici", "ìni"), ("ma", "yáêm"), ("femme", "muda")]
    ])
    result = _translate(client, "Voici ma femme", "fr")
    assert result["confidence"] == 1.0  # legacy API value measures coverage only
    assert any("mot à mot" in warning for warning in result["warnings"])


@pytest.mark.parametrize(("source", "kind"), [
    ("Le voisin ne ferme pas la fenêtre.", "Négation simple"),
    ("N’ouvrez pas le volet !", "Interdiction"),
    ("N’ouvrez-vous pas le volet ?", "Négation simple"),
    ("La lampe ne brille plus.", "Arrêt ou disparition"),
    ("Le facteur n’est pas encore passé.", "Action pas encore accomplie"),
    ("Le bus ne s’arrête jamais à ce rond-point.", "Négation temporelle"),
    ("Le train ne s'arrête ni ici ni là.", "Négation coordonnée"),
    ("Elle ne fait que lire.", "Construction avec"),
])
def test_dictionary_abstains_when_missing_full_negative_expression(engine, source, kind):
    client = engine()
    result = _translate(client, source, "fr")
    assert result["engine"] == "translation-unavailable"
    assert result["source_text"] == source
    assert result["translated_text"] == ""
    assert any(warning.startswith(kind) for warning in result["warnings"])


def test_exact_verified_negative_phrase_can_be_reused(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="le bus ne passe pas", bassa_word="témoin", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="la lampe ne brille plus", bassa_word="non relu", is_verified=False),
    )
    assert _translate(client, "Le bus ne passe pas", "fr")["translated_text"] == "témoin"
    assert _translate(client, "Le bus ne passe pas.", "fr")["translated_text"] == "témoin"
    assert _translate(client, "Le bus ne passe pas ?", "fr")["engine"] == "translation-unavailable"
    assert _translate(client, "La lampe ne brille plus", "fr")["engine"] == "translation-unavailable"


def test_lexical_pas_or_comparative_plus_is_not_a_negation(engine):
    client = engine()
    for phrase in ("Un pas de côté.", "Plus de lumière arrive ici."):
        result = _translate(client, phrase, "fr")
        assert result["engine"] == "dictionary"
        assert "ɓé" not in result["translated_text"]


def test_verified_neutral_expression_found_with_period(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="le train arrive bientôt",
                        bassa_word="témoignage", is_verified=True),
    )
    assert _translate(client, "Le train arrive bientôt.", "fr")["translated_text"] == "témoignage"
    assert _translate(client, "Le train arrive bientôt ?", "fr")["translated_text"] != "témoignage"


def test_terminal_period_does_not_break_a_tie_between_verified_forms(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="frappe à la fenêtre",
                        bassa_word="première réponse", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="frappe à la fenêtre.",
                        bassa_word="autre réponse", is_verified=True),
    )
    result = _translate(client, "Frappe à la fenêtre.", "fr")
    assert result["translated_text"] == ""
    assert result["verified_alternatives"] == ["autre réponse", "première réponse"]


@pytest.mark.parametrize("source_language", ["fr", "en", "bas"])
def test_hours_and_minutes_kept_together(engine, source_language):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="h", bassa_word="témoin")
    )
    data = _translate(client, "test 9 h 05 ; 2h ; 16h45", source_language)
    assert [w["source"] for w in data["word_translations"][1:]] == ["9 h 05", "2h", "16h45"]
    assert all(x in data["translated_text"] for x in ("9 h 05", "2h", "16h45"))


def test_clock_guard_accepts_equivalent_notation_and_blocks_changes():
    from backend.engine.translation_guidance import rejection_reason

    assert rejection_reason("Rendez-vous vers 9 h 05.", "Note 09:05.") is None
    assert rejection_reason("Rendez-vous vers 9 h 05.", "Note 09:50.") == "des données chiffrées ont changé"
    assert rejection_reason("Cela dure 2 h.", "Note 2.") == "des données chiffrées ont changé"


def test_dictionary_exposes_verified_alternatives_without_choosing(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="salutation",
                        bassa_word="ɓè", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="salutation.",
                        bassa_word="ɓé", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="salutation",
                        bassa_word="ɓa", is_verified=False),
        DictionaryEntry(source_language="fr", source_word="salutation?",
                        bassa_word="ɓò", is_verified=True),
    )
    for source in ("Salutation", "Salutation."):
        result = _translate(client, source, "fr")
        assert result["verified_alternatives"] == ["ɓè", "ɓé"]
        assert result["translated_text"] == "" and result["engine"] == "translation-unavailable"
        assert result["word_translations"] == []
    question = _translate(client, "Salutation?", "fr")
    assert question["verified_alternatives"] == [] and question["translated_text"] == "ɓò"


def test_reverse_options_do_not_mix_tonal_spellings_or_unverified_entries(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="alpha", bassa_word="ɓè", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="bêta", bassa_word="ɓè", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="autre", bassa_word="ɓè", is_verified=False),
        DictionaryEntry(source_language="fr", source_word="gamma", bassa_word="ɓé", is_verified=True),
    )
    exact = _translate(client, "ɓè", "bas")
    assert exact["verified_alternatives"] == ["alpha", "bêta"] and exact["translated_text"] == ""
    distinct_tone = _translate(client, "ɓé", "bas")
    assert distinct_tone["verified_alternatives"] == [] and distinct_tone["translated_text"] == "gamma"


def test_dictionary_uses_verified_form_ahead_of_provisional_phrase(engine):
    client = engine(
        DictionaryEntry(source_language="fr", source_word="formule test",
                        bassa_word="ɓè", is_verified=False),
        DictionaryEntry(source_language="fr", source_word="formule test.",
                        bassa_word="ɓé", is_verified=True),
    )
    assert _translate(client, "Formule test", "fr")["translated_text"] == "ɓé"
