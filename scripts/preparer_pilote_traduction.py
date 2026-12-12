"""Crée un pilote interne et une base SQLite de test, jamais la base de production."""
import argparse
import csv
import json
from pathlib import Path
import random
import re
import unicodedata

from sqlalchemy import create_engine, insert, URL
from sqlalchemy.orm import Session

import backend.models  # enregistre les tables
from backend.database import Base
from backend.models.corpus import CorpusPair
from backend.models.dictionary import DictionaryEntry
from backend.seed_all import seed_base_dictionary, seed_expanded, seed_grammar_rules, seed_webonary
from scripts.seed_native_expressions import EXPRESSIONS

SEEDS = Path(__file__).resolve().parents[1] / "backend" / "seed"


def dedup_key(text):
    chars = (c for c in unicodedata.normalize("NFD", text.casefold())
             if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"[^\W_]+", "".join(chars)))


def category(text, bassa):
    if "?" in bassa or text.startswith(("qui ", "ou ", "quand ", "comment ", "pourquoi ", "as-tu ")):
        return "question"
    if any(f" {x} " in f" {text} " for x in ("pas", "rien", "jamais", "plus", "aucun")):
        return "negation"
    return "quotidien"


def select_pairs(expressions, seed=237, per_domain=16):
    domains = {}
    seen_fr, seen_bas = set(), set()
    for fr, bas in expressions:
        fr_key, bas_key = dedup_key(fr), dedup_key(bas)
        if len(fr_key.split()) < 4 or not bas_key or fr_key in seen_fr or bas_key in seen_bas:
            continue
        domains.setdefault(category(fr_key, bas), []).append((fr, bas))
        seen_fr.add(fr_key)
        seen_bas.add(bas_key)
    rng = random.Random(seed)
    return [(domain, fr, bas) for domain, pairs in sorted(domains.items())
            for fr, bas in rng.sample(pairs, min(per_domain, len(pairs)))]


def make_pilot(folder):
    # Ne pas écraser une base ou un jeu d'essai existant.
    folder.mkdir(parents=True, exist_ok=False)
    pairs = select_pairs(EXPRESSIONS)
    fr_excluded = {dedup_key(fr) for _, fr, _ in pairs}
    bas_excluded = {dedup_key(bas) for _, _, bas in pairs}

    def held_out(fr, bas):
        return dedup_key(fr) in fr_excluded or dedup_key(bas) in bas_excluded

    with (folder / "pilote.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "fr", "bas", "domaine", "provenance", "droits_confirmes", "valide"])
        for i, (domain, fr, bas) in enumerate(pairs, 1):
            # Les références sont signalées comme relues dans la source du projet.
            # Ce fichier est limité au diagnostic interne et n'est pas redistribué.
            writer.writerow([f"pilote-{i:03d}", fr, bas, domain,
                             "Expressions du dépôt (scripts/seed_native_expressions.py), pilote interne",
                             "interne", "oui"])
    engine = create_engine(URL.create("sqlite", database=str(folder / "test.sqlite")))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        existing = set()
        for seed in (seed_base_dictionary, seed_webonary, seed_expanded):
            seed(db, existing)
        seed_grammar_rules(db)
        for fr, bas in EXPRESSIONS:
            if not held_out(fr, bas):
                db.add(DictionaryEntry(source_language="fr", source_word=fr, bassa_word=bas,
                                       is_verified=True, notes="Expressions relues du dépôt"))
        candidates = db.query(DictionaryEntry).filter_by(source_language="fr")
        for entry in candidates:
            if held_out(entry.source_word, entry.bassa_word):
                db.delete(entry)
        for path in sorted(SEEDS.glob("*corpus.json")):
            rows = json.loads(path.read_text(encoding="utf-8"))
            eligible = [r for r in rows if not held_out(r["source_text"], r["bassa_text"])]
            if eligible:
                db.execute(insert(CorpusPair), eligible)
        db.commit()

    print(f"{len(pairs)} paires réservées ; base SQLite de test créée.")
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier_neuf", type=Path)
    args = parser.parse_args()
    make_pilot(args.dossier_neuf.resolve())


if __name__ == "__main__":
    main()
