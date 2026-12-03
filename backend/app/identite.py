import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.horloge import maintenant
from app.models import SessionConnexion, Utilisateur

NON_IDENTIFIE = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "Identification requise",
    headers={"WWW-Authenticate": "Bearer"},
)

# Durée absolue : la session ne se prolonge pas à l'usage, il faut se reconnecter.
DUREE_SESSION = timedelta(hours=8)

# auto_error=False : l'erreur est produite ici, avec notre message et un 401.
_schema_bearer = HTTPBearer(auto_error=False)


def empreinte(jeton: str) -> str:
    """SHA-256 suffit pour un jeton aléatoire de 256 bits (pas de dictionnaire à
    attaquer, contrairement à un mot de passe), et garde la recherche rapide."""
    return hashlib.sha256(jeton.encode()).hexdigest()


def ouvrir_session(
    session: Session, utilisateur: Utilisateur, heure_serveur: datetime
) -> tuple[str, SessionConnexion]:
    """Crée une connexion et renvoie le jeton en clair : seule occasion de le voir."""
    jeton = secrets.token_urlsafe(32)
    connexion = SessionConnexion(
        utilisateur=utilisateur,
        jeton_hash=empreinte(jeton),
        cree_le=heure_serveur,
        expire_le=heure_serveur + DUREE_SESSION,
    )
    session.add(connexion)
    session.flush()
    return jeton, connexion


def connexion_courante(
    session: Annotated[Session, Depends(get_session)],
    heure_serveur: Annotated[datetime, Depends(maintenant)],
    identifiants: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_schema_bearer)
    ],
) -> SessionConnexion:
    if identifiants is None:
        raise NON_IDENTIFIE
    connexion = session.scalar(
        select(SessionConnexion).where(
            SessionConnexion.jeton_hash == empreinte(identifiants.credentials)
        )
    )
    # Même réponse pour jeton inconnu et jeton expiré : rien à apprendre au client.
    if connexion is None or connexion.expire_le <= heure_serveur:
        raise NON_IDENTIFIE
    return connexion


def utilisateur_courant(
    connexion: Annotated[SessionConnexion, Depends(connexion_courante)],
) -> Utilisateur:
    """Seul point qui répond à « qui fait la requête ? » : les routes en dépendent
    sans connaître le mécanisme (c'était déjà vrai de l'accès provisoire)."""
    return connexion.utilisateur
