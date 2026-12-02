from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Equipement, Reservation, Role, Statut, Utilisateur

DEBUT = datetime(2026, 11, 2, 10, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _acces_provisoire(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRETAPP_ACCES_PROVISOIRE", "1")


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


def _agir(client: TestClient, action: str, reservation: Reservation, par):
    entetes = {} if par is None else {"X-Utilisateur-Id": str(par.id)}
    return client.post(f"/reservations/{reservation.id}/{action}", headers=entetes)


# --- Transitions autorisées ----------------------------------------------------


@pytest.mark.parametrize(
    ("action", "attendu"),
    [("approve", "approved"), ("reject", "rejected")],
)
def test_le_responsable_decide_une_demande(
    client, session, emprunteur, responsable, equipement, action, attendu
):
    reservation = _reservation(session, emprunteur, equipement)
    reponse = _agir(client, action, reservation, responsable)
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == attendu


@pytest.mark.parametrize("statut", [Statut.PENDING, Statut.APPROVED])
def test_le_proprietaire_annule_avant_retrait(
    client, session, emprunteur, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    reponse = _agir(client, "cancel", reservation, emprunteur)
    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "cancelled"


def test_le_responsable_annule_la_reservation_d_un_autre(
    client, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    assert _agir(client, "cancel", reservation, responsable).status_code == 200


def test_annuler_libere_la_periode(
    client, session, emprunteur, responsable, equipement
):
    premiere = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    seconde = _reservation(session, emprunteur, equipement)
    assert _agir(client, "approve", seconde, responsable).status_code == 409
    assert _agir(client, "cancel", premiere, emprunteur).status_code == 200
    assert _agir(client, "approve", seconde, responsable).status_code == 200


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
    client, session, emprunteur, responsable, equipement, statut, action
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    assert _agir(client, action, reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut


@pytest.mark.parametrize(
    "statut", [Statut.REJECTED, Statut.CANCELLED, Statut.COLLECTED, Statut.RETURNED]
)
def test_annuler_apres_decision_ou_retrait_est_refuse(
    client, session, emprunteur, responsable, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    assert _agir(client, "cancel", reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut


def test_approuver_un_chevauchement_est_un_409(
    client, session, emprunteur, responsable, equipement
):
    _reservation(session, emprunteur, equipement, Statut.APPROVED)
    seconde = _reservation(session, emprunteur, equipement, decalage=timedelta(hours=1))
    reponse = _agir(client, "approve", seconde, responsable)
    assert reponse.status_code == 409
    session.refresh(seconde)
    assert seconde.statut == Statut.PENDING


# --- Droits --------------------------------------------------------------------


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_un_emprunteur_ne_decide_pas(client, session, emprunteur, equipement, action):
    reservation = _reservation(session, emprunteur, equipement)
    assert _agir(client, action, reservation, emprunteur).status_code == 403
    session.refresh(reservation)
    assert reservation.statut == Statut.PENDING


@pytest.mark.parametrize("action", ["approve", "reject", "cancel"])
def test_sans_identite_401(client, session, emprunteur, equipement, action):
    reservation = _reservation(session, emprunteur, equipement)
    assert _agir(client, action, reservation, None).status_code == 401


def test_la_reservation_d_un_autre_est_introuvable(
    client, session, emprunteur, autre_emprunteur, equipement
):
    reservation = _reservation(session, emprunteur, equipement)
    assert _agir(client, "cancel", reservation, autre_emprunteur).status_code == 404
    session.refresh(reservation)
    assert reservation.statut == Statut.PENDING


@pytest.mark.parametrize("action", ["approve", "reject", "cancel"])
def test_reservation_absente_404(client, responsable, action):
    entetes = {"X-Utilisateur-Id": str(responsable.id)}
    assert (
        client.post(f"/reservations/999999/{action}", headers=entetes).status_code
        == 404
    )
