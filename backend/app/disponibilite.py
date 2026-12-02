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


class TransitionInterdite(HTTPException):
    """409 : le statut actuel de la réservation n'autorise pas cette action."""

    def __init__(self, statut: str) -> None:
        super().__init__(
            status.HTTP_409_CONFLICT, f"Action impossible : réservation {statut}"
        )


def verrouiller_et_relire(
    session: Session, reservation: Reservation, autorises: tuple[Statut, ...]
) -> None:
    """Verrouille l'équipement, puis relit la réservation.

    La relecture vient **après** le verrou : si une autre transaction l'a annulée ou
    décidée entre-temps, on voit son résultat et non l'état périmé lu avant
    l'attente. Sans cela, une annulation et une validation simultanées pourraient
    s'écraser.
    """
    verrouiller_equipement(session, reservation.equipement_id)
    session.refresh(reservation)
    if reservation.statut not in autorises:
        session.rollback()  # libère le verrou
        raise TransitionInterdite(reservation.statut)


def changer_statut(
    session: Session,
    reservation: Reservation,
    nouveau: Statut,
    autorises: tuple[Statut, ...],
) -> None:
    """Applique une transition autorisée et valide la transaction.

    Aucune recherche préalable de conflit : la contrainte d'exclusion fait autorité.
    """
    verrouiller_et_relire(session, reservation, autorises)
    reservation.statut = nouveau
    try:
        session.commit()
    except IntegrityError as erreur:
        # La transaction a échoué : l'annuler avant tout autre usage de la session.
        session.rollback()
        if erreur.orig.diag.constraint_name == CONTRAINTE_DISPONIBILITE:
            raise ConflitDisponibilite from None
        raise


def approuver(session: Session, reservation: Reservation) -> None:
    changer_statut(session, reservation, Statut.APPROVED, (Statut.PENDING,))
