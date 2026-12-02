from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.db import get_session
from app.disponibilite import changer_statut
from app.horloge import maintenant
from app.identite import utilisateur_courant
from app.models import Equipement, Reservation, Role, Statut, Utilisateur
from app.schemas import ReservationIn, ReservationOut

router = APIRouter(prefix="/reservations", tags=["Réservations"])


@router.post("", response_model=ReservationOut, status_code=status.HTTP_201_CREATED)
def demander_reservation(
    demande: ReservationIn,
    session: Annotated[Session, Depends(get_session)],
    utilisateur: Annotated[Utilisateur, Depends(utilisateur_courant)],
    heure_serveur: Annotated[datetime, Depends(maintenant)],
) -> Reservation:
    """Enregistre une demande `pending`. Ne bloque pas l'équipement : seule une
    réservation validée le fera."""
    if demande.debut < heure_serveur:
        # Même format que les erreurs Pydantic : un seul format côté client.
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "debut"),
                    "msg": "Le début ne peut pas être dans le passé",
                    "input": demande.debut.isoformat(),
                }
            ]
        )

    equipement = session.get(Equipement, demande.equipement_id)
    if equipement is None or not equipement.reservable:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Équipement introuvable")

    reservation = Reservation(
        utilisateur=utilisateur,
        equipement=equipement,
        debut=demande.debut,
        fin=demande.fin,
        statut=Statut.PENDING,
    )
    session.add(reservation)
    session.commit()
    return reservation


def _reservation_visible(
    session: Session, reservation_id: int, utilisateur: Utilisateur
) -> Reservation:
    """404 si elle n'existe pas ou n'est pas visible : un emprunteur ne doit pas
    pouvoir deviner l'existence de la réservation d'un autre."""
    reservation = session.get(Reservation, reservation_id)
    if reservation is None or (
        utilisateur.role != Role.RESPONSABLE
        and reservation.utilisateur_id != utilisateur.id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Réservation introuvable")
    return reservation


def _exiger_responsable(utilisateur: Utilisateur) -> None:
    if utilisateur.role != Role.RESPONSABLE:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Action réservée au responsable")


@router.post("/{reservation_id}/approve", response_model=ReservationOut)
def approuver_reservation(
    reservation_id: int,
    session: Annotated[Session, Depends(get_session)],
    utilisateur: Annotated[Utilisateur, Depends(utilisateur_courant)],
) -> Reservation:
    """pending → approved (responsable). 409 si l'équipement est déjà réservé."""
    _exiger_responsable(utilisateur)
    reservation = _reservation_visible(session, reservation_id, utilisateur)
    changer_statut(session, reservation, Statut.APPROVED, (Statut.PENDING,))
    return reservation


@router.post("/{reservation_id}/reject", response_model=ReservationOut)
def refuser_reservation(
    reservation_id: int,
    session: Annotated[Session, Depends(get_session)],
    utilisateur: Annotated[Utilisateur, Depends(utilisateur_courant)],
) -> Reservation:
    """pending → rejected (responsable)."""
    _exiger_responsable(utilisateur)
    reservation = _reservation_visible(session, reservation_id, utilisateur)
    changer_statut(session, reservation, Statut.REJECTED, (Statut.PENDING,))
    return reservation


@router.post("/{reservation_id}/cancel", response_model=ReservationOut)
def annuler_reservation(
    reservation_id: int,
    session: Annotated[Session, Depends(get_session)],
    utilisateur: Annotated[Utilisateur, Depends(utilisateur_courant)],
) -> Reservation:
    """pending/approved → cancelled (propriétaire ou responsable). Après le retrait,
    409 : l'équipement est sorti, seul un retour clôt le prêt."""
    reservation = _reservation_visible(session, reservation_id, utilisateur)
    changer_statut(
        session, reservation, Statut.CANCELLED, (Statut.PENDING, Statut.APPROVED)
    )
    return reservation
