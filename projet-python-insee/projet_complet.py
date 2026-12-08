# PROJET PYTHON - GROUPE 1 : ENTREPRISES, EMPLOI ET DYNAMISME ECONOMIQUE
# Problematique : quels facteurs caracterisent les territoires economiquement dynamiques ?
# Avant de lancer le script, il faut faire : cd + <dossier_du_projet> pour se placer dans le bon dossier.
# Avant le premier lancement, installer les bibliotheques dans le terminal (une seule fois) :
#     python -m pip install pandas numpy matplotlib requests pyarrow openpyxl scipy
# Pour le lancer, depuis le dossier du projet qui contient le dossier data/raw dans le terminal il faut ecrire dans le terminal:
#     python projet_complet.py > sortie.txt
# Bibliotheques : pandas, numpy, matplotlib, requests, pyarrow (pour la lecture du fichier parquet), openpyxl (pour les fichiers Excel), scipy (pour les correlations de Spearman).
# FICHIERS DE DONNEES TROP LOURDS POUR LE ZIP (a telecharger et a placer dans data/raw) :
#   - Sirene, stock des etablissements (StockEtablissement.parquet, 2,1 Go) :
#     https://www.data.gouv.fr/datasets/base-sirene-des-entreprises-et-de-leurs-etablissements-siren-siret
#   - Urssaf, etablissements et effectifs salaries par commune x APE (etablissements-et-effectifs-salaries-au-niveau-commune-x-ape-last.csv, 527 Mo) :
#     https://www.data.gouv.fr/datasets/nombre-detablissements-employeurs-et-effectifs-salaries-du-secteur-prive-par-commune-x-ape-au-31-12-depuis-2006
#   - Insee, emploi et population active 2023 (base_cc_emploi_pop_active_2023_xlsx.xlsx, 79 Mo en format ZIP) :
#     https://www.insee.fr/fr/statistiques/9002680
# Les autres fichiers sont deja dans data/raw

# ORGANISATION DU SCRIPT
#   ETAPE 1  - Exploration des donnees brutes
#   ETAPE 2  - Etablissements actifs par commune (Sirene) : nettoyage des codes commune, doublons, statut
#   ETAPE 3  - Population et revenu (Insee)
#   ETAPE 4  - Construction de la base communale et des indicateurs
#   ETAPE 5  - Les 3 questions du sujet du professeur
#   ETAPE 6  - Enrichissement : grille de densite et Urssaf
#   ETAPE 7  - Enrichissement par API : API Geo
#   ETAPE 8  - Creations d'etablissements en 2025
#   ETAPE 9  - Comparaison des profils de territoires, revenu median vs dynamisme, densite sectorielle
#   ETAPE 10 - Nos 5 questions supplementaires
#
# QUESTIONS DU SUJET DU PROFESSEUR (ETAPE 5)
#   Question : Les communes les plus peuplees sont-elles aussi les plus dynamiques ?
#   Question : Existe-t-il une relation entre revenu median et densite d'entreprises ?
#   Question : Quels secteurs dominent selon les territoires ?
# NOS QUESTIONS SUPPLEMENTAIRES (ETAPE 10)
#   Question : Quels territoires combinent richesse, emploi et activite entrepreneuriale ?
#   Question : Les communes ayant une forte population possedent-elles une plus grande diversite d'entreprises ?
#   Question : Existe-t-il des communes fortement specialisees dans un seul secteur ?
#   Question : Les communes avec des revenus faibles presentent-elles une concentration plus importante de certains secteurs economiques ?
#   Question : Existe-t-il une relation reciproque entre la densite de population et la densite d'etablissements dans les communes francaises ?
#
# VISUALISATIONS DEMANDEES PAR LE SUJET : Etablissements/1 000 habitants, Chomage vs densite d'etablissements,
# Revenu median vs dynamisme, Structure sectorielle (ETAPES 5 et 9). Les autres graphiques repondent a nos questions.
#
# Dans tout le script : "Question" = une question de recherche ; "Quart" = un quartile (25 %, 50 %, 75 % des communes).

import json  #pour l'API Geo
import os    #pour la gestion des fichiers et dossiers
import time  #pour la pause entre deux appels d'API
import datetime  #pour noter l'heure de chaque appel d'API

import numpy as numpy
import matplotlib.pyplot as plt
import pandas as pd
import requests

# Affichage plus large des tableaux dans la sortie
pd.set_option('display.max_columns', None)  #pour voir toutes les colonnes des tableaux

# Verification : le dossier data/raw doit etre a cote de ce script
print("Dossier de travail :", os.getcwd())
if not os.path.exists("data/raw"):
    print("ERREUR : le dossier data/raw est introuvable ici.")
    print("Ouvrez le terminal dans le dossier qui contient ce script ET le dossier data (commande cd).")
    raise SystemExit

# Creation des dossiers de resultats s'ils n'existent pas
os.makedirs("data/processed", exist_ok=True)
os.makedirs("data/cache/geo_api", exist_ok=True)
os.makedirs("outputs", exist_ok=True)

# FONCTIONS
# La fonction titre affiche un titre bien visible dans la sortie.
def titre(texte):
    print()
    print(texte)

# La fonction regrouper_arrondissements remplace le code d'un arrondissement de Paris, Lyon ou Marseille par le code de sa commune (ex : 75108 -> 75056).
# la variable cog est cree dans l'etape 1, plus bas dans le code, et contient la liste officielle des communes 2026 (COG).
def regrouper_arrondissements(donnees, cog):
    arm = cog[cog['TYPECOM'] == 'ARM']
    correspondance = dict(zip(arm['COM'], arm['COMPARENT']))  # dictionnaire arrondissement -> commune
    donnees['code_commune'] = donnees['code_commune'].replace(correspondance)
    return donnees

# La fonction nettoyer_etablissements regroupe les arrondissements, refait les totaux selon les colonnes "cles", puis garde seulement les communes du COG 2026.
def nettoyer_etablissements(donnees, cles, cog):
    donnees = regrouper_arrondissements(donnees, cog)
    donnees = donnees.groupby(cles, as_index=False, dropna=False)[['nb_etab', 'nb_etab_employeurs']].sum()
    communes = cog[cog['TYPECOM'] == 'COM']
    # Pour chaque ligne : le code commune est-il dans la liste officielle ? (True ou False)
    donnees['code_officiel'] = donnees['code_commune'].isin(communes['COM'])
    # On garde les lignes dont le code N'EST PAS officiel
    codes_a_supprimer = donnees[donnees['code_officiel'] == False]
    # On recupere les numeros de ces lignes et on les supprime
    ind = codes_a_supprimer.index   # on recupere les numeros de lignes a supprimer
    donnees.drop(ind, axis=0, inplace=True)
    # On supprime la colonne de verification avant de retourner le tableau nettoye
    donnees = donnees.drop('code_officiel', axis=1)
    return donnees

# La fonction communes_analysees retourne les communes de l'analyse principale :
def communes_analysees(base):
    # 1. On garde les communes de 2 000 habitants ou plus
    resultat = base[base['commune_2000_plus'] == True]
    # 2. Parmi elles, on retire la commune avec une anomalie d'emploi (Maxey-sur-Vaise, car emplois errones selon INSEE)
    resultat = resultat[resultat['anomalie_emploi'] == False]
    # 3. On fait une copie indépendante de la base
    resultat = resultat.copy()
    return resultat

# La fonction classe_taille retourne la classe de taille d'une commune.
def classe_taille(population):
    if population < 5000:
        return "2-5k"
    elif population < 10000:
        return "5-10k"
    elif population < 20000:
        return "10-20k"
    elif population < 50000:
        return "20-50k"
    elif population < 100000:
        return "50-100k"
    else:
        return "100k+"

# La fonction est_employeur retourne 1 si l'etablissement est employeur ('O' = oui), 0 sinon.
def est_employeur(caractere):
    if caractere == 'O':
        return 1
    else:
        return 0

# Ordre dans lequel on veut voir les classes dans les tableaux et les graphiques (sinon pandas les range par ordre alphabetique : "100k+" avant "2-5k")
ordre_tailles = ["2-5k", "5-10k", "10-20k", "20-50k", "50-100k", "100k+"]
ordre_densite = ["Rural", "Urbain intermédiaire", "Urbain dense"]

# Les 5 grands secteurs du recensement.
# Dictionnaire : morceau du nom de la colonne -> libelle affiche dans les tableaux
# (ex : 'industrie' sert a construire les noms 'emplois_industrie' et 'part_industrie')
secteurs = {'agriculture': 'Agriculture',
            'industrie': 'Industrie',
            'construction': 'Construction',
            'commerce_services': 'Commerce, transports, services',
            'public_sante': 'Admin., enseignement, sante'}

# La fonction secteur_dominant retourne le secteur qui a la plus grande part de l'emploi dans une commune.
def secteur_dominant(ligne):
    meilleur = None      # le meilleur secteur trouve pour l'instant
    part_max = -1        # sa part (on part de -1 pour que le 1er secteur soit toujours plus grand)
    for s in secteurs:
        part = ligne['part_' + s]          # ex : ligne['part_industrie']
        if part > part_max:                # si ce secteur fait mieux que le meilleur actuel
            part_max = part
            meilleur = secteurs[s]         # on garde son libelle
    return meilleur

# La fonction spearman retourne la correlation de Spearman (arrondie a 2 chiffres) entre deux colonnes.
# Elle compare les rangs des communes : elle est peu sensible aux valeurs extremes.
# Valeur entre -1 et 1 : proche de 1 = les deux vont ensemble, proche de -1 = l'un monte quand l'autre baisse.
def spearman(donnees, colonne1, colonne2):
    correlation = donnees[colonne1].corr(donnees[colonne2], method='spearman')
    return round(correlation, 2)

# La fonction parts_sectorielles retourne, pour chaque groupe de communes, la part (en %) de chaque grand secteur dans l'emploi.
def parts_sectorielles(donnees, groupe, ordre):
    # 1. Liste des colonnes a additionner : les 5 secteurs + le total des emplois
    colonnes = []
    for s in secteurs:
        colonnes.append('emplois_' + s)
    colonnes.append('emplois_lt_compl')

    # 2. Somme des emplois par groupe (observed=True : seulement les groupes presents)
    somme = donnees.groupby(groupe, observed=True)[colonnes].sum()

    # 3. Part de chaque secteur = emplois du secteur / total des emplois * 100
    resultat = pd.DataFrame()
    for s in secteurs:
        resultat[secteurs[s]] = somme['emplois_' + s] / somme['emplois_lt_compl'] * 100

    # 4. On range les groupes dans le bon ordre et on arrondit
    resultat = resultat.reindex(ordre)
    resultat = resultat.round(1)
    return resultat

# La fonction enregistrer_graphique enregistre le graphique en cours dans le dossier outputs puis le ferme (remplacer plt.close() par plt.show() pour l'afficher a l'ecran).
def enregistrer_graphique(nom_fichier):
    plt.tight_layout()                                  # evite que les textes soient coupes sur les bords du graphique
    plt.savefig("outputs/" + nom_fichier, dpi=150)      # dpi = qualite de l'image
    plt.close()

# La fonction mettre_en_forme_carte met en forme une carte de France dessinee avec longitude (axe x) et latitude (axe y).
def mettre_en_forme_carte():
    plt.gca().set_aspect(1.45)   # une unite de latitude = 1.45 fois une unite de longitude (pour que la France ne soit pas deformee)
    plt.axis('off')              # enleve les axes et les graduations

# La fonction trouver_colonne retourne le premier nom de colonne qui commence par le texte donne.
def trouver_colonne(colonnes, debut):
    for colonne in colonnes:
        if colonne.startswith(debut):
            return colonne
    return None

# ETAPE 1 - EXPLORATION DES DONNEES BRUTES
# But : regarder les donnees avant de les transformer (taille, colonnes, etablissements actifs ou fermes, types de communes).
titre("ETAPE 1 - Exploration des donnees brutes")

