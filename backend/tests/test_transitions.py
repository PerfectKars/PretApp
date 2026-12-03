from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Equipement, Reservation, Role, Statut, Utilisateur

DEBUT = datetime(2026, 11, 2, 10, tzinfo=UTC)


def _utilisateur(session: Session, role: Role, email: str) -> Utilisateur:
    utilisateur = Utilisateur(
        role=role, nom="N", prenom="P", email=email, password_hash="!"
    )
    session.add(utilisateur)
    session.flush()
    return utilisateur


@pytest.fixture
def emprunteur(session: Session) -> Utilisateur:
    return _utilisateur(session, Role.EMPRUNTEUR, "e1@example.test")


@pytest.fixture
def autre_emprunteur(session: Session) -> Utilisateur:
    return _utilisateur(session, Role.EMPRUNTEUR, "e2@example.test")


@pytest.fixture
def responsable(session: Session) -> Utilisateur:
    return _utilisateur(session, Role.RESPONSABLE, "r@example.test")


@pytest.fixture
def equipement(session: Session) -> Equipement:
    equipement = Equipement(nom="Trépied")
    session.add(equipement)
    session.flush()
    return equipement


def _reservation(
    session: Session,
    proprietaire: Utilisateur,
    equipement: Equipement,
    statut: Statut = Statut.PENDING,
    decalage: timedelta = timedelta(0),
) -> Reservation:
    reservation = Reservation(
        utilisateur=proprietaire,
        equipement=equipement,
        debut=DEBUT + decalage,
        fin=DEBUT + decalage + timedelta(hours=2),
        statut=statut,
    )
    session.add(reservation)
    # `commit` : un refus annule la transaction, la préparation doit y survivre.
    session.commit()
    return reservation


@pytest.fixture
def agir(client: TestClient, entetes_de):
    def appeler(action: str, reservation: Reservation, par):
        return client.post(
            f"/reservations/{reservation.id}/{action}", headers=entetes_de(par)
        )

    return appeler


# --- Transitions autorisées ----------------------------------------------------


@pytest.mark.parametrize(
    ("action", "attendu"),
    [("approve", "approved"), ("reject", "rejected")],
)
def test_le_responsable_decide_une_demande(
    client, agir, session, emprunteur, responsable, equipement, action, attendu
):
    reservation = _reservation(session, emprunteur, equipement)
    reponse = agir(action, reservation, responsable)
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == attendu


@pytest.mark.parametrize("statut", [Statut.PENDING, Statut.APPROVED])
def test_le_proprietaire_annule_avant_retrait(
    client, agir, session, emprunteur, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    reponse = agir("cancel", reservation, emprunteur)
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "cancelled"


def test_le_responsable_annule_la_reservation_d_un_autre(
    client, agir, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    assert agir("cancel", reservation, responsable).status_code == 200


def test_annuler_libere_la_periode(
    client, agir, session, emprunteur, responsable, equipement
):
    premiere = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    seconde = _reservation(session, emprunteur, equipement)
    assert agir("approve", seconde, responsable).status_code == 409
    assert agir("cancel", premiere, emprunteur).status_code == 200
    assert agir("approve", seconde, responsable).status_code == 200


# --- Transitions interdites : 409, statut inchangé -----------------------------


@pytest.mark.parametrize(
    "statut",
    [
        Statut.APPROVED,
        Statut.REJECTED,
        Statut.CANCELLED,
        Statut.COLLECTED,
        Statut.RETURNED,
    ],
)
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_decider_hors_pending_est_refuse(
    client, agir, session, emprunteur, responsable, equipement, statut, action
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    assert agir(action, reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut


@pytest.mark.parametrize(
    "statut", [Statut.REJECTED, Statut.CANCELLED, Statut.COLLECTED, Statut.RETURNED]
)
def test_annuler_apres_decision_ou_retrait_est_refuse(
    client, agir, session, emprunteur, responsable, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    assert agir("cancel", reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut


def test_approuver_un_chevauchement_est_un_409(
    client, agir, session, emprunteur, responsable, equipement
):
    _reservation(session, emprunteur, equipement, Statut.APPROVED)
    seconde = _reservation(session, emprunteur, equipement, decalage=timedelta(hours=1))
    reponse = agir("approve", seconde, responsable)
    assert reponse.status_code == 409
    session.refresh(seconde)
    assert seconde.statut == Statut.PENDING


# --- Droits --------------------------------------------------------------------


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_un_emprunteur_ne_decide_pas(
    client, agir, session, emprunteur, equipement, action
):
    reservation = _reservation(session, emprunteur, equipement)
    assert agir(action, reservation, emprunteur).status_code == 403
    session.refresh(reservation)
    assert reservation.statut == Statut.PENDING


@pytest.mark.parametrize("action", ["approve", "reject", "cancel"])
def test_sans_identite_401(client, agir, session, emprunteur, equipement, action):
    reservation = _reservation(session, emprunteur, equipement)
    assert agir(action, reservation, None).status_code == 401


def test_la_reservation_d_un_autre_est_introuvable(
    client, agir, session, emprunteur, autre_emprunteur, equipement
):
    reservation = _reservation(session, emprunteur, equipement)
    assert agir("cancel", reservation, autre_emprunteur).status_code == 404
    session.refresh(reservation)
    assert reservation.statut == Statut.PENDING


@pytest.mark.parametrize("action", ["approve", "reject", "cancel"])
def test_reservation_absente_404(client, entetes_de, responsable, action):
    entetes = entetes_de(responsable)
    assert (
        client.post(f"/reservations/999999/{action}", headers=entetes).status_code
        == 404
    )
