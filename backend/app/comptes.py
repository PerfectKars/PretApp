from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import motdepasse
from app.db import get_session
from app.horloge import maintenant
from app.identite import connexion_courante, ouvrir_session, utilisateur_courant
from app.models import Role, SessionConnexion, Utilisateur
from app.schemas import ConnexionIn, InscriptionIn, JetonOut, UtilisateurOut

router = APIRouter(tags=["Comptes"])

# Même message pour e-mail inconnu et mauvais mot de passe.
IDENTIFIANTS_INVALIDES = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "E-mail ou mot de passe incorrect",
    headers={"WWW-Authenticate": "Bearer"},
)


@router.post("/comptes", response_model=UtilisateurOut, status_code=201)
def creer_compte(
    demande: InscriptionIn, session: Annotated[Session, Depends(get_session)]
) -> Utilisateur:
    """Inscription publique : le rôle est toujours `emprunteur`. Un responsable
    se crée hors de l'API (base de données), jamais depuis un formulaire."""
    utilisateur = Utilisateur(
        role=Role.EMPRUNTEUR,
        nom=demande.nom,
        prenom=demande.prenom,
        email=demande.email,
        password_hash=motdepasse.hacher(demande.mot_de_passe),
    )
    session.add(utilisateur)
    try:
        # flush et non commit : la contrainte UNIQUE tranche, même si deux
        # inscriptions arrivent en même temps avec le même e-mail.
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Adresse déjà utilisée") from None
    session.commit()
    return utilisateur


@router.post("/connexion", response_model=JetonOut)
def se_connecter(
    demande: ConnexionIn,
    session: Annotated[Session, Depends(get_session)],
    heure_serveur: Annotated[datetime, Depends(maintenant)],
) -> JetonOut:
    utilisateur = session.scalar(
        select(Utilisateur).where(Utilisateur.email == demande.email)
    )
    hash_stocke = utilisateur.password_hash if utilisateur else None
    if (
        not motdepasse.verifier(demande.mot_de_passe, hash_stocke)
        or utilisateur is None
    ):
        raise IDENTIFIANTS_INVALIDES
    if motdepasse.a_rehacher(utilisateur.password_hash):
        utilisateur.password_hash = motdepasse.hacher(demande.mot_de_passe)
    # Ménage au passage : les connexions expirées de cet utilisateur disparaissent.
    session.execute(
        delete(SessionConnexion).where(
            SessionConnexion.utilisateur_id == utilisateur.id,
            SessionConnexion.expire_le <= heure_serveur,
        )
    )
    jeton, connexion = ouvrir_session(session, utilisateur, heure_serveur)
    session.commit()
    return JetonOut(access_token=jeton, expire_le=connexion.expire_le)


@router.post("/deconnexion", status_code=status.HTTP_204_NO_CONTENT)
def se_deconnecter(
    connexion: Annotated[SessionConnexion, Depends(connexion_courante)],
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    """Supprime la session côté serveur : le jeton cesse de marcher tout de suite
    (avantage sur un jeton signé autonome, qu'on ne peut pas révoquer)."""
    session.delete(connexion)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/moi", response_model=UtilisateurOut)
def moi(
    utilisateur: Annotated[Utilisateur, Depends(utilisateur_courant)],
) -> Utilisateur:
    return utilisateur
