# PretApp

Projet personnel **en cours**, commencé le 12 octobre 2026. Application de prêts de matériel pour une association ou un club étudiant, sans commanditaire ni utilisateurs réels. Démonstrations avec données fictives. Développement accompagné par un assistant IA.

## État actuel

Socle en place : API FastAPI `/health` testée, interface React/TypeScript connectée via le proxy Vite, Ruff, ESLint, Prettier, CI GitHub Actions et Docker Compose. Schéma PostgreSQL créé par une migration Alembic (modèles SQLAlchemy, contraintes décrites dans `docs/data-model.md`). Catalogue en lecture seule : `GET /equipements` et `GET /equipements/{id}`, alimenté par des données fictives. Demande de réservation : `POST /reservations` enregistre une demande `pending` après validation des dates (fuseau obligatoire, début non passé, fin après le début, 30 jours au plus) et de l'équipement. Disponibilité : PostgreSQL refuse deux réservations `approved` ou `collected` du même équipement dont les périodes se chevauchent ; l'approbation traduit ce refus en 409. Décisions : `POST /reservations/{id}/approve`, `/reject` (responsable) et `/cancel` (propriétaire ou responsable) appliquent les transitions de `docs/rules.md` ; une transition interdite renvoie 409, une réservation d'un autre emprunteur 404. L'équipement est verrouillé puis le statut relu, pour que deux décisions simultanées ne s'écrasent pas. Comptes : inscription, connexion et déconnexion par jeton à durée limitée. Permissions : `GET /reservations` renvoie ses propres réservations (emprunteur) ou toutes (responsable) ; seul un emprunteur peut faire une demande (403 pour un responsable) ; le rôle et le filtre viennent toujours du serveur. Une matrice testée couvre chaque route et chaque profil, et un garde-fou fait échouer les tests si une route est ajoutée sans identité. Interface : connexion et inscription, catalogue, demande, suivi et annulation de ses réservations, décisions du responsable, retrait et retour avec dates réelles, mention « En retard ». Retrait et retour : `POST /reservations/{id}/collect` et `/return` (responsable seulement) ; l'heure est celle du serveur, le retrait n'est possible qu'entre le début et la fin de la période, et un équipement non rendu ne peut pas être retiré à nouveau, même par une période suivante. Le retard est calculé à chaque lecture (prêt en cours dont la fin est dépassée), jamais stocké, et n'empêche pas le retour. Limites : le retrait ne peut pas précéder le début ni suivre la fin de la période demandée (une réservation non retirée à temps reste `approved`) ; pas de tests d'interface.

### Interface

Un visiteur consulte le catalogue ; un emprunteur demande, suit et annule ses réservations ; un responsable les voit toutes, les valide, les refuse ou les annule. Les boutons affichés dépendent du rôle et du statut, pour le confort seulement : le serveur revérifie chaque action. Chargements, erreurs de l'API et conflits (409) sont affichés ; une session refusée (401) ramène à la connexion. Les champs ont un libellé, les confirmations et les erreurs sont annoncées aux lecteurs d’écran (`role="status"` et `role="alert"`) et le focus clavier reste visible.

