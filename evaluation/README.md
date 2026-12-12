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
