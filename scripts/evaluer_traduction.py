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


def read_pairs(path):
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
        if any(row[key].strip().lower() != "oui" for key in ("droits_confirmes", "valide")):
            raise ValueError(f"Ligne {index} : droits et validation doivent être confirmés.")
        pair = tuple(" ".join(row[key].casefold().split()) for key in ("fr", "bas"))
        identifier = row["id"].strip()
        if identifier in ids or pair in seen_pairs:
            raise ValueError(f"Ligne {index} : identifiant ou paire en double.")
        ids.add(identifier)
        seen_pairs.add(pair)
    return rows


def local_api(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1", "localhost"}
            or parsed.path not in {"", "/"} or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("L'API doit être un serveur HTTP local de test, sans chemin.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    endpoint = url.rstrip("/") + "/api/translate"

    def translate(text, source, _target):
        request = Request(endpoint, data=json.dumps(
            {"text": text, "source_language": source, "engine_type": "dictionary"}
        ).encode(), headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=40) as response:
            result = json.load(response)
        return result["translated_text"], result["engine"], result["warnings"]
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


def evaluate(rows, engines):
    for row in rows:
        for source, target in (("fr", "bas"), ("bas", "fr")):
            for name, translate in engines.items():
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
    parser.add_argument("--api-locale")
    parser.add_argument("--madlad-local", type=Path)
    parser.add_argument("--sortie", type=Path, required=True)
    args = parser.parse_args()
    try:
        rows = read_pairs(args.paires)
        engines = {}
        if args.api_locale:
            engines["reference-dictionnaire"] = local_api(args.api_locale)
        if args.madlad_local:
            engines["madlad"] = local_madlad(args.madlad_local)
        if not engines:
            parser.error("Indiquez au moins un moteur local.")
        counts = Counter()
        with args.sortie.open("x", encoding="utf-8") as stream:
            for result in evaluate(rows, engines):
                stream.write(json.dumps(result, ensure_ascii=False) + "\n")
                counts[(result["candidat"], result["direction"])] += 1
        for (name, direction), size in counts.items():
            print(f"{name}, {direction} : {size} sorties à évaluer")
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
