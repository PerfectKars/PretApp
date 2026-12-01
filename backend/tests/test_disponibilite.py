from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.disponibilite import ConflitDisponibilite, approuver
from app.models import (
    CONTRAINTE_DISPONIBILITE,
    Equipement,
    Reservation,
    Role,
    Statut,
    Utilisateur,
)

DIX_HEURES = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
HEURE = timedelta(hours=1)


@pytest.fixture
def emprunteur(session: Session) -> Utilisateur:
    utilisateur = Utilisateur(
        role=Role.EMPRUNTEUR,
        nom="Martin",
        prenom="Alex",
        email="alex.martin@example.test",
        password_hash="!",
    )
    session.add(utilisateur)
    session.flush()
    return utilisateur


@pytest.fixture
def equipement(session: Session) -> Equipement:
    equipement = Equipement(nom="Trépied")
    session.add(equipement)
    session.flush()
    return equipement


def _ajouter(
    session: Session,
    utilisateur: Utilisateur,
    equipement: Equipement,
    debut: datetime,
    fin: datetime,
    statut: Statut,
) -> Reservation:
    reservation = Reservation(
        utilisateur=utilisateur,
        equipement=equipement,
        debut=debut,
        fin=fin,
        statut=statut,
    )
    session.add(reservation)
    session.flush()
    return reservation


@pytest.mark.parametrize("statut", [Statut.APPROVED, Statut.COLLECTED])
@pytest.mark.parametrize(
    ("debut", "fin"),
    [
        (DIX_HEURES, DIX_HEURES + 2 * HEURE),  # identique
        (DIX_HEURES + HEURE, DIX_HEURES + 3 * HEURE),  # commence pendant
        (DIX_HEURES - HEURE, DIX_HEURES + HEURE),  # finit pendant
        (DIX_HEURES - HEURE, DIX_HEURES + 3 * HEURE),  # englobe
    ],
    ids=["identique", "commence-pendant", "finit-pendant", "englobe"],
)
def test_chevauchement_bloquant_refuse(
    session: Session,
    emprunteur: Utilisateur,
    equipement: Equipement,
    statut: Statut,
    debut: datetime,
    fin: datetime,
) -> None:
    _ajouter(
        session,
        emprunteur,
        equipement,
        DIX_HEURES,
        DIX_HEURES + 2 * HEURE,
        Statut.APPROVED,
    )
    with pytest.raises(IntegrityError, match=CONTRAINTE_DISPONIBILITE):
        _ajouter(session, emprunteur, equipement, debut, fin, statut)


@pytest.mark.parametrize("decalage", [-2 * HEURE, 2 * HEURE], ids=["avant", "apres"])
def test_periodes_adjacentes_acceptees(
    session: Session,
    emprunteur: Utilisateur,
    equipement: Equipement,
    decalage: timedelta,
) -> None:
    """10 h-12 h et 12 h-14 h ne se chevauchent pas : la fin est exclue."""
    for debut in (DIX_HEURES, DIX_HEURES + decalage):
        _ajouter(
            session,
            emprunteur,
            equipement,
            debut,
            debut + 2 * HEURE,
            Statut.APPROVED,
        )


@pytest.mark.parametrize(
    "statut",
    [Statut.PENDING, Statut.REJECTED, Statut.CANCELLED, Statut.RETURNED],
)
def test_statut_non_bloquant_accepte(
    session: Session,
    emprunteur: Utilisateur,
    equipement: Equipement,
    statut: Statut,
) -> None:
    fin = DIX_HEURES + HEURE
    _ajouter(session, emprunteur, equipement, DIX_HEURES, fin, Statut.APPROVED)
    _ajouter(session, emprunteur, equipement, DIX_HEURES, fin, statut)


def test_autre_equipement_accepte(
    session: Session, emprunteur: Utilisateur, equipement: Equipement
) -> None:
    autre = Equipement(nom="Projecteur")
    session.add(autre)
    for cible in (equipement, autre):
        _ajouter(
            session,
            emprunteur,
            cible,
            DIX_HEURES,
            DIX_HEURES + HEURE,
            Statut.APPROVED,
        )


def _deux_demandes(
    session: Session, utilisateur: Utilisateur, equipement: Equipement
) -> tuple[Reservation, Reservation]:
    premiere, seconde = (
        _ajouter(
            session,
            utilisateur,
            equipement,
            DIX_HEURES,
            DIX_HEURES + HEURE,
            Statut.PENDING,
        )
        for _ in range(2)
    )
    # `commit` : le rollback d'`approuver` ne doit pas effacer la préparation.
    session.commit()
    return premiere, seconde


def test_approbation_d_une_periode_libre(
    session: Session, emprunteur: Utilisateur, equipement: Equipement
) -> None:
    premiere, _ = _deux_demandes(session, emprunteur, equipement)

    approuver(session, premiere)

    session.refresh(premiere)
    assert premiere.statut == Statut.APPROVED


def test_seconde_approbation_en_conflit(
    session: Session, emprunteur: Utilisateur, equipement: Equipement
) -> None:
    premiere, seconde = _deux_demandes(session, emprunteur, equipement)
    approuver(session, premiere)

    with pytest.raises(ConflitDisponibilite) as erreur:
        approuver(session, seconde)

    assert erreur.value.status_code == 409
    # Après le rollback, la session reste utilisable et la demande est intacte.
    session.refresh(seconde)
    assert seconde.statut == Statut.PENDING


def test_autre_violation_non_traduite(
    session: Session, emprunteur: Utilisateur, equipement: Equipement
) -> None:
    """Seule la contrainte de disponibilité devient un 409."""
    premiere, _ = _deux_demandes(session, emprunteur, equipement)
    premiere.fin = premiere.debut

    with pytest.raises(IntegrityError, match="ck_reservation_fin_apres_debut"):
        approuver(session, premiere)
