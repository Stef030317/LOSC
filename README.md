# Page LOSC Lille : mise à jour automatique avec GitHub

Ce dépôt contient une page de supporter du LOSC (calendrier, résultats, classements
Ligue 1 et Ligue des Champions, meilleurs buteurs, tendances) et un petit programme
que GitHub fait tourner tout seul **deux fois par jour** (vers 12h15 et 23h30, heure de Paris).
Il relit les données sur foot-direct.com, met à jour `data.json`, et la page se met
à jour en une minute. Personne n'a besoin d'y toucher.

## Ce qu'il y a dans le dépôt

| Fichier | Rôle |
|---|---|
| `index.html` | La page elle-même (ne pas modifier pour les mises à jour) |
| `data.json` | Les données : matchs, scores, classements, buteurs |
| `scripts/update_data.py` | Le programme qui va chercher les nouvelles données |
| `.github/workflows/update.yml` | Dit à GitHub quand lancer le programme |
| `requirements.txt` | Les outils dont le programme a besoin |

## Mise en ligne (une seule fois)

1. **Settings** → **Actions** → **General** → *Workflow permissions* :
   **Read and write permissions** → **Save**.
2. **Settings** → **Pages** → *Source* : **Deploy from a branch**, branche **main**,
   dossier **/ (root)** → **Save**. L'adresse s'affiche après une ou deux minutes,
   du type `https://votre-nom.github.io/LOSC/`.
3. Onglet **Actions** → **Mise à jour LOSC** → **Run workflow**. Ce bouton sert
   aussi de bouton « mettre à jour maintenant ».

## Sources des données

- **foot-direct.com** : page de l'équipe (`https://www.foot-direct.com/equipe/losc`)
  pour le calendrier et les scores, pages de match pour la compétition de chaque
  rencontre (15 pages au plus par exécution : le calendrier se complète en deux ou
  trois exécutions), classements de Ligue 1 et de Ligue des Champions, classements
  des buteurs.
- **TheSportsDB** (clé publique gratuite) : complète les scores manquants si
  foot-direct.com est indisponible.

Si une source est en panne, `data.json` n'est pas modifié : la page garde ses
dernières données valides.

## Réglages utiles

- **Nouvelle saison** : changez `SAISON: "2026"` en `"2027"` dans
  `.github/workflows/update.yml`.
- **Heures de mise à jour** : lignes `cron:` du même fichier (heures en UTC :
  ajouter 1 h pour Paris en hiver, 2 h en été).
- **Changement de compétition européenne** (Ligue Europa, Ligue Conférence) :
  adaptez `CLASSEMENT_UCL_URL` et `BUTEURS` dans `scripts/update_data.py`.

GitHub met la programmation en pause après 60 jours sans activité dans le dépôt :
un clic sur **Enable workflow** dans l'onglet Actions la relance.

Page non officielle, réalisée par un supporter.
