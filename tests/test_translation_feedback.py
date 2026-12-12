from backend.api import translate
from backend.engine.dictionary_engine import DictionaryEngine
from backend.models.contribution import Contribution
from backend.models.corpus import CorpusPair
from backend.models.dictionary import DictionaryEntry
from backend.models.history import TranslationHistory
from backend.models.user import User, UserRole
from backend.services.auth_service import create_access_token


def _session(db, name, role=UserRole.contributor):
    user = User(username=name, email=f"{name}@test.example", role=role)
    db.add(user)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}


def _submit(client, history_id, headers=None, **fields):
    return client.post("/api/translate/feedback", json={
        "history_id": history_id, "add_to_corpus": True, **fields,
    }, headers=headers)


def test_translation_proposal_reaches_corpus_only_after_review(client, db):
    contributor = _session(db, "locuteur")
    reviewer = _session(db, "relecteur", UserRole.reviewer)
    response = client.post("/api/translate", json={"text": "salut"}, headers=contributor)
    assert response.status_code == 200
    history_id = response.json()["history_id"]

    first = _submit(client, history_id, contributor)
    assert first.status_code == 200
    assert first.json()["status"] == "pending_review"
    assert _submit(client, history_id, contributor).json() == first.json()
    assert db.query(Contribution).count() == 1
    assert client.get("/api/corpus").json()["total"] == 0

    url = "/api/contributions/{}/review".format(first.json()["contribution_id"])
    assert client.put(url, json={"status": "approved"}, headers=contributor).status_code == 403
    assert client.put(url, json={"status": "approved"}, headers=reviewer).status_code == 200
    pair = db.query(CorpusPair).one()
    assert pair.is_verified
    assert _submit(client, history_id, contributor).json() == {
        "status": "already_exists", "pair_id": pair.id,
    }


def test_feedback_is_limited_to_own_translation(client, db):
    owner = _session(db, "auteur")
    other = _session(db, "autre")
    history_id = client.post("/api/translate", json={"text": "privé"}, headers=owner).json()["history_id"]
    assert _submit(client, history_id).status_code == 401
    assert _submit(client, history_id, other).status_code == 404
    assert db.query(Contribution).count() == 0
    assert db.query(CorpusPair).count() == 0


def test_reverse_translation_and_correction_keep_corpus_direction(client, db, monkeypatch):
    account = _session(db, "locutrice")
    db.add(DictionaryEntry(source_language="fr", source_word="salut", bassa_word="Mboló", is_verified=True))
    db.commit()
    from backend.engine import dictionary_engine
    monkeypatch.setattr(dictionary_engine, "SessionLocal", lambda: db.__class__(bind=db.get_bind()))
    real_dictionary = DictionaryEngine()
    translate.register_engine("dictionary", real_dictionary)
    translate.set_default_engine("llm")
    response = client.post("/api/translate", headers=account, json={
        "text": "Mboló", "source_language": "bas", "engine_type": "llm",
    })
    assert response.status_code == 200
    result = response.json()
    assert result["translated_text"] == "salut"
    assert result["engine"] == "dictionary"
    history = db.get(TranslationHistory, result["history_id"])
    assert history.source_language == "bas"

    submitted = _submit(client, history.id, account, corrected_text=" bonjour ")
    assert submitted.json()["status"] == "pending_review"
    contribution = db.query(Contribution).one()
    assert (contribution.source_language, contribution.source_text, contribution.bassa_text) == (
        "fr", "bonjour", "Mboló",
    )


def test_correction_preserves_tones_and_cannot_be_empty(client, db):
    account = _session(db, "contributeur")
    db.add(CorpusPair(source_language="fr", source_text="exemple", bassa_text="nyo", is_verified=True))
    db.commit()
    history_id = client.post("/api/translate", json={"text": "exemple"}, headers=account).json()["history_id"]
    assert _submit(client, history_id, account, corrected_text="   ").status_code == 422
    assert _submit(client, history_id, account, corrected_text="nyó").json()["status"] == "pending_review"
    assert db.query(Contribution).one().bassa_text == "nyó"
