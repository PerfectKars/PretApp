# PretApp

Application de prêt de matériel pour une association ou un club étudiant : demande, validation, retrait, retour et suivi des retards. Projet personnel commencé le 12 octobre 2026, sans commanditaire ni utilisateurs réels, avec des données fictives uniquement. Développement accompagné par un assistant IA.

## Fonctionnalités

| Qui | Peut |
| --- | --- |
| Visiteur | consulter le catalogue, créer un compte emprunteur |
| Emprunteur | demander un équipement sur une période, suivre et annuler ses réservations |
| Responsable | voir toutes les réservations, les valider, les refuser, les annuler, enregistrer retraits et retours |

Cycle d'une réservation :

| Depuis | Vers | Qui |
| --- | --- | --- |
| `pending` (en attente) | `approved` ou `rejected` | responsable |
| `pending`, `approved` | `cancelled` | propriétaire ou responsable |
| `approved` | `collected` (retiré) | responsable, pendant la période |
| `collected` | `returned` (rendu) | responsable |

Les règles complètes sont dans [docs/rules.md](docs/rules.md), le modèle de données dans [docs/data-model.md](docs/data-model.md).

## Architecture

```
navigateur ── React / TypeScript (Vite) ── /api ──> FastAPI ── SQLAlchemy ──> PostgreSQL 17
```

- **Le serveur décide.** L'interface masque les boutons inutiles pour le confort ; l'API vérifie à chaque requête l'identité, le rôle, la propriété et la transition demandée. L'heure utilisée est toujours celle du serveur.
- **La base garantit la disponibilité.** Une contrainte d'exclusion PostgreSQL interdit deux réservations `approved` ou `collected` du même équipement sur des périodes qui se chevauchent, même si deux requêtes arrivent en même temps ; l'API répond 409. Les périodes sont `[début, fin)` : 10 h–12 h et 12 h–14 h sont compatibles.
- **Les changements d'état sont sérialisés.** L'équipement est verrouillé (`SELECT … FOR UPDATE`) puis le statut relu, pour que deux décisions ou deux retraits simultanés ne s'écrasent pas.
- **Authentification.** Mots de passe hachés en Argon2id. Jeton aléatoire opaque valable 8 heures, envoyé en `Authorization: Bearer` ; le serveur n'en garde que l'empreinte SHA-256 et peut le révoquer à la déconnexion.
- **Le retard est calculé** à chaque lecture (prêt en cours dont la fin est dépassée), jamais stocké.

L'interface Vite relaie `/api/…` vers l'API : une seule origine pour le navigateur, donc pas de CORS. La documentation interactive de l'API est sur http://localhost:8000/docs.

## Lancer avec Docker Compose

Prérequis : Docker Engine et le plugin Compose.

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.seed
```

Ouvrir http://localhost:5173. Comptes fictifs, mot de passe `demo-local-uniquement` :

| E-mail | Rôle |
| --- | --- |
| `alex.martin@example.test` | emprunteur |
| `sam.durand@example.test` | responsable |

Arrêt : `docker compose down` ; les données restent dans le volume (`-v` les efface). C'est un environnement de développement, pas un déploiement de production.

## Développer sans conteneur pour l'API et l'interface

Prérequis : Python 3.14, Node 24 LTS et npm. Seule la base tourne dans Docker. Depuis la racine :

```bash
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
docker compose up -d db
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/python -m app.seed
../.venv/bin/python -m uvicorn app.main:app --reload
```

Dans un second terminal :

```bash
cd frontend
npm ci
npm run dev
```

Le backend lit `DATABASE_URL` dans l'environnement ; sans variable, il utilise l'adresse locale de `.env.example`. `/health` ne dépend pas de PostgreSQL : elle mesure uniquement la vie de l'API.

## Vérifier

```bash
.venv/bin/ruff check backend
.venv/bin/ruff format --check backend
cd backend && ../.venv/bin/python -m pytest
```

Depuis `frontend` :

```bash
npm run lint
npm run format:check
npm run build
```

Les tests demandent PostgreSQL (`docker compose up -d db`). Ils utilisent une base séparée, `pretapp_test` (`TEST_DATABASE_URL` pour en choisir une autre), reconstruite par les migrations à chaque lancement ; chaque test est annulé à la fin. Ils couvrent :

- le parcours complet par l'API, de l'inscription au retour ;
- les conflits de réservation et les retraits simultanés, sur deux connexions réelles ;
- la matrice des droits (route × profil), avec un garde-fou si une route est ajoutée sans identité ;
- les contraintes de la base et l'accord entre modèles et migrations.

La CI (GitHub Actions) rejoue ces vérifications et refait l'installation Docker Compose sur une machine vierge.

## Limites

- Catalogue en lecture seule : pas d'écran ni de route pour ajouter ou retirer un équipement. Aucun écran pour créer un responsable.
- Retrait impossible avant le début ou après la fin de la période ; une réservation non retirée reste `approved`. Valider une période déjà passée n'est pas refusé.
- Pas de limitation des tentatives de connexion, pas de confirmation d'e-mail ; l'inscription révèle qu'une adresse existe (409).
- Jeton conservé dans `sessionStorage`, donc lisible par un script injecté (XSS).
- Pas de pagination ni de filtre sur les réservations.
- Dates affichées à l'heure de Paris mais saisies à l'heure de l'appareil. Certains messages de conflit citent le statut en anglais. L'annulation ne demande pas de confirmation.
- Pas de tests automatisés de l'interface ni d'audit d'accessibilité.
- Pas de configuration de production (HTTPS, serveur de fichiers statiques, sauvegardes).
- Hors périmètre : paiements, mobile, multi-associations, e-mails.

## Dépendances

Versions exactes verrouillées, dépendances transitives comprises.

- Python : modifier `backend/requirements.in` ou `requirements-dev.in`, puis régénérer les `.txt` (ne pas les éditer à la main) :

  ```bash
  cd backend
  ../.venv/bin/pip-compile --strip-extras requirements.in
  ../.venv/bin/pip-compile --strip-extras requirements-dev.in
  ```

- JavaScript : `npm install <paquet>` met à jour `package-lock.json` ; `npm ci` installe exactement ce qu'il contient.

## Organisation

- `backend/app` : API ; `backend/migrations` : schéma ; `backend/tests` : tests.
- `frontend/src` : interface (`api.ts` regroupe les appels).
- `compose.yaml` : environnement local.
