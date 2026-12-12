import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.api import translate
from backend.engine.base import TranslationResult
from backend.engine.llm_engine import LLMEngine
from backend.engine.translation_guidance import ABSTAIN, Example, GuidanceMemory, rejection_reason


def _ex(source, target, *, allowed=True, lang="fr"):
    return Example(lang, source, target, allowed, "fixture non linguistique")


def _model(guidance, output, local_text=""):
    llm = LLMEngine.__new__(LLMEngine)
    llm._guidance = guidance
    llm._client = SimpleNamespace(messages=SimpleNamespace(create=Mock(
        return_value=SimpleNamespace(content=[SimpleNamespace(text=output)], stop_reason="end_turn"),
    )))
    llm._dict_engine = SimpleNamespace(reviewed_translations=Mock(return_value=frozenset()), translate=Mock(side_effect=lambda text, lang: TranslationResult(
        source_text=text, source_language=lang, translated_text=local_text, engine="dictionary",
    )))
    return llm


def _route(client, model, text, language="fr"):
    translate.register_engine("llm", model)
    response = client.post("/api/translate", json={
        "text": text, "source_language": language, "engine_type": "llm",
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_reviewed_local_match_does_not_send_any_request(client):
    model = _model(GuidanceMemory((_ex("Tu viens demain ?", "ɓé", allowed=False),)), "erreur")
    result = _route(client, model, "Tu viens demain ?")
    assert result["engine"] == "reviewed-memory"
    assert result["translated_text"] == "ɓé"
    model._client.messages.create.assert_not_called()


def test_only_matching_exportable_examples_leave_app(client):
    memory = GuidanceMemory((
        _ex("Je paie le transport demain", "fixture ɓ"),
        _ex("Je ne paie pas le transport demain", "NEGATION"),
        _ex("Paie transport maintenant", "PRIVÉ", allowed=False),
        _ex("La montagne est enneigée", "SANS RAPPORT"),
        _ex("Paie transport demain", "AUTRE LANGUE", lang="en"),
    ))
    model = _model(memory, "prévision ɓ 12")
    answer = _route(client, model, "Je paie 12 pour le transport demain.")
    assert answer["engine"] == "llm-claude"
    outgoing = json.loads(model._client.messages.create.call_args.kwargs["messages"][0]["content"])
    assert outgoing["exemples"] == [{"source": "Je paie le transport demain", "bassa": "fixture ɓ"}]
    assert outgoing["texte"] == "Je paie 12 pour le transport demain."
    assert "provenance" not in str(outgoing)


def test_ambiguous_exact_pair_is_not_reused():
    mem = GuidanceMemory((_ex("Paie transport.", "A"), _ex("Paie transport.", "B")))
    assert mem.exact("Paie transport.", "fr") is None
    assert mem.exact("Paie transport ?", "fr") is None
    assert mem.similar("Paie le transport demain", "fr") == []


@pytest.mark.parametrize("generated", [" J’ARRIVE à 14 heures ! ", "kê 15", ABSTAIN, ""])
def test_copy_changed_numbers_abstention_and_empty_are_not_exposed(client, generated):
    model = _model(GuidanceMemory(), generated, local_text="J'arrive à 14 heures")
    result = _route(client, model, "J'arrive à 14 heures")
    assert result["engine"] == "translation-unavailable"
    assert result["translated_text"] == ""
    assert "Aucune traduction fiable disponible." in result["warnings"]


def test_rejection_can_return_a_marked_dictionary_result(client):
    model = _model(GuidanceMemory(), "Je viens demain", local_text="mè ɓé")
    result = _route(client, model, "Je viens demain")
    assert result["engine"] == "dictionary"
    assert result["translated_text"] == "mè ɓé"
    assert "Résultat de secours du dictionnaire." in result["warnings"]


def test_truncated_reply_is_not_exposed(client):
    model = _model(GuidanceMemory(), "mè ɓé")
    model._client.messages.create.return_value.stop_reason = "max_tokens"
    result = _route(client, model, "Je viens demain")
    assert result["translated_text"] == ""
    assert any("tronquée" in text for text in result["warnings"])


def test_number_literals_allow_spacing_but_check_multiplicity_and_dates():
    assert rejection_reason("12 500 à 14:30", "ɓ 12 500 nlè 14:30") is None
    assert rejection_reason("12 et 12", "ɓ 12") is not None
    assert rejection_reason("Le 12/12/2026", "ɓ 12/12/2025") is not None


def test_file_requires_review_and_explicit_provider_decision(tmp_path):
    p = tmp_path / "guide.jsonl"
    row = dict(source_language="fr", source_text="une phrase", bassa_text="ɓ déjà",
               provenance="fixture", human_reviewed=True)
    p.write_text(json.dumps(row), encoding="utf-8")
    with pytest.raises(ValueError, match="Validation ou droits"):
        GuidanceMemory.load(p)
    row["approved_for_provider"] = False
    p.write_text(json.dumps(row), encoding="utf-8")
    assert GuidanceMemory.load(p).exact("une phrase", "fr") == "ɓ déjà"


def test_hybrid_reuses_unique_verified_dictionary_entry_without_calling_model(client, db):
    from backend.models.dictionary import DictionaryEntry
    from backend.engine.dictionary_engine import DictionaryEngine

    db.add_all([
        DictionaryEntry(source_language="fr", source_word="La cour est calme",
                        bassa_word="réponse test", is_verified=True),
        DictionaryEntry(source_language="fr", source_word="La cour est bruyante",
                        bassa_word="réponse provisoire", is_verified=False),
    ])
    db.commit()
    model = _model(GuidanceMemory(), "sortie factice")
    model._dict_engine = DictionaryEngine(db)
    known = _route(client, model, "La cour est calme.")
    assert known["engine"] == "reviewed-memory"
    assert known["translated_text"] == "réponse test"
    model._client.messages.create.assert_not_called()
    assert _route(client, model, "La cour est bruyante")["engine"] == "llm-claude"
    model._client.messages.create.assert_called_once()


def test_hybrid_declines_conflicting_verified_entries_without_sending_input(client):
    memory = GuidanceMemory((_ex("Le portail se ferme", "première référence", allowed=False),))
    model = _model(memory, "sortie factice")
    model._dict_engine.reviewed_translations.return_value = frozenset({"autre référence"})
    result = _route(client, model, "Le portail se ferme")
    assert result["engine"] == "translation-unavailable" and result["translated_text"] == ""
    assert any("contexte nécessaire" in warning for warning in result["warnings"])
    model._client.messages.create.assert_not_called()


@pytest.mark.parametrize(("text", "unconfirmed", "marker_fixture"), [
    ("Le volet ne ferme pas.", "a lama", "a lama ɓé"),
    ("Ne quittez pas la cour.", "a lama bé", "i lama bañ"),
    ("La lampe ne brille plus.", "a lama bé", "a lama ha bé"),
    ("Le train n’est pas encore parti.", "a lama ngi", "a yé ngi lama"),
])
def test_hybrid_polarity_guard(client, text, unconfirmed, marker_fixture):
    # Synthetic outputs only exercise the markers, not translation quality.
    model = _model(GuidanceMemory(), unconfirmed)
    result = _route(client, model, text)
    assert result["engine"] == "translation-unavailable"
    model = _model(GuidanceMemory(), marker_fixture)
    result = _route(client, model, text)
    assert result["engine"] == "llm-claude"
    assert any("non vérifiée" in x for x in result["warnings"])


def test_hybrid_rejects_other_provider_stop_reasons(client):
    model = _model(GuidanceMemory(), "sortie factice")
    model._client.messages.create.return_value.stop_reason = "tool_use"
    assert _route(client, model, "Le portail ferme bientôt.")["engine"] == "translation-unavailable"


def test_hybrid_returns_public_dictionary_forms_but_keeps_guidance_private(client):
    memory = GuidanceMemory((_ex("Le portail se ferme", "référence privée", allowed=False),))
    model = _model(memory, "sortie factice")
    model._dict_engine.reviewed_translations.return_value = frozenset({"forme bêta", "forme alpha"})
    result = _route(client, model, "Le portail se ferme")
    assert result["verified_alternatives"] == ["forme alpha", "forme bêta"]
    assert "référence privée" not in json.dumps(result, ensure_ascii=False)
    assert not result["translated_text"]
    model._client.messages.create.assert_not_called()
