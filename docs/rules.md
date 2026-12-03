# Règles proposées avant implémentation

Règles métier retenues avant implémentation. Elles guident le modèle de données (voir [`data-model.md`](data-model.md)) et seront précisées au fil du développement.

- Un équipement représente un exemplaire physique, sans quantité multiple.
- Dates avec fuseau obligatoire, normalisées UTC. Affichage Europe/Paris. Intervalles `[début, fin)` : début inclus, fin exclue ; deux périodes adjacentes sont compatibles. Début >= heure serveur à la demande et fin > début ; pas de réservation rétroactive. Tests avec horloge contrôlée. Durée maximale proposée : 30 jours.
- Statuts : pending, approved, rejected, cancelled, collected, returned.
- pending ne bloque pas : plusieurs demandes peuvent coexister. approved et collected bloquent les périodes qui se chevauchent. rejected, cancelled et returned ne bloquent pas. La décision responsable revérifie toujours la disponibilité.
- Transitions : pending → approved/rejected (responsable) ; pending/approved → cancelled (propriétaire ou responsable, avant retrait) ; approved → collected (responsable, à partir du début et avant la fin) ; collected → returned (responsable). Terminaux : rejected, cancelled, returned. Pas d'édition des dates : annuler puis redemander.
- Retrait refusé si l'équipement est déjà physiquement sorti, même avec une période antérieure expirée. Un retard n'annule jamais automatiquement un prêt ni ne force un retour.
- Retard calculé : collected et heure serveur > fin ; pas un statut supplémentaire. Une réservation future peut exister pendant un prêt qui deviendra en retard ; son retrait sera bloqué jusqu'au retour réel. Cette limite est explicitée à l'utilisateur.
- Emprunteur : catalogue, ses demandes et son historique. Responsable : décisions, retraits, retours et historique global. Aucun rôle privilégié accepté depuis un formulaire public.
- Réponse 422 pour données invalides, 401 pour absence d'identité, 403 pour action interdite, 404 pour ressource absente ou non visible, 409 pour conflit métier. Erreurs sans détails internes ni mots de passe.

## Concurrence prévue

PostgreSQL fait autorité : contrainte d'exclusion GiST combinant équipement et `tstzrange` pour approved/collected, via `btree_gist`. Transactions pour les changements d'état ; verrou sur l'équipement lors du retrait pour empêcher deux sorties simultanées. Toutes les actions concernées suivent le même ordre de verrouillage. Une violation traduit un conflit 409 après rollback. Test avec deux connexions PostgreSQL et transactions réellement concurrentes ; SQLite ne valide pas cette garantie.

## Sécurité

- Mots de passe : Argon2id via `argon2-cffi` (paramètres par défaut, sel inclus dans le hash), longueur 12 à 128. Un hash illisible ou absent ne correspond jamais et coûte le même temps de calcul qu'un vrai, pour ne pas révéler les comptes par la durée de réponse.
- Session : jeton aléatoire de 256 bits (`secrets.token_urlsafe`), transmis en `Authorization: Bearer`, stocké côté serveur sous forme d'empreinte SHA-256 avec une date d'expiration absolue de 8 heures. Déconnexion = suppression de la ligne (révocation immédiate). Sans cookie, il n'y a pas de CSRF à traiter ; en contrepartie le client doit garder le jeton lui-même, donc une faille XSS le rendrait lisible.
- Inscription publique : toujours emprunteur ; un champ `role` est refusé en 422. Aucun mot de passe ni jeton dans les réponses, les logs ou Git.
- Validation serveur, permissions par action (voir ci-dessus).
