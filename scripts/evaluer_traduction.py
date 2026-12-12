"""Exécute un banc d'essai FR ↔ bàsàa sur un API local et/ou un MADLAD local."""
import argparse
import csv
import json
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_pairs(path, *, pilote_interne=False):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("Le banc d'essai doit contenir des paires validées.")
    ids = set()
    seen_pairs = set()
    for index, row in enumerate(rows, start=2):
        keys = ("id", "fr", "bas", "domaine", "provenance", "droits_confirmes", "valide")
        if any(not (row.get(key) or "").strip() for key in keys):
            raise ValueError(f"Ligne {index} : champ obligatoire manquant.")
        rights = row["droits_confirmes"].strip().lower()
        if row["valide"].strip().lower() != "oui" or not (rights == "oui" or (pilote_interne and rights == "interne")):
            raise ValueError(f"Ligne {index} : droits et validation doivent être confirmés.")
        pair = tuple(" ".join(row[key].casefold().split()) for key in ("fr", "bas"))
        identifier = row["id"].strip()
        if identifier in ids or pair in seen_pairs:
            raise ValueError(f"Ligne {index} : identifiant ou paire en double.")
        ids.add(identifier)
        seen_pairs.add(pair)
    return rows


def local_api(url, engine_type="dictionary"):
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1", "localhost"}
            or parsed.path not in {"", "/"} or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("L'API doit être un serveur HTTP local de test, sans chemin.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    endpoint = url.rstrip("/") + "/api/translate"
    if engine_type == "llm":
        with opener.open(endpoint + "/engines", timeout=10) as response:
            engines = json.load(response)["available"]
        if "llm" not in engines:
            raise ValueError("Le moteur LLM doit être disponible sur l'API locale d'évaluation.")

    def translate(text, source, _target):
        request = Request(endpoint, data=json.dumps(
            {"text": text, "source_language": source, "engine_type": engine_type}
        ).encode(), headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=40) as response:
            result = json.load(response)
        if engine_type == "llm" and result["engine"] == "reviewed-memory":
            raise ValueError("Une référence de test est déjà dans la mémoire guidée : pilote à refaire.")
        return result["translated_text"], result["engine"], result["warnings"]
    return translate


def local_dictionary(database):
    # Le banc ne passe pas par le journal d'historique de l'API.
    from sqlalchemy import create_engine, URL
    from sqlalchemy.orm import Session
    import backend.models  # charge les relations du dictionnaire
    from backend.engine.dictionary_engine import DictionaryEngine

    path = database.resolve(strict=True)
    if not path.is_file():
        raise ValueError("Indiquez le fichier SQLite de test.")
    url = URL.create("sqlite", database=f"file:{path}", query={"mode": "ro", "uri": "true"})
    storage = create_engine(url)
    try:
        with Session(storage) as session:
            model = DictionaryEngine(session)
    finally:
        storage.dispose()

    def translate(text, source, _target):
        result = model.translate(text, source)
        return result.translated_text, result.engine, result.warnings
    return translate


def local_madlad(folder):
    if not folder.is_dir():
        raise ValueError("Indiquez un dossier de modèle MADLAD local.")
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True)
    for target in ("fr", "bas"):
        tag = f"<2{target}>"
        if tag not in tokenizer.get_vocab():
            raise ValueError(f"Ce modèle ne contient pas le marqueur {tag}.")
    model = AutoModelForSeq2SeqLM.from_pretrained(
        folder, local_files_only=True, use_safetensors=True,
    ).eval()

    def translate(text, _source, target):
        inputs = tokenizer(f"<2{target}> {text}", return_tensors="pt")
        if inputs["input_ids"].shape[-1] > 512:
            raise ValueError("Exemple trop long (512 tokens maximum pour ce protocole).")
        with torch.inference_mode():
            result = model.generate(**inputs, max_new_tokens=256, num_beams=4)
        return tokenizer.decode(result[0], skip_special_tokens=True), "madlad-local", []
    return translate