# Liste des colonnes de Sirene : on lit la documentation (le dessin de fichier)
dessin = pd.read_csv("data/raw/stocketablissement-311-dessin-de-fichier.csv", sep=None, engine="python")
print("Colonnes de Sirene :", len(dessin))
print(dessin)

# Repartition des etablissements actifs (A) et fermes (F).
# Sirene est trop gros pour etre charge en entier, donc on va lire une seule colonne, qui est etatAdministratifEtablissement, qui contient justement les valeurs 'A' et 'F'.
# Les autres colonnes ne servent pas pour cette exploration, donc on ne les lit pas (gain de temps et de memoire).
etat = pd.read_parquet("data/raw/StockEtablissement.parquet", columns=['etatAdministratifEtablissement'])
print("Lignes de Sirene :", len(etat))
print(etat['etatAdministratifEtablissement'].value_counts())
del etat   # on supprime ce tableau pour liberer la memoire

# Liste officielle des communes 2026 (COG = Code officiel geographique)
# dtype=str : on garde les codes en texte, sinon "01001" deviendrait 1001
cog = pd.read_csv("data/raw/v_commune_2026.csv", sep=",", dtype=str)
print(cog.shape) #pour connaitre le nombre de lignes et de colonnes du tableau
print(cog.head()) #pour afficher les 5 premieres lignes du tableau
# COM = commune, ARM = arrondissement (Paris, Lyon, Marseille),
# COMD = commune deleguee, COMA = commune associee
print(cog['TYPECOM'].value_counts())  #pour connaitre combien de lignes de chaque type (communes, arrondissements...) sont presentes dans le tableau

# ETAPE 2 - ETABLISSEMENTS ACTIFS PAR COMMUNE (SIRENE)
# But (travail demande n°2 du sujet) : nettoyer les codes commune, les doublons et le statut des etablissements,
# puis compter les etablissements de chaque commune (au total et par secteur).
titre("ETAPE 2 - Etablissements actifs par commune (Sirene)")
# 2.1 Lecture : seulement les colonnes utiles et les etablissements actifs ('A')
colonnes = ['siret', 'codeCommuneEtablissement', 'activitePrincipaleEtablissement',
            'caractereEmployeurEtablissement']
sirene = pd.read_parquet("data/raw/StockEtablissement.parquet", columns=colonnes,
                         filters=[('etatAdministratifEtablissement', '==', 'A')])
print("Etablissements actifs :", len(sirene)) #pour savoir combien d'etablissements actifs sont presents dans le tableau

# 2.2 Nettoyage
# Controle des doublons : chaque SIRET doit apparaitre une seule fois
print("Doublons de SIRET :", sirene['siret'].duplicated().sum())

# Suppression des etablissements sans code commune
ind = sirene[sirene['codeCommuneEtablissement'].isna()].index  # liste des lignes a supprimer
print("Etablissements sans code commune supprimes :", len(ind))  #compte le nombre de lignes a supprimer
sirene.drop(ind, axis=0, inplace=True)

sirene = sirene.rename(columns={'codeCommuneEtablissement': 'code_commune'})

# Division NAF = les 2 premiers caracteres du code d'activite (ex : "47.11D" -> "47")
sirene['division_naf'] = sirene['activitePrincipaleEtablissement'].str[:2]

# Colonne qui vaut 1 pour chaque etablissement : en faisant la somme par commune, on obtient le nombre d'etablissements de la commune
sirene['nb_etab'] = 1

# Colonne qui vaut 1 si l'etablissement est employeur (caractere 'O' = oui, il a des salaries), 0 sinon : en faisant la somme par commune, on obtient le nombre d'etablissements employeurs
sirene['nb_etab_employeurs'] = sirene['caractereEmployeurEtablissement'].apply(est_employeur)

# 2.3 Agregation : une ligne par commune et par secteur
# dropna=False : on garde aussi les etablissements sans code d'activite
groupes = sirene.groupby(['code_commune', 'division_naf'], as_index=False, dropna=False)  #ca permet de regrouper les etablissements par commune et par secteur
etab_secteur = groupes[['nb_etab', 'nb_etab_employeurs']].sum()  #on fait la somme du nombre d'etablissements et du nombre d'etablissements employeurs pour chaque groupe
del sirene   # on libere la memoire

# Puis une ligne par commune (tous secteurs confondus)
groupes = etab_secteur.groupby('code_commune', as_index=False)  #ca permet de regrouper les etablissements par commune
etab_commune = groupes[['nb_etab', 'nb_etab_employeurs']].sum() #puis on fait la somme du nombre d'etablissements et du nombre d'etablissements employeurs pour chaque commune
print("Codes communes dans Sirene :", len(etab_commune))
print("Total etablissements actifs :", etab_commune['nb_etab'].sum())

# 2.4 Controle des codes communes par rapport au COG 2026
# Controle : parmi les codes de Sirene, combien n'existent pas dans le COG ? Combien d'etablissements ca represente ?
controle = etab_commune.copy()   # pour faire une copie et ne pas toucher le vrai tableau etab_commune
controle = regrouper_arrondissements(controle, cog)   # on remplace les arrondissements par le code de leur commune
controle = controle.groupby('code_commune', as_index=False)[['nb_etab', 'nb_etab_employeurs']].sum() # on additionne pour avoir une seule ligne par commune

communes_cog = cog[cog['TYPECOM'] == 'COM']  # on garde seulement les communes du COG
controle['code_officiel'] = controle['code_commune'].isin(communes_cog['COM'])  # ici on verifie pour chaque code de 'controle' s'il est present dans la liste officielle des communes du COG
non_trouves = controle[controle['code_officiel'] == False] # on garde seulement les lignes dont le code n'est pas officiel
part_non_trouves = non_trouves['nb_etab'].sum() / controle['nb_etab'].sum() * 100 # on calcule la part d'etablissements dont le code n'est pas officiel
print("Codes non trouves dans le COG :", len(non_trouves))
print("Part des etablissements concernes (%) :", round(part_non_trouves, 2))
print("Les 20 codes non trouves les plus importants :")
non_trouves = non_trouves.sort_values('nb_etab', ascending=False) # on trie le tableau par nombre d'etablissements decroissant pour voir les codes les plus importants en premier (tri du plus grand au plus petit)
print(non_trouves.head(20))  # on affiche les 20 premiers codes non trouves

# 2.5 Tables propres : arrondissements regroupes, codes hors COG supprimes
etab_commune = nettoyer_etablissements(etab_commune, ['code_commune'], cog)  # en utilisant la fonction qu'on a definie au debut, on regroupe les arrondissements et on supprime les codes hors COG
etab_secteur = nettoyer_etablissements(etab_secteur, ['code_commune', 'division_naf'], cog) # on fait le meme nettoyage pour le tableau etab_secteur qui contient les etablissements par secteur
print("Apres nettoyage : communes", len(etab_commune), "| etablissements", etab_commune['nb_etab'].sum())

print("Controle Paris, Lyon, Marseille :")
grandes_villes = etab_commune[etab_commune['code_commune'].isin(['75056', '69123', '13055'])] # on selectionne les lignes du tableau etab_commune qui correspondent aux codes des grandes villes, ca veut dire Paris, Lyon et Marseille
print(grandes_villes) # on affiche le tableau pour verifier que chaque ville apparait une seule fois, avec la somme de ses arrondissements

etab_secteur.to_csv("data/processed/etab_commune_secteur_propre.csv", sep=";", index=False) # on enregistre le tableau etab_secteur dans un fichier CSV dans le dossier data/processed pour pouvoir le reutiliser plus tard

# ETAPE 3 - POPULATION ET REVENU (INSEE)
# But : preparer la population 2023 et le revenu (niveau de vie median, taux de pauvrete) de chaque commune.
titre("ETAPE 3 - Population et revenu")

# 3.1 Population municipale 2023
pop = pd.read_csv("data/raw/DS_POPULATIONS_REFERENCE_2023_data.csv", sep=None, engine="python", dtype=str) # on lit le fichier CSV de l'INSEE qui contient la population municipale 2023 dans la variable pop
print("Niveaux geographiques :", pop['GEO_OBJECT'].unique())  # en utilisant la fonction unique() on peut voir tous les niveaux geographiques presents dans le fichier CSV (ex : COM = commune, DEP = departement, REG = region, etc.)

# On garde les communes (COM)
pop = pop[pop['GEO_OBJECT'] == 'COM']  # on garde seulement les lignes du tableau pop qui correspondent aux communes
# On garde la population municipale (PMUN)
pop = pop[pop['POPREF_MEASURE'] == 'PMUN']  # on garde la population municipale (PMUN), qui est la population officielle de reference de l'INSEE, et on supprime les autres mesures de population
# On garde 2 colonnes et on les renomme
pop = pop[['GEO', 'OBS_VALUE']]  # on garde les colonnes GEO (code de la commune) et OBS_VALUE (valeur de la population municipale)
pop = pop.rename(columns={'GEO': 'code_commune', 'OBS_VALUE': 'population'})  # on renomme les colonnes pour que ce soit plus clair et pour pouvoir faire les jointures : GEO devient code_commune et OBS_VALUE devient population
pop['population'] = pop['population'].astype(float) # on convertit la colonne population en type float pour pouvoir faire des calculs dessus (ex : somme, moyenne, etc.), vu que initialement c'etait du texte (str)

print("Communes :", len(pop))
print("Doublons :", pop['code_commune'].duplicated().sum()) # on verifie s'il y a des doublons dans la colonne code_commune, c'est a dire si un code de commune apparait plusieurs fois dans le tableau pop
print("Population totale :", pop['population'].sum())

# 3.2 Niveau de vie median et taux de pauvrete 2023 (Filosofi)
filo = pd.read_csv("data/raw/DS_FILOSOFI_CC_2023_data.csv", sep=None, engine="python", dtype=str)
filo = filo[filo['GEO_OBJECT'] == 'COM'] # on garde seulement les lignes du tableau filo qui correspondent aux communes
# Conversion en nombre ; les valeurs secretes (vides) deviennent NaN
filo['OBS_VALUE'] = pd.to_numeric(filo['OBS_VALUE'], errors='coerce')  # on convertit la colonne OBS_VALUE en type numerique avec to_numeric au lieu de astype(float) pour ne pas arreter le code avec une erreur : les valeurs qui ne peuvent pas etre converties (texte, vide, etc.) deviennent NaN (valeur manquante)

# Le fichier a une ligne par commune ET par indicateur : on separe les 2 indicateurs
# Niveau de vie median (MED_SL)
mediane = filo[filo['FILOSOFI_MEASURE'] == 'MED_SL'] # on selectionne les lignes du tableau filo qui correspondent au niveau de vie median (MED_SL) dans un nouveau tableau mediane
# on garde seulement les colonnes GEO (code de la commune) et OBS_VALUE (valeur du niveau de vie median) et apres on les renomme : GEO devient code_commune et OBS_VALUE devient niveau_vie_median
mediane = mediane[['GEO', 'OBS_VALUE']]
mediane = mediane.rename(columns={'GEO': 'code_commune', 'OBS_VALUE': 'niveau_vie_median'})
# Taux de pauvrete (PR_MD60)
pauvrete = filo[filo['FILOSOFI_MEASURE'] == 'PR_MD60']  # on selectionne les lignes du tableau filo qui correspondent au taux de pauvrete (PR_MD60) dans un nouveau tableau pauvrete
# on garde seulement les colonnes GEO (code de la commune) et OBS_VALUE (valeur du taux de pauvrete) et apres on les renomme : GEO devient code_commune et OBS_VALUE devient taux_pauvrete
pauvrete = pauvrete[['GEO', 'OBS_VALUE']]
pauvrete = pauvrete.rename(columns={'GEO': 'code_commune', 'OBS_VALUE': 'taux_pauvrete'})
# On les remet cote a cote : une ligne par commune
filo = pd.merge(mediane, pauvrete, on='code_commune', how='outer', validate='one_to_one') # on fait une jointure externe (outer) entre les deux tableaux mediane et pauvrete pour avoir une seule ligne par commune avec les deux indicateurs cote a cote, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune (validate='one_to_one')

