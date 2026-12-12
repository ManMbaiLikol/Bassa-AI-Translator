# Refonte de BassaAI Translator

## Premier lot : fiabiliser le traducteur et les contributions

- Pour le sens bàsàa → français, utiliser le dictionnaire et la recherche dans
  le corpus existants. Les autres moteurs ne sont pas validés pour ce sens.
- Relier une traduction effectuée après connexion à son auteur. Le traducteur
  reste utilisable sans compte ; la contribution exige une connexion.
- Une confirmation ou une correction issue du traducteur devient une
  proposition. Un relecteur décide de son intégration. Les tons et les lettres
  spécifiques restent présents dans les textes proposés et publiés.
- Conserver dans le corpus le sens français/anglais → bàsàa, y compris
  lorsqu'une proposition vient d'une traduction dans le sens inverse.
- Aucune migration, modification d'entrées existantes ou mise en production
  ne fait partie de ce lot.

## Prochain lot : tester la qualité avant de changer de modèle

1. Constituer avec des locuteurs un jeu de validation distinct du corpus
   d'entraînement : phrases du quotidien, variantes tonales, expressions
   idiomatiques et exemples dans les deux sens. Documenter source, droits
   d'usage et statut de relecture ; ne pas publier les apports privés.
2. Mesurer séparément le sens correct, la naturalité, la fidélité des tons et
   les cas où le système devrait signaler son incertitude. Comparer les moteurs
   sur le même jeu, par sens de traduction, avant de choisir le mode automatique.
3. Inventorier les sources du corpus historique et prévoir une évaluation ciblée
   des entrées importées et non relues. N'ajouter au futur jeu de référence que
   des exemples autorisés et validés ; ne pas traiter une ancienne importation
   ou une sortie d'IA comme une validation humaine.
4. Tester la validation et les parcours mobiles sur un environnement de
   préproduction. Prévoir un retour arrière avant tout déploiement Railway.

### Banc d'essai

Le [protocole et le gabarit des paires](../evaluation/README.md) sont prêts.
Le lanceur compare les sorties du dictionnaire sur une base isolée et celles
d'un checkpoint MADLAD local, sans appel à un service externe. Il ne remplace
pas la validation par les locuteurs et ne contient pas de paires de référence
encore non validées.

### Régression Railway : apostrophes et historique

- Le dictionnaire reconnaît les apostrophes droite, courbe et modificative à la recherche, sans changer le texte saisi dans l’historique ni retirer les accents.
- Le code `bas` nécessite trois caractères. La migration `0004_history_bas_language` élargit uniquement `translation_history.source_language`, sans réécrire les valeurs existantes. Le mode MySQL génère un `ALTER TABLE` direct.
- Vérifier en préproduction avec une base MySQL isolée, puis tester « J’ai faim », « Voici ma femme » et « Djal I Gwé me » dans l’autre sens. Le résultat mot à mot pour « Voici ma femme » reste non validé. En cas de retour arrière applicatif, conserver la colonne élargie : le downgrade refuse de tronquer des codes déjà enregistrés.
