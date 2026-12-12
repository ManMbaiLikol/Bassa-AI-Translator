import csv

import pytest

from scripts.evaluer_traduction import evaluate, local_api, read_pairs


def _csv(tmp_path, rows):
    path = tmp_path / "pairs.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _fixture(**extra):
    return dict(id="test-1", fr="exemple témoin", bas="échantillon témoin",
                domaine="technique", provenance="fixture synthétique", droits_confirmes="oui",
                valide="oui") | extra


def test_runner_keeps_directions_separate(tmp_path):
    rows = read_pairs(_csv(tmp_path, [_fixture()]))
    outputs = list(evaluate(rows, {"témoin": lambda t, s, d: (f"{d}:{t}", "mock", [])}))
    assert [r["direction"] for r in outputs] == ["fr→bas", "bas→fr"]
    assert outputs[0]["sortie"].startswith("bas:")
    assert outputs[1]["reference"] == "exemple témoin"


def test_runner_rejects_non_validated_rows_and_duplicates(tmp_path):
    with pytest.raises(ValueError, match="droits et validation"):
        read_pairs(_csv(tmp_path, [_fixture(valide="non")]))
    with pytest.raises(ValueError, match="en double"):
        read_pairs(_csv(tmp_path, [_fixture(), _fixture(id="test-2")]))


def test_runner_refuses_the_production_url():
    with pytest.raises(ValueError, match="serveur HTTP local"):
        local_api("https://bassa-ai-translator-production.up.railway.app")


def test_internal_pilot_requires_explicit_switch(tmp_path):
    internal = _csv(tmp_path, [_fixture(droits_confirmes="interne")])
    with pytest.raises(ValueError, match="droits et validation"):
        read_pairs(internal)
    assert len(read_pairs(internal, pilote_interne=True)) == 1


def test_bilan_rejects_mismatched_references():
    pytest.importorskip("sacrebleu")
    from scripts.bilan_traduction import summarize

    base = dict(id="1", direction="fr→bas", candidat="A", source="bonjour",
                reference="témoin", sortie="témoin", latence_ms=5)
    results = summarize([base, dict(base, candidat="B", sortie="bonjour", latence_ms=20)])
    assert results[0]["chrF++"] == 100
    assert results[1]["copies_source"] == 1
    with pytest.raises(ValueError, match="références différentes"):
        summarize([base, dict(base, candidat="B", reference="autre")])


def test_pilot_selection_is_deterministic_and_removes_variants():
    from scripts.preparer_pilote_traduction import select_pairs

    rows = [
        ("où vas-tu ce matin", "phrase témoin A?"),
        ("ou vas tu ce matin", "duplication"),
        ("je ne sais pas", "phrase témoin B"),
        ("je viens demain matin", "phrase témoin C"),
    ]
    selected = select_pairs(rows)
    assert selected == select_pairs(rows)
    assert {item[0] for item in selected} == {"question", "negation", "quotidien"}
    assert len(selected) == 3


def test_local_sqlite_baseline_loads_only_reader_data(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from backend.database import Base
    from backend.models.dictionary import DictionaryEntry
    from scripts.evaluer_traduction import local_dictionary

    path = tmp_path / "banc.sqlite"
    storage = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(storage)
    with Session(storage) as db:
        db.add(DictionaryEntry(source_language="fr", source_word="témoin", bassa_word="exemple"))
        db.commit()
    storage.dispose()
    before = path.read_bytes()
    run = local_dictionary(path)
    assert run("témoin", "fr", "bas")[0] == "exemple"
    assert run("exemple", "bas", "fr")[0] == "témoin"
    assert path.read_bytes() == before


def test_guided_comparison_requires_provider_permission_and_is_forward_only():
    from scripts.evaluer_traduction import require_provider_rights

    row = _fixture(partage_fournisseur="non")
    with pytest.raises(ValueError, match="autorisation explicite"):
        require_provider_rights([row], pilote_interne=False)
    row["partage_fournisseur"] = "oui"
    with pytest.raises(ValueError, match="autorisation explicite"):
        require_provider_rights([row], pilote_interne=True)
    require_provider_rights([row], pilote_interne=False)
    results = list(evaluate([row], {"llm-guide": lambda t, s, d: ("test", "llm-claude", [])},
                            forward_only={"llm-guide"}))
    assert [r["direction"] for r in results] == ["fr→bas"]