print("Filosofi : communes", len(filo))
print("Avec niveau de vie :", filo['niveau_vie_median'].notna().sum()) # on compte combien de communes ont un niveau de vie median non manquant (notna()) dans le tableau filo
print("Avec taux de pauvrete :", filo['taux_pauvrete'].notna().sum()) # on compte combien de communes ont un taux de pauvrete non manquant (notna()) dans le tableau filo

# ETAPE 4 - CONSTRUCTION DE LA BASE COMMUNALE
# But (travail demande n°1 et n°3 du sujet) : construire une base communale combinant population, emploi, chomage, revenu
# et etablissements, puis calculer les indicateurs (etablissements/1 000 habitants, taux de chomage, etc.).
titre("ETAPE 4 - Construction de la base communale")
# Table de depart : les communes du COG 2026.
# avec pd.merge(how='left') : aucune commune n'est perdue.
# validate='one_to_one' : Python s'arrete si une commune apparait deux fois.

base = cog[cog['TYPECOM'] == 'COM'] # on garde seulement les lignes du tableau cog qui correspondent aux communes
base = base[['COM', 'LIBELLE', 'DEP', 'REG']] # on garde seulement les colonnes COM (code de la commune), LIBELLE (nom de la commune), DEP (code du departement) et REG (code de la region)
base = base.rename(columns={'COM': 'code_commune', 'LIBELLE': 'commune'}) # on renomme la colonne COM en code_commune et LIBELLE en commune pour que ce soit plus clair et pour pouvoir faire les jointures
print("1. Communes COG :", len(base))

