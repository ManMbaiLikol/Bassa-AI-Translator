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