Le jeton est conservé dans `sessionStorage` (perdu à la fermeture de l'onglet). Les dates sont affichées à l'heure de Paris, mais la saisie est lue à l'heure de l'appareil : les deux ne coïncident que sur un appareil réglé sur Paris. Pas de tests automatisés de l'interface ni d'audit d'accessibilité.

### Comptes et sessions

`POST /comptes` crée un compte **emprunteur** (nom, prénom, e-mail, mot de passe de 12 à 128 caractères) ; un champ `role` est refusé, un responsable se crée hors de l'API. Les mots de passe sont hachés en Argon2id (`argon2-cffi`), jamais stockés ni renvoyés. `POST /connexion` renvoie un jeton opaque aléatoire valable 8 heures (durée absolue) ; il se présente dans l'en-tête `Authorization: Bearer <jeton>`. Le serveur ne conserve que l'empreinte SHA-256 du jeton, dans la table `session_connexion` : `POST /deconnexion` le révoque aussitôt, et `GET /moi` renvoie le compte connecté. Un jeton inconnu, expiré ou absent donne 401, comme un mauvais mot de passe (même message pour e-mail inconnu).

Toute l'identification passe par la dépendance `utilisateur_courant` (`backend/app/identite.py`). Limites connues : pas de limitation des tentatives de connexion, pas de confirmation d'e-mail, inscription qui révèle qu'une adresse existe (409), jeton à conserver côté client sans cookie `HttpOnly`. Toutes les dépendances sont verrouillées (`package-lock.json`, `requirements*.txt`).

Comptes fictifs après `python -m app.seed` (mot de passe `demo-local-uniquement`, local uniquement) : `alex.martin@example.test` (emprunteur) et `sam.durand@example.test` (responsable).

## Lancer en local

Prérequis : Python 3.14, Node 24 LTS et npm. Python 3.14 utilise Pydantic v2. Node 26 détecté dans l'environnement initial ; Node 24 retenu pour CI et conteneurs.

Depuis la racine :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
cp .env.example .env
cd backend
../.venv/bin/python -m uvicorn app.main:app --reload
```

Dans un autre terminal, depuis la racine :

```bash
cd frontend
npm ci
npm run format
npm run dev
```

Ouvrir http://localhost:5173 : l'écran de connexion et le catalogue apparaissent (le catalogue et les comptes demandent PostgreSQL, voir plus bas). API : http://localhost:8000/health, documentation : http://localhost:8000/docs. Vite transmet `/api/health` à `/health` : même origine pour le navigateur, sans configuration CORS inutile. Le frontend affiche les erreurs HTTP et signale une indisponibilité après cinq secondes.

L'application a besoin de PostgreSQL ; le plus simple est de lancer uniquement la base avec Docker, puis de créer le schéma et les données fictives, depuis `backend` :

```bash
docker compose up -d db
../.venv/bin/alembic upgrade head
../.venv/bin/python -m app.seed
```

`alembic upgrade head` applique toutes les migrations ; `alembic downgrade -1` annule la dernière. Le script de données fictives peut être relancé sans créer de doublon. Le backend lit `DATABASE_URL` dans l'environnement ; sans variable, il utilise l'adresse locale de `.env.example`. `/health` ne dépend pas de PostgreSQL : cette route mesure uniquement la vie de l'API.

## Docker Compose (développement)

Avec Docker Engine et le plugin Compose installés :

```bash
cp .env.example .env
docker compose config --quiet
docker compose up --build
```

Dans un autre terminal, au premier lancement :

```bash
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.seed
```

Mêmes adresses que ci-dessus. Les trois services sont backend, frontend et PostgreSQL 17 ; la base attendue est saine avant démarrage du backend. Frontend servi par Vite pour le développement, pas un déploiement de production. Identifiants de démonstration uniquement. Arrêt : `docker compose down` ; les données restent dans le volume. Ne pas ajouter `-v` si l'on veut conserver les données.

## Vérifier

```bash
.venv/bin/ruff check backend
.venv/bin/ruff format --check backend
cd backend
../.venv/bin/python -m pytest
```

Depuis `frontend` :

```bash
npm run lint
npm run format:check
npm run build
```

Les tests ont besoin de PostgreSQL (`docker compose up -d db`). Ils utilisent une base séparée, `pretapp_test`, créée si besoin et remise à zéro par les migrations à chaque lancement ; chaque test est annulé à la fin (transaction). `TEST_DATABASE_URL` permet de choisir une autre base. Ils vérifient `/health`, le catalogue, les contraintes de la base, l'accord entre modèles et migrations, et les conflits de réservation, y compris entre deux transactions simultanées sur deux connexions. La compilation TypeScript et le build vérifient le frontend ; le parcours visuel et les erreurs restent à vérifier manuellement. La CI reprend ces commandes.

## Dépendances

Les versions exactes sont verrouillées, dépendances transitives comprises, pour que chaque installation (poste, CI, Docker) soit identique.

- Python : les dépendances directes se modifient dans `backend/requirements.in` (production) et `backend/requirements-dev.in` (outils de développement). Les fichiers `.txt` sont générés avec pip-tools, ne pas les éditer à la main :

  ```bash
  cd backend
  ../.venv/bin/pip-compile --strip-extras requirements.in
  ../.venv/bin/pip-compile --strip-extras requirements-dev.in
  ```

- JavaScript : `npm install <paquet>` met à jour `package-lock.json` ; `npm ci` installe exactement ce qu'il contient.

## Organisation

- `backend/app` : API ; `backend/tests` : tests pytest.
- `frontend/src` : interface React (`api.ts` regroupe les appels) ; `compose.yaml` : environnement local.
- [Règles métier proposées](docs/rules.md).
- Hors périmètre : paiements, mobile, IA, multi-associations, emails et cloud complexe.

## Sources officielles consultées le 8 octobre 2026

- [FastAPI : versions et Python 3.14](https://fastapi.tiangolo.com/release-notes/)
- [Vite 7 : Node requis](https://vite.dev/blog/announcing-vite7)
- [Versions React](https://react.dev/versions), [Node LTS](https://nodejs.org/en/about/previous-releases)
- [SQLAlchemy 2 et Psycopg 3](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html)
- [Versions SQLAlchemy](https://www.sqlalchemy.org/download.html), [Alembic](https://alembic.sqlalchemy.org/en/latest/front.html)
- [Installation Psycopg](https://www.psycopg.org/psycopg3/docs/basic/install.html), [Ruff](https://docs.astral.sh/ruff/installation/)
- [PostgreSQL : intervalles et exclusion](https://www.postgresql.org/docs/17/rangetypes.html)

Ces sources étayent les familles compatibles ; les patches et leur résolution complète restent à confirmer par installation et tests.
