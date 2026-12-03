"""Données fictives de démonstration : `python -m app.seed`."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import motdepasse
from app.db import SessionLocal
from app.models import Equipement, Role, Utilisateur

EQUIPEMENTS = [
    ("Appareil photo hybride", "Boîtier et objectif 24-70 mm, deux batteries."),
    ("Trépied vidéo", "Rotule fluide, hauteur maximale 1,6 m."),
    ("Micro-cravate sans fil", "Deux émetteurs, un récepteur USB-C."),
    ("Vidéoprojecteur portable", "Full HD, entrée HDMI, sacoche fournie."),
    ("Ordinateur portable de prêt", None),
    ("Casque de réalité virtuelle", "Ancien modèle, retiré du prêt."),
]
# Le dernier reste en base pour l'historique mais n'est plus réservable.
RETIRES = {"Casque de réalité virtuelle"}

UTILISATEURS = [
    (Role.EMPRUNTEUR, "Martin", "Alex", "alex.martin@example.test"),
    (Role.RESPONSABLE, "Durand", "Sam", "sam.durand@example.test"),
]
# Mot de passe public, valable uniquement pour ces comptes fictifs locaux.
MOT_DE_PASSE_DEMO = "demo-local-uniquement"
# Ancienne valeur des comptes créés avant l'authentification : aucun mot de passe.
HASH_INUTILISABLE = "!"


def inserer_donnees_fictives(session: Session) -> int:
    """Ajoute les lignes absentes ; relancer le script ne crée pas de doublon."""
    equipements = set(session.scalars(select(Equipement.nom)))
    existants = {u.email: u for u in session.scalars(select(Utilisateur))}
    emails = set(existants)
    hash_demo = motdepasse.hacher(MOT_DE_PASSE_DEMO)
    # Comptes fictifs déjà là sans mot de passe : ils reçoivent celui de démo.
    for email in {email for *_, email in UTILISATEURS} & emails:
        if existants[email].password_hash == HASH_INUTILISABLE:
            existants[email].password_hash = hash_demo
    nouveaux = [
        Equipement(nom=nom, description=description, reservable=nom not in RETIRES)
        for nom, description in EQUIPEMENTS
        if nom not in equipements
    ] + [
        Utilisateur(
            role=role,
            nom=nom,
            prenom=prenom,
            email=email,
            password_hash=hash_demo,
        )
        for role, nom, prenom, email in UTILISATEURS
        if email not in emails
    ]
    session.add_all(nouveaux)
    session.commit()
    return len(nouveaux)


if __name__ == "__main__":
    with SessionLocal() as session:
        print(f"{inserer_donnees_fictives(session)} ligne(s) ajoutée(s).")
