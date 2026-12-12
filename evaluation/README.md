# Banc d'essai français ↔ bàsàa

Le fichier CSV est un gabarit vide : il ne contient aucune traduction présentée
comme validée. Le premier objectif est d'obtenir 200 paires hors entraînement,
avec formulations naturelles, nuances tonales, négations, nombres, dates,
expressions idiomatiques et cas d'ambiguïté. Attribuer un identifiant à chaque
paire et conserver les variantes orthographiques. Renseigner la provenance
(sans données personnelles), les droits d'évaluation et la validation par les
locuteurs. Ne pas inscrire « oui » avant vérification. Conserver séparément les
autorisations d'entraînement et de redistribution. Écarter les doublons avec
le corpus d'entraînement et séparer par document, source ou famille de phrases.

## Produire des sorties comparables

Lancer l'API sur une base **de test**, non sur celle de production : l'endpoint
du traducteur enregistre un historique. L'option API force le dictionnaire
comme référence. Le modèle MADLAD s'exécute séparément à partir d'un checkpoint
local au format safetensors, avec PyTorch et Transformers déjà installés ;
le script ne télécharge pas de poids.

```sh
python scripts/evaluer_traduction.py evaluation/paires-validees.csv \
  --api-locale http://127.0.0.1:8000 \
  --madlad-local /chemin/madlad400-3b-mt \
  --sortie sorties.jsonl
```

On peut utiliser une seule option moteur pour tester la chaîne. Le JSONL
contient textes, références, alertes et latence : le conserver hors du dépôt
si les droits n'autorisent pas la redistribution. La latence inclut l'appel
HTTP du dictionnaire, mais pas le chargement des poids ; comparer en conditions
identiques, après chauffe, sur un même matériel (p50 et p95).

## Noter la qualité avant de choisir un modèle

Mélanger les sorties, masquer moteur et latence et faire noter les deux sens
séparément par deux locuteurs. Pour chaque sortie : sens (0–2), naturel (0–2),
graphie/tons (0–2) et erreurs critiques (oui/non : négation, nombre, nom,
omission ou ajout de sens). Un troisième avis tranche si besoin. Noter une
abstention à part plutôt que de la compter comme bonne traduction. Les scores
automatiques, par exemple chrF++, ne remplacent pas cette relecture.

## Pilote interne et inférence CPU

Le pilote sélectionne un sous-ensemble reproductible des expressions signalées
comme relues dans le dépôt (graines de questions, négations et phrases du
quotidien). Le préparateur retire des données de référence du dictionnaire les
entrées qui recoupent la phrase française **ou** bàsàa après normalisation.
Les références du pilote et les sorties ne sont pas publiées ; elles ne
constituent ni un corpus indépendant ni un accord de redistribution. Une
proximité entre phrases est encore possible. La présence de références dans le
préentraînement d'un modèle externe n'est pas vérifiable.

```sh
python -m pip install -r requirements-railway.txt -r requirements-evaluation.txt
python -m scripts.preparer_pilote_traduction /tmp/bassa-pilote
python -m scripts.evaluer_traduction /tmp/bassa-pilote/pilote.csv \
  --pilote-interne --dictionnaire-sqlite /tmp/bassa-pilote/test.sqlite \
  --madlad-ct2 /chemin/madlad-ct2 --sortie /tmp/bassa-pilote/resultats.jsonl
python -m scripts.bilan_traduction /tmp/bassa-pilote/resultats.jsonl
```

Le pilote peut être reproduit avec le [checkpoint MADLAD converti par Nextcloud
AI](https://huggingface.co/Nextcloud-AI/madlad400-3b-mt-ct2-int8/tree/aa32bbdeba7880eff2096ec044cb155a340a9400),
révision `aa32bbdeba7880eff2096ec044cb155a340a9400`. Le dossier local doit
contenir `model.bin`, `config.json`, `shared_vocabulary.json` et
`tokenizer.json` de cette révision. L'inférence est locale, en int8 sur CPU,
avec recherche de faisceau de taille 4. Ces dépendances ne sont pas ajoutées
au conteneur Railway. Le dictionnaire charge une base SQLite en lecture seule
et l'évaluation ne modifie aucun historique.

[BOUQuET](https://huggingface.co/datasets/facebook/bouquet) peut fournir un
second test externe. Les fichiers de test Basaa↔français nécessitent un accès
autorisé au dépôt Hugging Face ; ne pas les remplacer par un miroir ni les
utiliser pour entraîner un candidat comparé sur ce même jeu.

## Comparaison suivante : génération avec ou sans exemples

Le [protocole du guidage LLM](guidage-llm.md) précise la préparation du fichier
d'exemples privés, les autorisations de transfert, et les deux conditions à
comparer. Le pilote MADLAD int8 reste documenté dans [son rapport](pilote-2026-12-12.md).