# 4.1 Population
base = pd.merge(base, pop, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau pop pour ajouter la population municipale 2023 a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
print("2. Apres population :", len(base), "| sans population :", base['population'].isna().sum())

# 4.2 Emploi et chomage (recensement 2023)
# Dictionnaire : nom de la colonne dans Excel -> nouveau nom court
colonnes = {
    "Code géographique": "code_commune",
    "Pop 15-64 ans (princ)": "pop_15_64",
    "Actifs 15-64 ans (princ)": "actifs_15_64",
    "Actifs occupés 15-64 ans (princ)": "actifs_occ_15_64",
    "Chômeurs 15-64 ans (princ)": "chomeurs_15_64",
    "Emplois au LT (princ)": "emplois_lt",
    "Emplois au LT (compl)": "emplois_lt_compl",
    "Emplois au LT Agriculture (compl)": "emplois_agriculture",
    "Emplois au LT Industrie (compl)": "emplois_industrie",
    "Emplois au LT Construction (compl)": "emplois_construction",
    "Emplois au LT Commerce, Transports, Services divers (compl)": "emplois_commerce_services",
    "Emplois au LT Adm publique, Enseignement, Santé, Act sociale (compl)": "emplois_public_sante",
}
# usecols : on lit seulement les colonnes du dictionnaire
emploi = pd.read_excel("data/raw/base_cc_emploi_pop_active_2023_xlsx.xlsx", sheet_name="COM_2023",
                       usecols=list(colonnes), dtype={"Code géographique": str}) # on lit le fichier Excel de l'INSEE qui contient les donnees d'emploi et de chomage par commune, on selectionne seulement les colonnes du dictionnaire colonnes, et on force la colonne Code géographique a etre du type str pour ne pas perdre les zeros au debut des codes de communes
emploi = emploi.rename(columns=colonnes) # on renomme les colonnes du tableau emploi selon le dictionnaire colonnes pour que ce soit plus clair et pour pouvoir faire les jointures
base = pd.merge(base, emploi, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau emploi pour ajouter les donnees d'emploi et de chomage a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
print("3. Apres emploi :", len(base), "| sans emploi :", base['emplois_lt'].isna().sum()) # ici on affiche le nombre de communes apres la jointure avec les donnees d'emploi, et on compte combien de communes n'ont pas de valeur pour la colonne emplois_lt (c'est a dire qu'elles n'ont pas de donnees d'emploi dans le fichier Excel)

# 4.3 Revenu
base = pd.merge(base, filo, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau filo pour ajouter les donnees de niveau de vie median et de taux de pauvrete a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
print("4. Apres Filosofi :", len(base), "| sans niveau de vie :", base['niveau_vie_median'].isna().sum()) # ici on affiche le nombre de communes apres la jointure avec les donnees de revenu, et on compte combien de communes n'ont pas de valeur pour la colonne niveau_vie_median (secret statistique)

# 4.4 Etablissements (une commune absente de Sirene a 0 etablissement)
base = pd.merge(base, etab_commune, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau etab_commune pour ajouter les donnees d'etablissements a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
# puis on remplace les valeurs manquantes (NaN) par 0 pour les colonnes nb_etab et nb_etab_employeurs, car une commune absente de Sirene n'a pas d'etablissement
base['nb_etab'] = base['nb_etab'].fillna(0)
base['nb_etab_employeurs'] = base['nb_etab_employeurs'].fillna(0)
print("5. Apres Sirene :", len(base))

# 4.5 Perimetre : France metropolitaine + La Reunion, communes habitees
# Guadeloupe (971), Martinique (972), Guyane (973) et Mayotte (976) ne sont pas couverts par Filosofi
ind = base[base['DEP'].isin(['971', '972', '973', '976'])].index # on selectionne les lignes du tableau base qui correspondent aux departements d'outre-mer (Guadeloupe, Martinique, Guyane et Mayotte) pour les supprimer
base.drop(ind, axis=0, inplace=True) # on supprime les lignes du tableau base correspondant aux departements d'outre-mer (Guadeloupe, Martinique, Guyane et Mayotte) car ils ne sont pas couverts par Filosofi

# Communes sans habitants : population manquante (remplacee par 0) ou egale a 0
base['population'] = base['population'].fillna(0) # on remplace les valeurs manquantes (NaN) de la colonne population par 0 pour pouvoir ensuite supprimer les communes sans habitants
ind = base[base['population'] <= 0].index # on selectionne les lignes du tableau base qui correspondent aux communes sans habitants (population manquante ou egale a 0)
base.drop(ind, axis=0, inplace=True) # on supprime les lignes du tableau base correspondant aux communes sans habitants car elles ne sont pas pertinentes pour l'analyse
print("6. Perimetre final :", len(base), "communes |", int(base['population'].sum()), "habitants") # ici on affiche le nombre de communes restantes apres le filtrage du perimetre final (France metropolitaine + La Reunion, communes habitees) et la population totale de ces communes

# 4.6 Indicateurs (travail demande n°3 : etablissements/1 000 habitants et autres indicateurs de dynamisme)
base['etab_1000hab'] = base['nb_etab'] / base['population'] * 1000
base['etab_employeurs_1000hab'] = base['nb_etab_employeurs'] / base['population'] * 1000
base['emplois_1000hab'] = base['emplois_lt'] / base['population'] * 1000
base['taux_chomage'] = base['chomeurs_15_64'] / base['actifs_15_64'] * 100
base['taux_emploi'] = base['actifs_occ_15_64'] / base['pop_15_64'] * 100
base['taux_activite'] = base['actifs_15_64'] / base['pop_15_64'] * 100
base['concentration_emploi'] = base['emplois_lt'] / base['actifs_occ_15_64'] * 100
# Part de chaque secteur dans l'emploi (ex : part_industrie = emplois_industrie / emplois_lt_compl * 100)
for s in secteurs:
    base['part_' + s] = base['emplois_' + s] / base['emplois_lt_compl'] * 100
# Une division par zero donne "inf" (infini), donc on la remplace par une valeur manquante
base = base.replace([numpy.inf, -numpy.inf], numpy.nan) # on remplace les valeurs infinies (inf) et les valeurs negatives infinies (-inf) par des valeurs manquantes (NaN) pour eviter les erreurs dans les calculs suivants

# 4.7 Reperes pour l'analyse (colonnes True / False)
base['commune_2000_plus'] = base['population'] >= 2000 # pour chaque commune on met une etiquette : True si la population est superieure ou egale a 2000, False sinon
base['anomalie_emploi'] = base['code_commune'] == '55328'   # cette ligne verifie chaque commune pour identifier Maxey-sur-Vaise (True seulement pour elle)

print("Communes de 2 000 habitants ou plus :", base['commune_2000_plus'].sum())
indicateurs = ['etab_1000hab', 'etab_employeurs_1000hab', 'emplois_1000hab', 'taux_chomage',
               'taux_emploi', 'niveau_vie_median'] # on selectionne les indicateurs qui seront utilises pour l'analyse des communes de 2 000 habitants ou plus
communes_2000 = base[base['commune_2000_plus'] == True] # on selectionne les lignes du tableau base qui correspondent aux communes de 2 000 habitants ou plus pour les stocker dans le tableau communes_2000
statistiques = communes_2000[indicateurs].describe() # on calcule les statistiques descriptives (count, mean, std - l'ecart-type, min, 25%, 50%, 75% - les quartiles, max) pour les indicateurs des communes de 2 000 habitants ou plus
print(statistiques.round(1)) # on affiche les statistiques descriptives avec les valeurs arrondies a 1 chiffre apres la virgule pour que ce soit plus lisible

# ETAPE 5 - QUESTIONS DU SUJET DU PROFESSEUR
# But : repondre aux 3 questions du sujet et faire 4 des visualisations demandees
# (Etablissements/1 000 habitants, Chomage vs densite d'etablissements, Revenu median vs dynamisme, Structure sectorielle).
titre("ETAPE 5 - Questions du sujet du professeur")

df = communes_analysees(base) # on selectionne les communes qui seront analysees (communes de 2 000 habitants ou plus, sans l'anomalie de Maxey-sur-Vaise)
df['taille'] = df['population'].apply(classe_taille) # on applique la fonction classe_taille() a la colonne population pour creer une nouvelle colonne taille qui contient la classe de taille de chaque commune (ex : "2-5k", "5-10k", etc.)
print("Communes analysees :", len(df))

# Question : Les communes les plus peuplees sont-elles aussi les plus dynamiques ?
indicateurs = ['etab_1000hab', 'etab_employeurs_1000hab', 'emplois_1000hab', 'taux_chomage', 'niveau_vie_median'] # on choisit les indicateurs qui seront utilises pour repondre a cette question
medianes_taille = df.groupby('taille')[indicateurs].median()      # on calcule la mediane de chaque indicateur par taille
medianes_taille = medianes_taille.round(1) # puis on arrondit les valeurs a 1 chiffre apres la virgule pour que ce soit plus lisible
medianes_taille['communes'] = df['taille'].value_counts()         # on calcule le nombre de communes par taille
medianes_taille = medianes_taille.reindex(ordre_tailles)          # on ordonne les tailles dans l'ordre croissant selon la liste ordre_tailles qu'on a definie au debut avec la fonction reindex
print("Question : Les communes les plus peuplees sont-elles aussi les plus dynamiques ?")
print("Medianes par taille de commune")
print(medianes_taille)
medianes_taille.to_csv("outputs/medianes_par_taille.csv", sep=";") # on enregistre le tableau dans un fichier CSV dans le dossier outputs pour pouvoir le reutiliser plus tard

# Question : Existe-t-il une relation entre revenu median et densite d'entreprises ?
# on utilise la correlation de Spearman au lieu de la correlation de Pearson : Spearman compare les rangs des communes, elle est peu sensible aux valeurs extremes, contrairement a Pearson qui compare les valeurs elles-memes.
colonnes = ['population', 'etab_1000hab', 'etab_employeurs_1000hab', 'emplois_1000hab',
            'taux_chomage', 'niveau_vie_median']  # on selectionne les colonnes qui seront utilisees pour calculer les correlations de Spearman entre elles
corr = df[colonnes].corr(method='spearman')          # on calcule la correlation de Spearman entre les colonnes du tableau df et on stocke le resultat dans le tableau corr
corr = corr.round(2) # les valeurs de correlation sont arrondies a 2 chiffres apres la virgule pour que ce soit plus lisible
print("Question : Existe-t-il une relation entre revenu median et densite d'entreprises ?")
print("Correlations de Spearman")
print(corr)
corr.to_csv("outputs/correlations_spearman.csv", sep=";") # on enregistre le tableau corr dans un fichier CSV dans le dossier outputs pour pouvoir le reutiliser plus tard

# Question : Quels secteurs dominent selon les territoires ?
secteurs_taille = parts_sectorielles(df, 'taille', ordre_tailles) # on utilise la fonction parts_sectorielles() definie au debut pour calculer la part de chaque secteur dans l'emploi par taille de commune
print("Question : Quels secteurs dominent selon les territoires ?")
print("Part de chaque secteur dans l'emploi selon la taille de la commune (%)")
print(secteurs_taille)
secteurs_taille.to_csv("outputs/secteurs_par_taille.csv", sep=";") # on enregistre le tableau dans un fichier CSV dans le dossier outputs pour pouvoir le reutiliser plus tard

# Secteur dominant de chaque commune (meme question)
df['secteur_dominant'] = df.apply(secteur_dominant, axis=1) # on applique la fonction secteur_dominant() a chaque ligne du tableau df pour creer une nouvelle colonne secteur_dominant qui contient le secteur dominant de chaque commune
print("Secteur dominant (nombre de communes)")
print(df['secteur_dominant'].value_counts()) # on compte combien de communes ont chaque secteur dominant dans la colonne secteur_dominant du tableau df

print("Top 10 etablissements employeurs pour 1 000 habitants")
top10 = df.sort_values('etab_employeurs_1000hab', ascending=False) # on trie le tableau df par la colonne etab_employeurs_1000hab dans l'ordre decroissant pour avoir les communes avec le plus d'etablissements employeurs pour 1 000 habitants en premier, et on stocke le resultat dans le tableau top10
top10 = top10[['commune', 'DEP', 'population', 'etab_employeurs_1000hab']] # dans le tableau top10 on garde seulement les colonnes commune, DEP, population et etab_employeurs_1000hab pour ne pas afficher toutes les colonnes du tableau df
print(top10.head(10).round(1))  # on affiche les 10 premieres lignes du tableau top10 avec les valeurs arrondies a 1 chiffre apres la virgule pour que ce soit plus lisible

# Graphique : Etablissements/1 000 habitants (visualisation demandee par le sujet)
# Repond a la question : Les communes les plus peuplees sont-elles aussi les plus dynamiques ?
medianes_taille[['etab_1000hab', 'etab_employeurs_1000hab']].plot.bar(figsize=(8, 5))
plt.legend(["Tous etablissements actifs", "Etablissements employeurs"])
plt.xlabel("Taille de la commune (habitants)")
plt.ylabel("Etablissements pour 1 000 habitants (mediane)")
plt.title("Etablissements pour 1 000 habitants selon la taille des communes")
plt.xticks(rotation=0) # on met les etiquettes de l'axe des x a l'horizontal pour que ce soit plus lisible
enregistrer_graphique("etablissements_1000hab_par_taille.png")

# Graphique : Chomage vs densite d'etablissements (visualisation demandee par le sujet)
valeur = corr.loc['etab_employeurs_1000hab', 'taux_chomage']
plt.figure(figsize=(8, 5))
plt.scatter(df['etab_employeurs_1000hab'], df['taux_chomage'], s=6, alpha=0.3)   # s = taille des points, alpha = transparence
plt.xscale('log') # on met l'axe des x en echelle logarithmique pour mieux visualiser les valeurs extremes
plt.xlabel("Etablissements employeurs pour 1 000 habitants (echelle log)")
plt.ylabel("Taux de chomage au sens du recensement (%)")
plt.title("Chomage vs densite d'etablissements (Spearman = {})".format(valeur))
enregistrer_graphique("chomage_vs_densite_etablissements.png")

# Graphique : Revenu median vs dynamisme, mesure 1 : stock d'etablissements employeurs (visualisation demandee par le sujet)
# Repond a la question : Existe-t-il une relation entre revenu median et densite d'entreprises ?
valeur = corr.loc['niveau_vie_median', 'etab_employeurs_1000hab']
plt.figure(figsize=(8, 5))
plt.scatter(df['niveau_vie_median'], df['etab_employeurs_1000hab'], s=6, alpha=0.3)
plt.yscale('log') # on met l'axe des y en echelle logarithmique pour mieux visualiser les valeurs extremes
plt.xlabel("Niveau de vie median 2023 (euros)")
plt.ylabel("Etablissements employeurs pour 1 000 habitants (echelle log)")
plt.title("Revenu median vs densite d'etablissements (Spearman = {})".format(valeur))
enregistrer_graphique("revenu_median_vs_densite_etablissements.png")

# Graphique : Structure sectorielle (visualisation demandee par le sujet)
# Repond a la question : Quels secteurs dominent selon les territoires ?
secteurs_taille.plot.barh(stacked=True, figsize=(9, 5)) # on fait un graphique a barres horizontales empilees pour visualiser la structure sectorielle de l'emploi selon la taille des communes
plt.xlabel("Part de l'emploi au lieu de travail (%)")
plt.ylabel("Taille de la commune (habitants)")
plt.title("Structure sectorielle de l'emploi selon la taille des communes")
plt.legend(loc='center left', bbox_to_anchor=(1, 0.5), fontsize=8)   # legende a droite du graphique
enregistrer_graphique("structure_sectorielle_par_taille.png")

# ETAPE 6 - ENRICHISSEMENT : GRILLE DE DENSITE ET URSSAF
# But : ajouter le type de commune (rural, urbain intermediaire, urbain dense) pour comparer les profils de territoires,
# et l'emploi salarie prive (Urssaf) pour mesurer une evolution 2019-2025.
titre("ETAPE 6 - Grille de densite et donnees Urssaf")

# 6.1 Grille de densite 2026 (header=4 : les noms des colonnes sont sur la 5e ligne du fichier)
grille = pd.read_excel("data/raw/fichier_diffusion_2026.xlsx", sheet_name="Maille communale",
                       header=4, dtype={'CODGEO': str})  # on lit le fichier Excel de l'INSEE qui contient la grille de densite 2026, on selectionne la feuille "Maille communale", on indique que les noms des colonnes sont sur la 5e ligne du fichier (header=4) et on force la colonne CODGEO a etre du type str pour ne pas perdre les zeros au debut des codes de communes
grille = grille[['CODGEO', 'DENS', 'LIBDENS', 'DENS7', 'LIBDENS7', 'DENS_AAV', 'LIBDENS_AAV']] # on garde seulement les colonnes CODGEO (code de la commune), DENS (densite de population), LIBDENS (libelle de la densite), DENS7 (densite 7 classes), LIBDENS7 (libelle densite 7 classes), DENS_AAV (densite aire d'attraction des villes), LIBDENS_AAV (libelle densite aire d'attraction des villes)
grille = grille.rename(columns={'CODGEO': 'code_commune'}) # on renomme la colonne CODGEO en code_commune pour que ce soit plus clair et pour pouvoir faire les jointures
print("Grille : communes", len(grille), "| doublons", grille['code_commune'].duplicated().sum()) # on affiche le nombre de communes dans la grille et combien de doublons il y a dans la colonne code_commune

base = pd.merge(base, grille, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau grille pour ajouter les donnees de densite a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
print("Sans grille :", base['DENS'].isna().sum()) # on affiche le nombre de communes dans la base qui n'ont pas de valeur de densite
print(base.groupby('LIBDENS')['population'].agg(['count', 'sum']))   # on regroupe les communes par libelle de densite (LIBDENS) et on calcule le nombre de communes (count) et la population totale (sum) pour chaque libelle de densite

# 6.2 Urssaf : salaries prives et etablissements employeurs
# On construit la liste des colonnes a lire (seulement 2019, 2023 et 2025). L'explication du choix est dans le rapport
annees = ['2019', '2023', '2025']
colonnes = ['Code commune']
for a in annees:
    colonnes.append("Effectifs salariés " + a)
    colonnes.append("Nombre d'établissements " + a)
urssaf = pd.read_csv("data/raw/etablissements-et-effectifs-salaries-au-niveau-commune-x-ape-last.csv",
                     sep=";", usecols=colonnes, dtype={'Code commune': str})  # on lit le fichier CSV de l'Urssaf qui contient les donnees d'etablissements et d'effectifs salaries au niveau des communes, on selectionne seulement les colonnes de la liste colonnes, et on force la colonne Code commune a etre du type str pour ne pas perdre les zeros au debut des codes de communes
urssaf = urssaf.rename(columns={'Code commune': 'code_commune'})
print("Urssaf : lignes", len(urssaf))
print("Total salaries 2025 :", int(urssaf['Effectifs salariés 2025'].sum()))

# Les codes Urssaf sont ceux de 2023. Certaines communes ont fusionne depuis, donc on utilise le fichier des mouvements de communes pour passer aux codes 2026.
mvt = pd.read_csv("data/raw/v_mvt_commune_2026.csv", sep=",", dtype=str)
mvt = mvt[mvt['DATE_EFF'] > '2023-01-01']           # on garde les changements apres le 1er janvier 2023
mvt = mvt[mvt['TYPECOM_AV'] == 'COM']               # on garde les lignes ou avant le changement c'etait une commune
mvt = mvt[mvt['TYPECOM_AP'] == 'COM']               # on garde les lignes ou apres le changement c'est une commune
mvt = mvt[mvt['COM_AV'] != mvt['COM_AP']]           # on garde les lignes ou le code de la commune a change
passage = dict(zip(mvt['COM_AV'], mvt['COM_AP']))   # on cree un dictionnaire qui associe chaque code de commune avant le changement (COM_AV) a son code de commune apres le changement (COM_AP)
print("Codes communes convertis 2023 -> 2026 :", len(passage))

for i in range(2):   # boucle : on repete le remplacement 2 fois, au cas ou une commune aurait fusionne plusieurs fois (verifie : ce n'est pas le cas, mais la boucle ne change rien au resultat)
    urssaf['code_commune'] = urssaf['code_commune'].replace(passage) # on remplace les anciens codes de communes du tableau urssaf par les nouveaux codes selon le dictionnaire passage
urssaf = regrouper_arrondissements(urssaf, cog) # on regroupe les arrondissements municipaux dans le tableau urssaf pour avoir le code de leur commune

# Total par commune (le fichier a une ligne par commune et par code d'activite)
urssaf = urssaf.groupby('code_commune', as_index=False).sum() # on regroupe les lignes du tableau urssaf par code de commune et on calcule la somme des effectifs salaries et du nombre d'etablissements pour chaque commune (as_index=False : le code commune reste une colonne normale)
# on donne des noms de colonnes plus courts
for a in annees:
    urssaf = urssaf.rename(columns={"Effectifs salariés " + a: "salaries_prives_" + a,
                                    "Nombre d'établissements " + a: "etab_urssaf_" + a})

# Controle : communes Urssaf qui ne sont pas dans notre base
urssaf['dans_la_base'] = urssaf['code_commune'].isin(base['code_commune']) # on cree une nouvelle colonne dans le tableau urssaf qui indique si chaque code de commune est present dans la base (True) ou pas (False)
non_trouves = urssaf[urssaf['dans_la_base'] == False] # on selectionne les lignes du tableau urssaf dont le code de commune n'est pas dans la base (False) pour les stocker dans le tableau non_trouves
part_non_trouves = non_trouves['salaries_prives_2025'].sum() / urssaf['salaries_prives_2025'].sum() * 100 # on calcule la part des salaries 2025 de ces communes par rapport au total des salaries 2025, et on multiplie par 100 pour avoir un pourcentage
print("Communes Urssaf hors base :", len(non_trouves))
print("Part des salaries 2025 concernes (%) :", round(part_non_trouves, 2))
urssaf = urssaf.drop('dans_la_base', axis=1) # on supprime la colonne dans_la_base du tableau urssaf car elle ne nous sert plus

base = pd.merge(base, urssaf, on='code_commune', how='left', validate='one_to_one') # on fait une jointure gauche (left) entre le tableau base et le tableau urssaf pour ajouter les donnees d'effectifs salaries et d'etablissements Urssaf a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
# Une commune absente du fichier Urssaf a 0 salarie prive
for a in annees:
    base['salaries_prives_' + a] = base['salaries_prives_' + a].fillna(0) # on remplace les valeurs manquantes (NaN) des colonnes salaries_prives_2019, 2023 et 2025 par 0, car une commune absente du fichier Urssaf a 0 salarie prive
    base['etab_urssaf_' + a] = base['etab_urssaf_' + a].fillna(0) # meme chose pour les colonnes etab_urssaf_2019, 2023 et 2025

base['salaries_prives_1000hab'] = base['salaries_prives_2023'] / base['population'] * 1000 # on calcule le nombre de salaries prives pour 1 000 habitants en 2023 pour chaque commune
# Evolution en % = (valeur 2025 / valeur 2019 - 1) * 100
base['evol_salaries_2019_2025'] = (base['salaries_prives_2025'] / base['salaries_prives_2019'] - 1) * 100
base['evol_etab_urssaf_2019_2025'] = (base['etab_urssaf_2025'] / base['etab_urssaf_2019'] - 1) * 100
base = base.replace([numpy.inf, -numpy.inf], numpy.nan) # on remplace les valeurs infinies (inf et -inf) par des valeurs manquantes (NaN) pour eviter les erreurs dans les calculs

# ETAPE 7 - ENRICHISSEMENT PAR API : API GEO (geo.api.gouv.fr)
# But : recuperer par API la surface (pour la densite de population) et les coordonnees (pour les cartes) de chaque commune.
titre("ETAPE 7 - API Geo")
# Pour chaque departement, on recupere la surface, les coordonnees et l'EPCI (etablissement public de cooperation intercommunale) des communes.
# Gestion des erreurs (3 essais), cache (une reponse deja recue n'est pas redemandee) et journal de chaque appel.

url = 'https://geo.api.gouv.fr/departements/{dep}/communes'      # {dep} sera remplace par le numero du departement dans la fonction appel_api()
params = {'fields': 'nom,code,surface,centre,codeEpci', 'format': 'json', 'geometry': 'centre'} # on demande a l'API de nous renvoyer le nom, le code, la surface, les coordonnees du centre et le code de l'EPCI de chaque commune du departement, au format JSON
journal = []   # liste vide pour stocker le journal de chaque appel a l'API : [departement, source (cache ou api), statut (code HTTP ou erreur), nombre de communes recues, date]

# La fonction appel_api retourne la liste des communes d'un departement : depuis le cache si la reponse existe deja, sinon depuis l'API (3 essais maximum).
def appel_api(dep):
    fichier_cache = "data/cache/geo_api/" + dep + ".json"  # on construit le nom du fichier de cache pour le departement en question, en concatenant le chemin du dossier de cache, le numero du departement et l'extension .json

    # 1. Si le fichier existe deja dans le cache, on le lit (pas besoin d'internet)
    if os.path.exists(fichier_cache):  # on verifie si le fichier de cache pour le departement existe deja dans le dossier de cache
        with open(fichier_cache, encoding="utf-8") as f:  # on ouvre le fichier de cache pour le departement en lecture, avec l'encodage UTF-8 pour pouvoir lire les caracteres accentues
            rep = json.load(f)  # on lit le contenu du fichier de cache et on le stocke dans la variable rep (une liste de dictionnaires, chaque dictionnaire representant une commune)
        journal.append([dep, "cache", None, len(rep), datetime.datetime.now()])  # on ajoute une ligne dans le journal pour indiquer que la reponse a ete recuperee depuis le cache, avec le departement, la source (cache), le statut (None car pas d'appel), le nombre de communes recues et la date
        return rep   # on retourne la liste des communes recuperee depuis le cache

    # 2. Sinon, on appelle l'API (3 essais maximum)
    essai = 1  # on initialise le compteur d'essais a 1 pour pouvoir faire jusqu'a 3 essais de connexion a l'API si la reponse n'est pas correcte
    while essai <= 3:
        try:
            reponse = requests.get(url.format(dep=dep), params, timeout=30)  # on fait un appel HTTP GET a l'API pour le departement en question, avec les parametres definis precedemment, et un delai d'attente de 30 secondes maximum pour la reponse

            if reponse.status_code == 200:          # si la reponse est correcte (code HTTP 200), on peut lire le contenu de la reponse
                rep = reponse.json()                # on lit le contenu de la reponse au format JSON et on le stocke dans la variable rep
                # on note l'appel dans le journal, avec le nombre de communes recues, mais aussi la date et l'heure de l'appel pour pouvoir suivre l'historique des appels a l'API
                journal.append([dep, "api", reponse.status_code, len(rep), datetime.datetime.now()])
                # On enregistre la reponse dans le cache
                with open(fichier_cache, "w", encoding="utf-8") as f:  # on ouvre le fichier de cache pour le departement en ecriture, avec l'encodage UTF-8 pour pouvoir ecrire les caracteres accentues
                    json.dump(rep, f, ensure_ascii=False)              # on ecrit le contenu de la reponse (liste de communes) dans le fichier de cache, en gardant les caracteres accentues lisibles
                time.sleep(0.2)                     # pause de 0.2 secondes pour ne pas surcharger le serveur
                return rep                          # on retourne la liste des communes recuperee depuis l'API

            # si la reponse n'est pas correcte : on le note dans le journal (pas de communes recues)
            journal.append([dep, "api", reponse.status_code, None, datetime.datetime.now()])
            print(dep, ": erreur HTTP", reponse.status_code, "(essai", essai, ")") # on affiche un message d'erreur pour indiquer que la reponse de l'API n'est pas correcte, avec le code HTTP de la reponse et le numero de l'essai en cours

        except requests.RequestException as erreur:  # si une erreur se produit lors de l'appel a l'API (probleme de connexion, delai depasse, etc.), on la capture et on la stocke dans la variable erreur
            journal.append([dep, "api", "erreur reseau", None, datetime.datetime.now()])  # on ajoute une ligne dans le journal pour indiquer qu'il y a eu une erreur reseau, avec le departement, la source (api), le statut (erreur reseau), le nombre de communes recues (None car pas de reponse) et la date
            print(dep, ": erreur reseau", erreur, "(essai", essai, ")")

        time.sleep(2 * essai)   # on attend un peu plus longtemps a chaque essai pour ne pas surcharger le serveur et pour donner le temps a la connexion de revenir dans le cas d'une erreur reseau
        essai += 1  # on augmente le compteur d'essais pour passer a l'essai suivant

    # 3. Apres 3 echecs, on renvoie une liste vide (le script continue)
    print(dep, ": echec apres 3 essais")  # on affiche un message d'erreur pour indiquer que l'appel a l'API pour ce departement a echoue apres 3 essais
    return []

# Liste des departements de la base, sans doublons, dans l'ordre
liste_departements = base['DEP'].unique().tolist()  # on recupere la liste des departements presents dans la colonne DEP du tableau base, on supprime les doublons avec unique() et on convertit le resultat en liste avec tolist()
liste_departements = sorted(liste_departements) # on trie la liste des departements par ordre croissant avec sorted()
print("Departements a interroger :", len(liste_departements))

# Pour chaque departement, on garde code, surface, longitude, latitude et EPCI de chaque commune
liste_communes = []
for dep in liste_departements:  # pour chaque departement de la liste, on appelle la fonction appel_api() pour recuperer les informations de chaque commune du departement
    for commune in appel_api(dep):
        coordonnees = [None, None]  # on initialise les coordonnees a None pour chaque commune, au cas ou l'API ne renverrait pas de coordonnees pour cette commune
        if commune.get('centre') is not None:  # si la commune a un centre (coordonnees geographiques), on recupere ses coordonnees (longitude et latitude)
            coordonnees = commune['centre']['coordinates']   # [longitude, latitude]
        liste_communes.append([commune['code'], commune.get('surface'),
                               coordonnees[0], coordonnees[1], commune.get('codeEpci')])  # on ajoute une ligne dans la liste des communes avec le code de la commune, la surface, les coordonnees (longitude et latitude) et le code de l'EPCI de la commune

geo = pd.DataFrame(liste_communes, columns=['code_commune', 'surface_ha', 'longitude', 'latitude', 'code_epci'])
print("Communes recues :", len(geo), "| doublons :", geo['code_commune'].duplicated().sum())  # on affiche le nombre de communes recues et combien de doublons il y a dans la colonne code_commune du tableau geo

# Enregistrement du journal des appels
journal_tableau = pd.DataFrame(journal, columns=['departement', 'source', 'statut', 'communes', 'date'])  # on transforme la liste du journal en tableau pandas avec les colonnes departement, source, statut, communes et date
journal_tableau.to_csv("data/cache/journal_api_geo.csv", sep=";", index=False)  # et on enregistre le tableau du journal dans un fichier CSV dans le dossier cache pour pouvoir le consulter plus tard

base = pd.merge(base, geo, on='code_commune', how='left', validate='one_to_one')  # on fait une jointure gauche (left) entre le tableau base et le tableau geo pour ajouter les donnees de surface, coordonnees et EPCI a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
print("Sans surface :", base['surface_ha'].isna().sum())  # on affiche le nombre de communes dans la base qui n'ont pas de valeur de surface (NaN) apres la jointure avec le tableau geo
base['densite_pop_km2'] = base['population'] / (base['surface_ha'] / 100)   # on calcule la densite de population en habitants par km2 : population divisee par la surface en hectares divisee par 100 (1 km2 = 100 hectares)

# on effectue un controle sur les communes de Paris, Montpellier et Marseille pour verifier que les donnees de surface et de densite sont correctes
print("Controle Paris, Montpellier, Marseille :")
exemples = base[base['code_commune'].isin(['75056', '34172', '13055'])]  # on selectionne les lignes du tableau base qui correspondent aux codes de communes de Paris (75056), Montpellier (34172) et Marseille (13055) pour les stocker dans le tableau exemples
print(exemples[['commune', 'population', 'surface_ha', 'densite_pop_km2']].round(1))

# ETAPE 8 - CREATIONS D'ETABLISSEMENTS EN 2025 (SIRENE)
# But : mesurer le dynamisme par un flux (les creations de l'annee 2025) et pas seulement par un stock d'etablissements.
titre("ETAPE 8 - Creations d'etablissements en 2025")

# Le filtre sur la date evite de charger les 44,5 millions de lignes
# on utilise les donnees de 2025 (derniere annee complete) pour calculer le nombre de creations d'etablissements par commune, et on ne garde que les colonnes codeCommuneEtablissement et dateCreationEtablissement pour ne pas charger toutes les donnees du fichier StockEtablissement.parquet
debut_2025 = datetime.date(2025, 1, 1)
fin_2025 = datetime.date(2025, 12, 31)
creations = pd.read_parquet("data/raw/StockEtablissement.parquet",
                            columns=['codeCommuneEtablissement', 'dateCreationEtablissement'],
                            filters=[('dateCreationEtablissement', '>=', debut_2025),
                                     ('dateCreationEtablissement', '<=', fin_2025)])
creations = creations.rename(columns={'codeCommuneEtablissement': 'code_commune'})

ind = creations[creations['code_commune'].isna()].index  # on recupere les index des lignes du tableau creations qui ont une valeur manquante (NaN) dans la colonne code_commune pour pouvoir les supprimer ensuite
creations.drop(ind, axis=0, inplace=True)
print("Creations 2025 :", len(creations)) # apres avoir supprime les lignes avec code_commune manquant, on affiche le nombre de creations d'etablissements en 2025
creations = regrouper_arrondissements(creations, cog)  # on remplace les codes des arrondissements municipaux par le code de leur commune

# Nombre de creations par commune : value_counts compte combien de fois chaque code apparait
creations = creations['code_commune'].value_counts()  # nombre de creations par commune (nombre de fois ou chaque code commune apparait) ; le resultat remplace l'ancien contenu de creations
creations = creations.reset_index()       # on met le resultat sous forme de tableau a 2 colonnes (code commune, nombre de creations)
creations.columns = ['code_commune', 'creations_2025']

base = pd.merge(base, creations, on='code_commune', how='left', validate='one_to_one')  # on fait une jointure gauche (left) entre le tableau base et le tableau creations pour ajouter le nombre de creations d'etablissements en 2025 a chaque commune, et on verifie qu'il n'y a pas de doublons dans la colonne code_commune
base['creations_2025'] = base['creations_2025'].fillna(0)  # on remplace les valeurs manquantes (NaN) de la colonne creations_2025 par 0 pour les communes qui n'ont pas eu de creation d'etablissement en 2025
base['creations_1000hab'] = base['creations_2025'] / base['population'] * 1000  # on calcule le nombre de creations d'etablissements pour 1 000 habitants en 2025 pour chaque commune
base['taux_creation'] = base['creations_2025'] / base['nb_etab'] * 100  # taux de creation : creations 2025 divisees par le nombre total d'etablissements (nb_etab), multiplie par 100 pour obtenir un pourcentage

# Enregistrement de la base finale
base.to_csv("data/processed/base_communale_enrichie.csv", sep=";", index=False)
print("Base finale enregistree :", base.shape[0], "communes,", base.shape[1], "colonnes")  # on affiche le nombre de communes (lignes) et le nombre de colonnes de la base finale : base.shape[0] = nombre de lignes, base.shape[1] = nombre de colonnes

# ETAPE 9 - COMPARAISON DES PROFILS DE TERRITOIRES, REVENU MEDIAN VS DYNAMISME, DENSITE SECTORIELLE
# But (travail demande n°3 et n°4 du sujet) : comparer les profils economiques des territoires (rural, urbain intermediaire,
# urbain dense), faire la visualisation "Revenu median vs dynamisme" avec les creations, et calculer la densite sectorielle.
titre("ETAPE 9 - Comparaison des profils de territoires")

# On commence avec la base finale (avec densite, Urssaf, API, creations)
df = communes_analysees(base)  # on recree le tableau df avec la base finale : communes de 2 000 habitants ou plus, sans Maxey-sur-Vaise
df['taille'] = df['population'].apply(classe_taille)  # on cree une nouvelle colonne taille qui contient la classe de taille de chaque commune
df['secteur_dominant'] = df.apply(secteur_dominant, axis=1)  # on cree une nouvelle colonne secteur_dominant qui contient le secteur dominant de chaque commune

# 9.1 Correlations de Spearman, pour l'ensemble et par type de densite (comparaison des profils de territoires)
# Chaque paire : [nom affiche, colonne 1, colonne 2]
paires = [
    ["Chomage / etab. employeurs", 'taux_chomage', 'etab_employeurs_1000hab'],
    ["Niveau de vie / etab. employeurs", 'niveau_vie_median', 'etab_employeurs_1000hab'],
    ["Niveau de vie / salaries prives", 'niveau_vie_median', 'salaries_prives_1000hab'],
    ["Niveau de vie / evol. salaries 2019-2025", 'niveau_vie_median', 'evol_salaries_2019_2025'],
    ["Chomage / evol. salaries 2019-2025", 'taux_chomage', 'evol_salaries_2019_2025'],
    ["Niveau de vie / creations", 'niveau_vie_median', 'creations_1000hab'],
    ["Population / etab. employeurs", 'population', 'etab_employeurs_1000hab'],
]
resultats = []
for paire in paires:
    nom = paire[0]
    colonne1 = paire[1]
    colonne2 = paire[2]
    ligne = [nom, spearman(df, colonne1, colonne2)]          # on calcule la correlation sur toutes les communes
    for t in ordre_densite:                                  # puis pour chaque type de densite, on selectionne les communes du type et on calcule la correlation de Spearman entre les deux colonnes
        communes_du_type = df[df['LIBDENS'] == t]
        ligne.append(spearman(communes_du_type, colonne1, colonne2))
    resultats.append(ligne)                                  # on finit par ajouter la ligne de resultats pour cette paire de colonnes dans la liste resultats

corr_densite = pd.DataFrame(resultats, columns=['Relation', 'Ensemble'] + ordre_densite)  # on transforme la liste resultats en un tableau pandas avec les colonnes Relation, Ensemble et les types de densite (ordre_densite)
print("Correlations de Spearman (ensemble et par type de densite)")
print(corr_densite.to_string(index=False))  # on affiche le tableau des correlations de Spearman sans afficher les index des lignes
corr_densite.to_csv("outputs/correlations_par_densite.csv", sep=";", index=False)

# 9.2 Medianes par type de densite
indicateurs = ['etab_employeurs_1000hab', 'salaries_prives_1000hab', 'evol_salaries_2019_2025',
               'creations_1000hab', 'taux_chomage', 'niveau_vie_median', 'densite_pop_km2']  # liste des indicateurs pour lesquels on veut calculer les medianes par type de densite
med = df.groupby('LIBDENS')[indicateurs].median()  # on regroupe les communes par type de densite (LIBDENS) et on calcule la mediane de chaque indicateur pour chaque type de densite
med = med.reindex(ordre_densite)  # on range les types de densite dans l'ordre : rural, urbain intermediaire, urbain dense
med = med.round(1)  # on arrondit les valeurs de mediane a 1 chiffre apres la virgule
print("Medianes par type de densite")
print(med)
med.to_csv("outputs/medianes_par_densite.csv", sep=";")

print("Top 10 creations pour 1 000 habitants")
top10 = df.sort_values('creations_1000hab', ascending=False)   # on trie les communes par nombre de creations d'etablissements pour 1 000 habitants par ordre decroissant pour pouvoir afficher les 10 communes avec le plus de creations
top10 = top10[['commune', 'DEP', 'population', 'creations_1000hab']]   # on selectionne seulement les colonnes commune, DEP, population et creations_1000hab
print(top10.head(10).round(1))   # on affiche les 10 premieres lignes avec les valeurs arrondies a 1 chiffre apres la virgule

# Graphique : Chomage vs densite d'etablissements selon le type de commune (comparaison des profils de territoires)
plt.figure(figsize=(13, 4.5))
numero = 1
for t in ordre_densite:
    sous = df[df['LIBDENS'] == t]
    valeur = spearman(sous, 'taux_chomage', 'etab_employeurs_1000hab')
    plt.subplot(1, 3, numero)   # 1 ligne, 3 colonnes, petit graphique numero 1, 2 ou 3
    plt.scatter(sous['etab_employeurs_1000hab'], sous['taux_chomage'], s=6, alpha=0.35)
    plt.xscale('log')
    plt.ylim(0, 45)             # meme echelle verticale pour les 3 graphiques
    plt.title("{} (Spearman = {})".format(t, valeur))  # titre du petit graphique : le type de densite et la valeur de la correlation de Spearman ; les {} sont remplaces par les valeurs de 't' et 'valeur'
    plt.xlabel("Etab. employeurs / 1 000 hab. (log)")
    if numero == 1:
        plt.ylabel("Taux de chomage au sens du recensement (%)")
    numero += 1
plt.suptitle("Chomage vs densite d'etablissements selon le type de commune")
enregistrer_graphique("chomage_vs_densite_par_type_de_commune.png")

# Graphique : Evolution de l'emploi salarie prive 2019-2025 selon le type de commune (boites a moustaches)
donnees = []
for t in ordre_densite:
    communes_du_type = df[df['LIBDENS'] == t]
    donnees.append(communes_du_type['evol_salaries_2019_2025'].dropna())
plt.figure(figsize=(8, 5))
plt.boxplot(donnees, showfliers=False)    # showfliers=False : on n'affiche pas les valeurs extremes
plt.xticks([1, 2, 3], ordre_densite)
plt.axhline(0, color='grey', linewidth=0.8)   # ligne horizontale a 0 %
plt.ylabel("Evolution des effectifs salaries prives 2019-2025 (%)")
plt.title("Evolution de l'emploi salarie prive 2019-2025 selon le type de commune")
enregistrer_graphique("evolution_emploi_salarie_par_type_de_commune.png")

# Graphique : Carte des etablissements employeurs pour 1 000 habitants (metropole, toutes les communes)
carte = base[base['DEP'] != '974']              # sans La Reunion (trop loin pour la carte)
carte = carte[carte['longitude'].notna()]       # seulement les communes avec des coordonnees
# Quelques communes ont des valeurs tres elevees : on plafonne les couleurs au 95e centile
plafond = carte['etab_employeurs_1000hab'].quantile(0.95)
valeurs = carte['etab_employeurs_1000hab'].clip(upper=plafond)
plt.figure(figsize=(8, 8))
points = plt.scatter(carte['longitude'], carte['latitude'], c=valeurs, s=1, cmap='viridis')   # c = couleur selon la valeur
mettre_en_forme_carte()
plt.title("Carte des etablissements employeurs pour 1 000 habitants")
plt.colorbar(points, shrink=0.6, label="Etab. employeurs / 1 000 hab. (plafonne au 95e centile)")
enregistrer_graphique("carte_etablissements_employeurs.png")

# Graphique : Revenu median vs dynamisme, mesure 2 : creations d'etablissements 2025 (visualisation demandee par le sujet)
# Ce graphique est fait ici (et pas a l'ETAPE 5) car les creations ne sont calculees qu'a l'ETAPE 8.
valeur = spearman(df, 'niveau_vie_median', 'creations_1000hab')
plt.figure(figsize=(8, 5))
plt.scatter(df['niveau_vie_median'], df['creations_1000hab'], s=6, alpha=0.3)
plt.yscale('log')
plt.xlabel("Niveau de vie median 2023 (euros)")
plt.ylabel("Creations d'etablissements 2025 pour 1 000 habitants (echelle log)")
plt.title("Revenu median vs dynamisme : creations d'etablissements (Spearman = {})".format(valeur))
enregistrer_graphique("revenu_median_vs_dynamisme_creations.png")

# 9.3 Densite sectorielle (travail demande n°3 du sujet) : etablissements de chaque grand secteur pour 1 000 habitants
# On range chaque division NAF (2 chiffres) dans l'un des 5 grands secteurs du recensement.
# La fonction grand_secteur retourne le grand secteur d'une division NAF (ex : "47" -> "commerce_services").
def grand_secteur(division):
    # pour les divisions manquantes ou invalides, on retourne None : l'etablissement n'est compte dans aucun grand secteur
    if not isinstance(division, str) or not division.isdigit():
        return None
    numero = int(division)
    if numero == 0:
        return None                       # "00" : activite non renseignee
    elif numero <= 3:
        return 'agriculture'              # divisions 01 a 03
    elif numero <= 39:
        return 'industrie'                # divisions 05 a 39
    elif numero <= 43:
        return 'construction'             # divisions 41 a 43
    elif 84 <= numero <= 88:
        return 'public_sante'             # administration, enseignement, sante, action sociale
    else:
        return 'commerce_services'        # toutes les autres divisions

densite = etab_secteur.copy()
densite['grand_secteur'] = densite['division_naf'].apply(grand_secteur)  # on cree une nouvelle colonne grand_secteur qui contient le grand secteur de chaque division NAF, avec la fonction grand_secteur()

# Pour chaque grand secteur : etablissements par commune, puis pour 1 000 habitants
for s in secteurs:
    du_secteur = densite[densite['grand_secteur'] == s]  # on selectionne les lignes du tableau densite qui correspondent au grand secteur s
    total = du_secteur.groupby('code_commune', as_index=False)['nb_etab'].sum()   # on regroupe ces lignes par code de commune et on calcule le nombre total d'etablissements du secteur s pour chaque commune
    total = total.rename(columns={'nb_etab': 'etab_' + s})  # on renomme la colonne nb_etab en etab_<grand_secteur>
    df = pd.merge(df, total, on='code_commune', how='left', validate='one_to_one')   # on fait une jointure gauche (left) entre df et total pour ajouter le nombre d'etablissements du grand secteur s a chaque commune
    df['etab_' + s] = df['etab_' + s].fillna(0)      # si une commune n'a pas d'etablissement dans le grand secteur s, on remplace la valeur manquante (NaN) par 0
    df['densite_' + s] = df['etab_' + s] / df['population'] * 1000   # densite d'etablissements du grand secteur s pour 1 000 habitants

# Mediane de la densite de chaque secteur, par taille de commune
colonnes = []
for s in secteurs:
    colonnes.append('densite_' + s)   # liste des colonnes de densite d'etablissements de chaque grand secteur
densite_taille = df.groupby('taille')[colonnes].median()   # on regroupe les communes par classe de taille et on calcule la mediane de chaque colonne de densite
densite_taille = densite_taille.reindex(ordre_tailles)   # on range les classes de taille dans l'ordre de la liste ordre_tailles
densite_taille = densite_taille.round(1)
# Noms de colonnes lisibles
for s in secteurs:
    densite_taille = densite_taille.rename(columns={'densite_' + s: secteurs[s]})   # on renomme les colonnes avec des noms lisibles grace au dictionnaire secteurs
print("Densite sectorielle : etablissements pour 1 000 habitants (mediane), par taille de commune")
print(densite_taille)
densite_taille.to_csv("outputs/densite_sectorielle_par_taille.csv", sep=";")

# ETAPE 10 - NOS QUESTIONS SUPPLEMENTAIRES
# But : repondre aux 5 questions que nous avons ajoutees au sujet.
titre("ETAPE 10 - Nos questions supplementaires")

# Question : Quels territoires combinent richesse, emploi et activite entrepreneuriale ?
print("Question : Quels territoires combinent richesse, emploi et activite entrepreneuriale ?")
dimensions = ['niveau_vie_median', 'taux_emploi', 'creations_1000hab']   # richesse = niveau de vie median, emploi = taux d'emploi, activite entrepreneuriale = creations pour 1 000 habitants

# Pour chaque dimension : la commune est-elle au-dessus de la mediane ? (True / False)
df['riche'] = df['niveau_vie_median'] > df['niveau_vie_median'].median()  # True si la commune a un niveau de vie median superieur a la mediane de toutes les communes analysees, False sinon
df['emploi_eleve'] = df['taux_emploi'] > df['taux_emploi'].median()  # meme chose pour le taux d'emploi
df['creations_elevees'] = df['creations_1000hab'] > df['creations_1000hab'].median()  # et pour les creations d'etablissements pour 1 000 habitants

# Nombre de dimensions au-dessus de la mediane (True compte pour 1, False pour 0)
df['nb_dimensions'] = df['riche'].astype(int) + df['emploi_eleve'].astype(int) + df['creations_elevees'].astype(int)   # on convertit les colonnes riche, emploi_eleve et creations_elevees en entiers (True = 1, False = 0) et on les additionne
# La commune combine les 3 si elle est au-dessus de la mediane sur les 3 dimensions
df['combine_les_3'] = df['nb_dimensions'] == 3

nb_communes = df['combine_les_3'].sum()   # nombre de communes qui combinent les 3 dimensions (True = 1, False = 0)
pourcentage = round(nb_communes / len(df) * 100, 1)
print("Communes au-dessus de la mediane sur les 3 dimensions :", nb_communes, "sur", len(df), "(", pourcentage, "% )")   # nombre de communes qui combinent les 3 dimensions, nombre total de communes et pourcentage

print("Part de ces communes selon le type de densite (%)")
part_par_type = df.groupby('LIBDENS')['combine_les_3'].mean() * 100   # part (en %) des communes qui combinent les 3, par type de densite (la moyenne de True/False donne la proportion de True)
print(part_par_type.round(1))

print("Les 15 departements qui en comptent le plus")
communes_combinees = df[df['combine_les_3'] == True]  # on selectionne les communes qui combinent les 3 dimensions
print(communes_combinees['DEP'].value_counts().head(15))  # on compte combien de ces communes se trouvent dans chaque departement et on affiche les 15 departements qui en comptent le plus

# Score combine : rang de 0 a 100 sur chaque dimension, puis moyenne des 3 rangs
# rank(pct=True) donne le rang en proportion (0 = la plus basse, 1 = la plus haute)
df['score_combine'] = 0  # on initialise la colonne score_combine a 0
for d in dimensions:
    rang = df[d].rank(pct=True) * 100
    df['score_combine'] = df['score_combine'] + rang / 3  # pour chaque dimension, on calcule le rang de 0 a 100 et on en ajoute le tiers au score : a la fin, le score est la moyenne des 3 rangs

colonnes_score = ['commune', 'DEP', 'population'] + dimensions + ['score_combine']
classement = df.sort_values('score_combine', ascending=False)
print("Les 20 communes au meilleur score combine")
print(classement[colonnes_score].head(20).round(1).to_string(index=False))
classement = classement[['code_commune', 'LIBDENS', 'combine_les_3'] + colonnes_score]
classement.to_csv("outputs/richesse_emploi_creations_score.csv", sep=";", index=False)

# Graphique : Communes qui combinent richesse, emploi et activite entrepreneuriale (carte)
carte = df[df['DEP'] != '974']  # on retire La Reunion de la carte car elle est trop loin
carte = carte[carte['longitude'].notna()]  # on ne garde que les communes qui ont des coordonnees geographiques
oui = carte[carte['combine_les_3'] == True]   # communes qui combinent les 3 dimensions
non = carte[carte['combine_les_3'] == False]  # communes qui ne les combinent pas
plt.figure(figsize=(8, 8))
plt.scatter(non['longitude'], non['latitude'], s=3, color='lightgrey', label="Autres communes")
plt.scatter(oui['longitude'], oui['latitude'], s=5, color='darkgreen',
            label="Au-dessus de la mediane en richesse, emploi et creations")
mettre_en_forme_carte()
plt.legend(loc='lower left', fontsize=8)
plt.title("Communes qui combinent richesse, emploi et activite entrepreneuriale\n"
          "(communes de 2 000 habitants ou plus)")
enregistrer_graphique("carte_richesse_emploi_activite_entrepreneuriale.png")

# Preparation commune aux 2 questions suivantes (diversite et specialisation des entreprises) :
# Indice de Herfindahl-Hirschman (HHI) = somme des carres des parts de chaque secteur.
#   - HHI proche de 0 : etablissements repartis dans beaucoup de secteurs (diversifie)
#   - HHI proche de 1 : etablissements concentres dans un seul secteur (specialise)
# Indice de diversite = 1 - HHI
# Exemple : 2 secteurs a 50 % -> HHI = 0,5x0,5 + 0,5x0,5 = 0,5
# Attention : le tableau "secteur" (une ligne par commune et par division NAF) n'est pas le dictionnaire "secteurs" (les 5 grands secteurs).

# On part de la table "commune x division NAF" et on retire l'activite inconnue
secteur = etab_secteur.copy()
ind = secteur[secteur['division_naf'].isna()].index
secteur.drop(ind, axis=0, inplace=True)

# 1. Total des etablissements de chaque commune
total = secteur.groupby('code_commune', as_index=False)['nb_etab'].sum()
total = total.rename(columns={'nb_etab': 'total_etab'})
secteur = pd.merge(secteur, total, on='code_commune', how='left')

# 2. Part de chaque division dans la commune, et son carre
secteur['part'] = secteur['nb_etab'] / secteur['total_etab']
secteur['part_carre'] = secteur['part'] ** 2

# 3. Nombre de divisions presentes dans chaque commune
diversite = secteur.groupby('code_commune', as_index=False)['division_naf'].count()
diversite = diversite.rename(columns={'division_naf': 'nb_divisions'})

# 4. HHI = somme des carres des parts
hhi = secteur.groupby('code_commune', as_index=False)['part_carre'].sum()
hhi = hhi.rename(columns={'part_carre': 'hhi'})
diversite = pd.merge(diversite, hhi, on='code_commune', validate='one_to_one')
diversite['indice_diversite'] = 1 - diversite['hhi']

# 5. Division principale : on trie par part decroissante, puis on garde la premiere ligne de chaque commune (drop_duplicates)
premier = secteur.sort_values('part', ascending=False)
premier = premier.drop_duplicates('code_commune')
premier = premier[['code_commune', 'division_naf', 'part']]
premier = premier.rename(columns={'division_naf': 'division_principale', 'part': 'part_division_principale'})
diversite = pd.merge(diversite, premier, on='code_commune', validate='one_to_one')

# 6. Ajout aux communes analysees
df = pd.merge(df, diversite, on='code_commune', how='left', validate='one_to_one')

# Question : Les communes ayant une forte population possedent-elles une plus grande diversite d'entreprises ?
print("Question : Les communes ayant une forte population possedent-elles une plus grande diversite d'entreprises ?")
print("Correlation de Spearman avec la population")
print("  nombre de divisions presentes :", spearman(df, 'population', 'nb_divisions'))
print("  indice de diversite (1 - HHI) :", spearman(df, 'population', 'indice_diversite'))

diversite_taille = df.groupby('taille')[['nb_divisions', 'indice_diversite', 'part_division_principale']].median()
diversite_taille = diversite_taille.reindex(ordre_tailles)
diversite_taille = diversite_taille.round(3)
print("Medianes par taille de commune")
print(diversite_taille)
diversite_taille.to_csv("outputs/diversite_par_taille.csv", sep=";")

# Graphique : Population et diversite des entreprises
valeur = spearman(df, 'population', 'indice_diversite')
plt.figure(figsize=(8, 5))
plt.scatter(df['population'], df['indice_diversite'], s=6, alpha=0.3)
plt.xscale('log')
plt.xlabel("Population 2023 (echelle log)")
plt.ylabel("Indice de diversite des etablissements (1 - HHI)")
plt.title("Population et diversite des entreprises (Spearman = {})".format(valeur))
enregistrer_graphique("population_et_diversite_entreprises.png")

# Question : Existe-t-il des communes fortement specialisees dans un seul secteur ?
print("Question : Existe-t-il des communes fortement specialisees dans un seul secteur ?")
# a) Selon les etablissements (Sirene) : communes au HHI le plus eleve
print("Les 20 communes les plus specialisees (etablissements, Sirene)")
print("(code de la division NAF : voir https://www.insee.fr/fr/information/2406147)")
specialisation = df.sort_values('hhi', ascending=False)
colonnes = ['commune', 'DEP', 'population', 'division_principale', 'part_division_principale', 'hhi']
print(specialisation[colonnes].head(20).round(3).to_string(index=False))

# b) Selon l'emploi (recensement) : part du premier des 5 grands secteurs
colonnes_parts = []
for s in secteurs:
    colonnes_parts.append('part_' + s)
df['part_secteur_principal'] = df[colonnes_parts].max(axis=1)   # part du secteur principal de chaque commune : le maximum des parts des 5 grands secteurs (axis=1 : sur la ligne)
specialisees = df[df['part_secteur_principal'] >= 50]
print("Communes ou un seul grand secteur represente au moins 50 % de l'emploi :", len(specialisees), "sur", len(df))
print(specialisees['secteur_dominant'].value_counts())

print("Les 10 communes les plus specialisees dans l'industrie")
industrie = df.sort_values('part_industrie', ascending=False)
industrie = industrie[['commune', 'DEP', 'population', 'part_industrie']]
print(industrie.head(10).round(1).to_string(index=False))

specialisation = df.sort_values('hhi', ascending=False)
specialisation = specialisation[['code_commune', 'commune', 'DEP', 'population', 'nb_divisions',
                                 'indice_diversite', 'hhi', 'division_principale', 'part_division_principale',
                                 'secteur_dominant', 'part_secteur_principal']]
specialisation.to_csv("outputs/specialisation_communes.csv", sep=";", index=False)

# Question : Les communes avec des revenus faibles presentent-elles une concentration plus importante de certains secteurs economiques ?
print("Question : Les communes avec des revenus faibles presentent-elles une concentration plus importante de certains secteurs economiques ?")
# pd.qcut coupe une colonne en 4 groupes de meme effectif (quartiles, notes "Quart")
ordre_revenus = ["Quart 1 (25 % plus modestes)", "Quart 2", "Quart 3", "Quart 4 (25 % plus aisees)"]
df['quartile_revenu'] = pd.qcut(df['niveau_vie_median'], 4, labels=ordre_revenus)
print("Limites des quartiles de niveau de vie")
print(df.groupby('quartile_revenu', observed=True)['niveau_vie_median'].agg(['min', 'max']))

# a) Part de chaque grand secteur dans l'emploi, par quartile de revenu
secteurs_revenu = parts_sectorielles(df, 'quartile_revenu', ordre_revenus)
print("Part de chaque secteur dans l'emploi selon le niveau de vie (%)")
print(secteurs_revenu)
secteurs_revenu.to_csv("outputs/secteurs_par_revenu.csv", sep=";")

# b) Divisions NAF plus presentes dans les communes modestes ou aisees
# La fonction repartition_divisions retourne la part (en %) de chaque division NAF dans les etablissements des communes d'un quartile de revenu
def repartition_divisions(quartile, nom_colonne):
    # Codes des communes du quartile
    communes_du_quartile = df[df['quartile_revenu'] == quartile]
    codes = communes_du_quartile['code_commune']
    # Etablissements de ces communes
    etab_quartile = secteur[secteur['code_commune'].isin(codes)]
    # Nombre d'etablissements par division, puis part en %
    resultat = etab_quartile.groupby('division_naf', as_index=False)['nb_etab'].sum()
    resultat[nom_colonne] = resultat['nb_etab'] / resultat['nb_etab'].sum() * 100
    return resultat[['division_naf', nom_colonne]]

modestes = repartition_divisions("Quart 1 (25 % plus modestes)", 'part_communes_modestes')
aisees = repartition_divisions("Quart 4 (25 % plus aisees)", 'part_communes_aisees')
divisions = pd.merge(modestes, aisees, on='division_naf', how='outer')
divisions = divisions.fillna(0)   # division absente d'un groupe = 0 %
# Ecart positif = division plus presente chez les modestes ; negatif = chez les aisees
divisions['ecart_modestes_moins_aisees'] = divisions['part_communes_modestes'] - divisions['part_communes_aisees']
divisions = divisions.sort_values('ecart_modestes_moins_aisees', ascending=False)
divisions = divisions.round(2)
print("Divisions NAF plus presentes dans les communes les plus modestes (ecart en points)")
print(divisions.head(8).to_string(index=False))
print("Divisions NAF plus presentes dans les communes les plus aisees (ecart en points)")
print(divisions.tail(8).to_string(index=False))
divisions.to_csv("outputs/divisions_par_revenu.csv", sep=";", index=False)

# Graphique : Structure sectorielle de l'emploi selon le niveau de vie des communes
secteurs_revenu.plot.barh(stacked=True, figsize=(9, 5))
plt.xlabel("Part de l'emploi au lieu de travail (%)")
plt.ylabel("Quartile de niveau de vie median")
plt.title("Structure sectorielle de l'emploi selon le niveau de vie des communes")
plt.legend(loc='center left', bbox_to_anchor=(1, 0.5), fontsize=8)
enregistrer_graphique("structure_sectorielle_par_niveau_de_vie.png")

# Question : Existe-t-il une relation reciproque entre la densite de population et la densite d'etablissements dans les communes francaises ?
print("Question : Existe-t-il une relation reciproque entre la densite de population et la densite d'etablissements dans les communes francaises ?")

# a) Le lien a une date donnee (2023)
# Attention : les etablissements par km2 et la population par km2 sont divises par la meme surface ; leur correlation est forte "par construction".
# On compare donc la densite de population aux etablissements pour 1 000 habitants.
df['etab_employeurs_km2'] = df['nb_etab_employeurs'] / (df['surface_ha'] / 100)
print("Correlations de Spearman avec la densite de population")
print("  etablissements employeurs pour 1 000 habitants :", spearman(df, 'densite_pop_km2', 'etab_employeurs_1000hab'))
print("  etablissements employeurs par km2 (correlation artificielle) :", spearman(df, 'densite_pop_km2', 'etab_employeurs_km2'))
print("  taux d'activite :", spearman(df, 'densite_pop_km2', 'taux_activite'))
print("  taux d'emploi :", spearman(df, 'densite_pop_km2', 'taux_emploi'))

colonnes = ['densite_pop_km2', 'etab_employeurs_1000hab', 'taux_activite', 'taux_emploi']
med_densite = df.groupby('LIBDENS')[colonnes].median()
med_densite = med_densite.reindex(ordre_densite)
print(med_densite.round(1))

# Graphique : Densite de population et densite d'etablissements
valeur = spearman(df, 'densite_pop_km2', 'etab_employeurs_1000hab')
plt.figure(figsize=(8, 5))
plt.scatter(df['densite_pop_km2'], df['etab_employeurs_1000hab'], s=6, alpha=0.3)
plt.xscale('log')
plt.yscale('log')
plt.xlabel("Densite de population (habitants par km2, echelle log)")
plt.ylabel("Etablissements employeurs pour 1 000 habitants (echelle log)")
plt.title("Densite de population et densite d'etablissements (Spearman = {})".format(valeur))
enregistrer_graphique("densite_population_et_densite_etablissements.png")

# b) La relation dans les deux sens, dans le temps
# "Reciproque" = chacun influence l'autre :
#   sens A : beaucoup d'activite au depart -> la population augmente ensuite ?
#   sens B : beaucoup d'habitants au depart -> l'activite augmente ensuite ?
# On compare la situation de DEPART d'une variable a l'EVOLUTION de l'autre.
# Donnees de depart : onglet COM_2017 du fichier emploi.
# A savoir : cela reste une description, cela ne prouve pas une relation de cause a effet.
emploi_2017 = pd.read_excel("data/raw/base_cc_emploi_pop_active_2023_xlsx.xlsx", sheet_name="COM_2017", dtype=str)

# Les noms des colonnes de l'onglet 2017 peuvent differer un peu : on les cherche par leur debut
col_code = emploi_2017.columns[0]                                   # 1re colonne = code commune
col_pop = trouver_colonne(emploi_2017.columns, "Pop 15-64 ans")
col_emplois = trouver_colonne(emploi_2017.columns, "Emplois au LT")
print("Colonnes utilisees dans l'onglet 2017 :", col_code, "|", col_pop, "|", col_emplois)

emploi_2017 = emploi_2017[[col_code, col_pop, col_emplois]]
emploi_2017.columns = ['code_commune', 'pop_15_64_2017', 'emplois_lt_2017']
# certaines cases contiennent "nd" (non disponible) : to_numeric les transforme en valeurs manquantes (NaN) au lieu d'arreter le script
emploi_2017['pop_15_64_2017'] = pd.to_numeric(emploi_2017['pop_15_64_2017'], errors='coerce')
emploi_2017['emplois_lt_2017'] = pd.to_numeric(emploi_2017['emplois_lt_2017'], errors='coerce')
df = pd.merge(df, emploi_2017, on='code_commune', how='left', validate='one_to_one')
print("Communes sans donnees 2017 :", df['pop_15_64_2017'].isna().sum())

# Situation de depart (2017) et evolutions (en %)
df['densite_pop_2017'] = df['pop_15_64_2017'] / (df['surface_ha'] / 100)       # 15-64 ans par km2
df['emplois_1000hab_2017'] = df['emplois_lt_2017'] / df['pop_15_64_2017'] * 1000
df['evol_pop_2017_2023'] = (df['pop_15_64'] / df['pop_15_64_2017'] - 1) * 100
df['evol_emplois_2017_2023'] = (df['emplois_lt'] / df['emplois_lt_2017'] - 1) * 100

# Chaque lien : [nom affiche, situation de depart, evolution]
liens = [
    ["Sens A : emplois / hab. en 2017 -> evolution de la population 2017-2023",
     'emplois_1000hab_2017', 'evol_pop_2017_2023'],
    ["Sens B : densite de population 2017 -> evolution des emplois 2017-2023",
     'densite_pop_2017', 'evol_emplois_2017_2023'],
    ["Sens B (Urssaf) : densite de population 2017 -> evolution des etab. employeurs 2019-2025",
     'densite_pop_2017', 'evol_etab_urssaf_2019_2025'],
    ["Evolutions simultanees : population et emplois 2017-2023",
     'evol_pop_2017_2023', 'evol_emplois_2017_2023'],
]
resultats = []
for lien in liens:
    nom = lien[0]
    valeur = spearman(df, lien[1], lien[2])
    resultats.append([nom, valeur])
relation_reciproque = pd.DataFrame(resultats, columns=['Relation', 'Spearman'])
print("Correlations de Spearman (situation de depart et evolution)")
print(relation_reciproque.to_string(index=False))
relation_reciproque.to_csv("outputs/relation_reciproque.csv", sep=";", index=False)

# Mediane de l'evolution selon le quartile ("Quart") de la situation de depart
quartiles = ["Quart 1 (faible)", "Quart 2", "Quart 3", "Quart 4 (forte)"]
df['quartile_emplois_2017'] = pd.qcut(df['emplois_1000hab_2017'], 4, labels=quartiles)
df['quartile_densite_2017'] = pd.qcut(df['densite_pop_2017'], 4, labels=quartiles)

sens_a = df.groupby('quartile_emplois_2017', observed=True)['evol_pop_2017_2023'].median()
sens_a = sens_a.round(1)
sens_b = df.groupby('quartile_densite_2017', observed=True)['evol_emplois_2017_2023'].median()
sens_b = sens_b.round(1)
print("Sens A : evolution mediane de la population 15-64 ans (%) selon les emplois / hab. en 2017")
print(sens_a)
print("Sens B : evolution mediane des emplois (%) selon la densite de population en 2017")
print(sens_b)

# Graphique : Relation reciproque entre densite de population et activite (2 graphiques cote a cote)
plt.figure(figsize=(12, 4.5))

plt.subplot(1, 2, 1)   # graphique de gauche
sens_a.plot.bar(color='steelblue')
plt.axhline(0, color='grey', linewidth=0.8)
plt.xticks(rotation=0)
plt.xlabel("Emplois pour 1 000 habitants de 15-64 ans en 2017 (quartiles)")
plt.ylabel("Evolution mediane de la population 15-64 ans (%)")
plt.title("Sens A : l'activite attire-t-elle les habitants ?")

plt.subplot(1, 2, 2)   # graphique de droite
sens_b.plot.bar(color='darkorange')
plt.axhline(0, color='grey', linewidth=0.8)
plt.xticks(rotation=0)
plt.xlabel("Densite de population en 2017 (quartiles)")
plt.ylabel("Evolution mediane des emplois (%)")
plt.title("Sens B : les habitants attirent-ils l'activite ?")

plt.suptitle("Relation reciproque entre densite de population et activite (2017-2023)")
enregistrer_graphique("relation_reciproque_densite_activite.png")

titre("FIN - Tableaux et graphiques enregistres dans outputs/")