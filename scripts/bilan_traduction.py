"""Bilan technique agrégé d'un JSONL produit par evaluer_traduction.py."""
import argparse
import json
import math
import unicodedata
from collections import defaultdict
from pathlib import Path
from statistics import median


def _normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def summarize(rows):
    from sacrebleu.metrics import CHRF

    groups = defaultdict(list)
    for row in rows:
        groups[(row["candidat"], row["direction"])].append(row)
    if not groups:
        raise ValueError("Le fichier de résultats est vide.")
    ids_by_direction = {}
    metric = CHRF(word_order=2)
    report = []
    for (candidate, direction), group in sorted(groups.items()):
        ids = {r["id"] for r in group}
        if len(ids) != len(group):
            raise ValueError(f"Identifiants dupliqués : {candidate}, {direction}.")
        references = {r["id"]: (r["source"], r["reference"]) for r in group}
        previous = ids_by_direction.setdefault(direction, references)
        if previous != references:
            raise ValueError(f"Sources ou références différentes entre candidats pour {direction}.")
        outputs = [r["sortie"] for r in group]
        latencies = sorted(r["latence_ms"] for r in group)
        report.append({
            "candidat": candidate, "direction": direction, "n": len(group),
            "chrF++": round(metric.corpus_score(outputs, [[r["reference"] for r in group]]).score, 2),
            "copies_source": sum(_normalized(r["sortie"]) == _normalized(r["source"]) for r in group),
            "sorties_vides": sum(not output.strip() for output in outputs),
            "replis_dictionnaire": sum(
                r.get("moteur") == "dictionary" for r in group
            ) if candidate.startswith("llm-") else None,
            "abstentions_explicites": sum(r.get("moteur") == "translation-unavailable" for r in group),
            "latence_p50_ms": round(median(latencies), 1),
            "latence_p95_ms": round(latencies[math.ceil(len(group) * .95) - 1], 1),
        })
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resultats", type=Path)
    args = parser.parse_args()
    with args.resultats.open(encoding="utf-8") as source:
        rows = [json.loads(line) for line in source if line.strip()]
    print(json.dumps(summarize(rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
