from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CONTRAINTE_DISPONIBILITE, Equipement, Reservation, Statut


class ConflitDisponibilite(HTTPException):
    """409 : l'équipement est déjà réservé sur tout ou partie de la période."""

    def __init__(self) -> None:
        super().__init__(
            status.HTTP_409_CONFLICT, "Équipement déjà réservé sur cette période"
        )


def verrouiller_equipement(session: Session, equipement_id: int) -> None:
    """`SELECT ... FOR UPDATE` : jusqu'au commit ou rollback, une autre transaction
    qui demande le même verrou attend. Les décisions sur un même équipement passent
    ainsi l'une après l'autre."""
    session.execute(
        select(Equipement.id).where(Equipement.id == equipement_id).with_for_update()
    )


def approuver(session: Session, reservation: Reservation) -> None:
    """Passe la réservation à `approved` et valide la transaction.

    Aucune recherche préalable de conflit : la contrainte d'exclusion fait autorité.
    Les transitions autorisées sont à vérifier par l'appelant.
    """
    verrouiller_equipement(session, reservation.equipement_id)
    reservation.statut = Statut.APPROVED
    try:
        session.commit()
    except IntegrityError as erreur:
        # La transaction a échoué : l'annuler avant tout autre usage de la session.
        session.rollback()
        if erreur.orig.diag.constraint_name == CONTRAINTE_DISPONIBILITE:
            raise ConflitDisponibilite from None
        raise
