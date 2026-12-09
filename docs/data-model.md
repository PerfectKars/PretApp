# Modèle de données

Schéma validé avant l'écriture du code. Les règles métier qui l'expliquent sont dans [`rules.md`](rules.md).

## Schéma

```mermaid
erDiagram
    UTILISATEUR ||--o{ RESERVATION : "fait"
    EQUIPEMENT  ||--o{ RESERVATION : "est demandé dans"

    UTILISATEUR {
        int id PK
        string role "emprunteur | responsable"
        string nom
        string prenom
        string email UK
        string password_hash
    }

    EQUIPEMENT {
        int id PK
        string nom
        string description "peut être vide"
        bool reservable
    }

    RESERVATION {
        int id PK
        int utilisateur_id FK
        int equipement_id FK
        timestamptz debut
        timestamptz fin
        string statut "pending | approved | rejected | cancelled | collected | returned"
        timestamptz retire_le "heure réelle du retrait, vide avant"
        timestamptz rendu_le "heure réelle du retour, vide avant"
    }
```

Lecture : un utilisateur a zéro ou plusieurs réservations ; un équipement apparaît dans zéro ou plusieurs réservations ; une réservation concerne exactement un utilisateur et un équipement. La liaison « qui a quoi » vit uniquement dans `reservation`.

## Contraintes

Posées dans la base, pas seulement dans le code : la base est la dernière ligne de défense.

- Toutes les colonnes sont `NOT NULL`, sauf `equipement.description`.
- `utilisateur.email` est unique.
- `utilisateur.role` et `reservation.statut` n'acceptent que les valeurs listées ci-dessus.
- `reservation.fin > reservation.debut`.
- `retire_le` et `rendu_le` sont vides jusqu'à l'événement ; `rendu_le >= retire_le`. Le lien entre statut et dates est tenu par le code, pas par la base (limite connue).
- Clés étrangères : la suppression d'un utilisateur ou d'un équipement référencé par une réservation est refusée.

## Décisions

- **Dates en UTC** (`timestamptz`), affichage en `Europe/Paris`. Paris alterne UTC+1 et UTC+2 : un décalage fixe fausserait les dates d'hiver.
- **Heures réelles stockées, retard calculé** : `debut` et `fin` sont la période demandée, `retire_le` et `rendu_le` ce qui s'est passé, posés par le serveur.
- **Retard calculé, jamais stocké** : réservation `collected` dont `fin` est dépassée. Une valeur stockée serait fausse dès que l'heure passe.
- **Désactiver plutôt que supprimer** : `equipement.reservable = false` conserve l'historique des réservations.
- **Mot de passe** : seul un hash (Argon2id prévu) est stocké.
- **Chevauchements** : la contrainte d'exclusion `ex_reservation_periode_bloquante` (index GiST, extension `btree_gist`) interdit, pour un même équipement, deux réservations `approved` ou `collected` dont les périodes `[début, fin)` se chevauchent. Une vérification en Python ne suffirait pas : deux requêtes simultanées pourraient toutes deux trouver la place libre avant d'écrire. Alembic ne détecte pas ce type de contrainte, la migration est écrite à la main.
