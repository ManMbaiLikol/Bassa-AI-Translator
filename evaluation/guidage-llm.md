# Génération guidée : essai contrôlé, pas un changement de moteur

Le prototype porte sur le français (et l’anglais) vers le bàsàa. Dans le sens
bàsàa → français le comportement du dictionnaire est inchangé.

## Créer une mémoire privée

Définir `LLM_GUIDANCE_FILE` sur un fichier JSONL distinct du corpus général.
Chaque ligne doit renseigner `source_language` (`fr` ou `en`), `source_text`,
`bassa_text`, `provenance`, `human_reviewed` et `approved_for_provider`.
La relecture doit être effective : un import marqué « vérifié » n’est pas, à
lui seul, une preuve. Ne pas versionner le fichier s’il contient des textes
privés ou dont la redistribution n’est pas autorisée.

- Les correspondances exactes et non ambiguës sont réutilisées localement,
  sans aucun appel au fournisseur.
- Seules les lignes explicitement autorisées pour le fournisseur peuvent
  servir d’exemples. Jusqu’à quatre exemples proches, dans la bonne langue
  et avec une polarité compatible, sont joints au texte. Aucun exemple
  arbitraire du corpus général, aucune note de provenance et aucun retour
  utilisateur non exportable ne sont transmis.
- Une réponse vide, tronquée, une copie ou des nombres modifiés déclenchent
  le dictionnaire de secours, ou une abstention visible. Ce filtre ne
  certifie ni la langue, ni les tons, ni le sens.
- Si le fichier manque ou est invalide, aucun exemple n’est transmis.
  Les requêtes en mode Claude continuent cependant d’envoyer le texte
  demandé au fournisseur configuré. Aucun appel externe n’est fait si
  le service n’est pas configuré ou si la mémoire suffit.

## Comparer avant d’activer

Sur deux instances locales isolées et **seulement** avec les droits nécessaires :
même modèle et mêmes paramètres, une instance sans fichier de guidance et
l’autre avec un fichier autorisé. Les références du test ne doivent jamais
apparaître dans la mémoire, même sous une variante proche. Préparer un CSV
indépendant où chaque ligne porte `partage_fournisseur=oui` après autorisation.
Ne pas réutiliser le pilote interne. Les deux URL doivent être des adresses
locales distinctes ; c’est l’instance locale qui appelle le fournisseur.

```sh
python -m scripts.evaluer_traduction /chemin/prive/paires.csv \
  --api-llm-temoin http://127.0.0.1:8001 \
  --api-llm-guide http://127.0.0.1:8002 \
  --sortie /chemin/prive/comparatif.jsonl
python -m scripts.bilan_traduction /chemin/prive/comparatif.jsonl
```

Ne pas lancer ce test avec des textes confidentiels sans autorisation
appropriée. Comparer les deux conditions à l’aveugle avec des locuteurs,
en comptant les replis et les abstentions séparément. Les deux conditions ne
sont testées qu’en français → bàsàa.