def local_madlad_ct2(folder, threads=4):
    """MADLAD quantifié, chargé exclusivement depuis un dossier local."""
    if not folder.is_dir() or threads < 1:
        raise ValueError("Indiquez un dossier CTranslate2 local et un nombre de threads positif.")
    import ctranslate2
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    for tag in ("<2fr>", "<2bas>"):
        if tokenizer.token_to_id(tag) is None:
            raise ValueError(f"Ce tokenizer ne contient pas {tag}.")
    model = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8", intra_threads=threads)

    def translate(text, _source, target):
        encoded = tokenizer.encode(f"<2{target}> {text}")
        if len(encoded.tokens) > 512:
            raise ValueError("Exemple trop long (512 tokens maximum pour ce protocole).")
        output = model.translate_batch(
            [encoded.tokens], beam_size=4, max_decoding_length=256,
        )[0].hypotheses[0]
        ids = [tokenizer.token_to_id(token) for token in output]
        if any(i is None for i in ids):
            raise ValueError("Le vocabulaire CTranslate2 et le tokenizer ne correspondent pas.")
        return tokenizer.decode(ids, skip_special_tokens=True), "madlad-ct2-int8", []
    return translate


def require_provider_rights(rows, *, pilote_interne):
    if pilote_interne or any((row.get("partage_fournisseur") or "").strip().lower() != "oui" for row in rows):
        raise ValueError(
            "Comparaison LLM refusée : corpus indépendant et autorisation explicite de transfert "
            "au fournisseur requis pour chaque paire (colonne partage_fournisseur)."
        )


def evaluate(rows, engines, *, forward_only=()):
    for row in rows:
        for source, target in (("fr", "bas"), ("bas", "fr")):
            for name, translate in engines.items():
                if name in forward_only and source != "fr":
                    continue
                start = time.perf_counter()
                output, engine, warnings = translate(row[source].strip(), source, target)
                yield {
                    "id": row["id"], "direction": f"{source}→{target}",
                    "domaine": row["domaine"], "candidat": name, "moteur": engine,
                    "source": row[source], "reference": row[target], "sortie": output,
                    "alertes": warnings, "latence_ms": round((time.perf_counter() - start) * 1000, 2),
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paires", type=Path)
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--api-locale")
    baseline.add_argument("--dictionnaire-sqlite", type=Path)
    parser.add_argument("--madlad-local", type=Path)
    parser.add_argument("--madlad-ct2", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--api-llm-temoin", help="API locale expérimentale sans fichier de guidance.")
    parser.add_argument("--api-llm-guide", help="API locale expérimentale avec guidance autorisée.")
    parser.add_argument("--pilote-interne", action="store_true",
                        help="Jeu du projet réservé à un diagnostic interne, sans redistribution.")
    parser.add_argument("--sortie", type=Path, required=True)
    args = parser.parse_args()
    try:
        rows = read_pairs(args.paires, pilote_interne=args.pilote_interne)
        experiments = {name: url for name, url in {
            "llm-temoin": args.api_llm_temoin, "llm-guide": args.api_llm_guide,
        }.items() if url}
        if experiments:
            require_provider_rights(rows, pilote_interne=args.pilote_interne)
            if len(set(experiments.values())) != len(experiments):
                raise ValueError("Les modes guidé et témoin exigent deux instances distinctes.")
        engines = {}
        if args.api_locale:
            engines["reference-dictionnaire"] = local_api(args.api_locale)
        if args.dictionnaire_sqlite:
            engines["reference-dictionnaire"] = local_dictionary(args.dictionnaire_sqlite)
        if args.madlad_local:
            engines["madlad"] = local_madlad(args.madlad_local)
        if args.madlad_ct2:
            engines["madlad-ct2"] = local_madlad_ct2(args.madlad_ct2, threads=args.threads)
        engines.update({name: local_api(url, engine_type="llm") for name, url in experiments.items()})
        if not engines:
            parser.error("Indiquez au moins un moteur local.")
        counts = Counter()
        with args.sortie.open("x", encoding="utf-8") as stream:
            for result in evaluate(rows, engines, forward_only=experiments):
                stream.write(json.dumps(result, ensure_ascii=False) + "\n")
                counts[(result["candidat"], result["direction"])] += 1
        for (name, direction), size in counts.items():
            print(f"{name}, {direction} : {size} sorties à évaluer")
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
