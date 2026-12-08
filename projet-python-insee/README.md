# Quels facteurs caractérisent les territoires économiquement dynamiques ?

Projet de Master 2 Économie numérique (Université de Montpellier, 2026), réalisé par **Catalina Turcan et Melisa Botero**.

## En bref
- **Périmètre :** 5 421 communes françaises de 2 000 habitants et plus
- **Données :** base Sirene, Insee (population, Filosofi, recensement, grille de densité, Code officiel géographique), Urssaf, API Géo
- **Outils :** Python (pandas, numpy, matplotlib, requests, pyarrow)
- **Méthodes :** nettoyage et jointure de 8 sources, indicateurs pour 1 000 habitants, corrélations de Spearman, médianes par taille et type de commune, indice de diversité (Herfindahl-Hirschman), cartes

## Contenu
- `projet_complet.py` : le script complet, organisé en 10 étapes
- [Rapport complet (PDF)](../Projet_Python_Insee_Dynamisme_Territorial.pdf)

## Organisation du script
1. Exploration des données brutes
2. Établissements actifs par commune (Sirene) : nettoyage des codes commune, doublons, statut
3. Population et revenu (Insee)
4. Construction de la base communale et des indicateurs
5. Les 3 questions du sujet
6. Enrichissement : grille de densité et Urssaf
7. Enrichissement par API (API Géo), avec cache, journal des appels et gestion des erreurs
8. Créations d'établissements en 2025
9. Comparaison des profils de territoires
10. Nos 5 questions supplémentaires

## Relancer le projet
1. Installer les bibliothèques : `python -m pip install pandas numpy matplotlib requests pyarrow openpyxl scipy`
2. Télécharger les données dans un dossier `data/raw` placé à côté du script (les fichiers les plus lourds sont disponibles sur [data.gouv.fr](https://www.data.gouv.fr) et [insee.fr](https://www.insee.fr) ; les liens exacts sont en tête du script)
3. Lancer : `python projet_complet.py > sortie.txt`

Les tableaux et graphiques sont enregistrés dans le dossier `outputs/`.
