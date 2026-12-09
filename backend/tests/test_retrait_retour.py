"""Retrait, retour, retard : l'heure vient toujours du serveur (horloge contrôlée)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.horloge import maintenant
from app.main import app
from app.models import Equipement, Reservation, Role, Statut, Utilisateur

# Dans les 8 h qui suivent l'heure de départ de `client` : le jeton de connexion
# des tests reste valide quand l'horloge avance.
DEBUT = datetime(2026, 11, 1, 13, tzinfo=UTC)
FIN = DEBUT + timedelta(hours=2)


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
def tiers(session: Session) -> Utilisateur:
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
    session, proprietaire, equipement, statut, decalage=timedelta(0)
) -> Reservation:
    reservation = Reservation(
        utilisateur=proprietaire,
        equipement=equipement,
        debut=DEBUT + decalage,
        fin=FIN + decalage,
        statut=statut,
    )
    session.add(reservation)
    session.commit()  # un refus annule la transaction : la préparation doit survivre
    return reservation


@pytest.fixture
def a_l_heure(client):
    """Fixe l'heure du serveur pour la suite du test."""

    def fixer(heure: datetime) -> None:
        app.dependency_overrides[maintenant] = lambda: heure

    return fixer


@pytest.fixture
def agir(client, entetes_de):
    def appeler(action, reservation, par):
        return client.post(
            f"/reservations/{reservation.id}/{action}", headers=entetes_de(par)
        )

    return appeler


# --- Retrait -------------------------------------------------------------------


def test_retrait_pendant_la_periode(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(DEBUT + timedelta(minutes=5))
    reponse = agir("collect", reservation, responsable)
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["statut"] == "collected"
    # Heure du serveur, pas celle du client.
    assert corps["retire_le"] == "2026-11-01T13:05:00Z"
    assert corps["rendu_le"] is None


def test_retrait_au_debut_exact_mais_pas_a_la_fin(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    """Période `[début, fin)` : début inclus, fin exclue."""
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(FIN)
    assert agir("collect", reservation, responsable).status_code == 409
    a_l_heure(DEBUT)
    assert agir("collect", reservation, responsable).status_code == 200


@pytest.mark.parametrize(
    "heure", [DEBUT - timedelta(minutes=1), FIN, FIN + timedelta(hours=4)]
)
def test_retrait_hors_periode_refuse(
    agir, a_l_heure, session, emprunteur, responsable, equipement, heure
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(heure)
    assert agir("collect", reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == Statut.APPROVED
    assert reservation.retire_le is None


@pytest.mark.parametrize(
    "statut",
    [
        Statut.PENDING,
        Statut.REJECTED,
        Statut.CANCELLED,
        Statut.COLLECTED,
        Statut.RETURNED,
    ],
)
def test_retrait_hors_approved_refuse(
    agir, a_l_heure, session, emprunteur, responsable, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    a_l_heure(DEBUT + timedelta(minutes=5))
    assert agir("collect", reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut


def test_double_retrait_bloque_meme_apres_la_fin_de_la_periode(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    """L'objet n'est pas revenu : la période suivante ne peut pas le retirer, bien
    que les deux périodes ne se chevauchent pas."""
    premiere = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    seconde = _reservation(
        session, emprunteur, equipement, Statut.APPROVED, timedelta(hours=2)
    )
    a_l_heure(DEBUT)
    assert agir("collect", premiere, responsable).status_code == 200

    a_l_heure(FIN)  # début de la seconde ; la première est expirée, donc en retard
    reponse = agir("collect", seconde, responsable)
    assert reponse.status_code == 409
    assert "pas été rendu" in reponse.json()["detail"]
    session.refresh(seconde)
    assert seconde.statut == Statut.APPROVED

    assert agir("return", premiere, responsable).status_code == 200
    assert agir("collect", seconde, responsable).status_code == 200


def test_un_autre_equipement_n_est_pas_bloque(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    autre = Equipement(nom="Micro")
    session.add(autre)
    session.flush()
    a = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    b = _reservation(session, emprunteur, autre, Statut.APPROVED)
    a_l_heure(DEBUT)
    assert agir("collect", a, responsable).status_code == 200
    assert agir("collect", b, responsable).status_code == 200


# --- Retour --------------------------------------------------------------------


def test_retour(agir, a_l_heure, session, emprunteur, responsable, equipement):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(DEBUT)
    agir("collect", reservation, responsable)
    a_l_heure(DEBUT + timedelta(hours=1))
    reponse = agir("return", reservation, responsable)
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["statut"] == "returned"
    assert corps["retire_le"] == "2026-11-01T13:00:00Z"
    assert corps["rendu_le"] == "2026-11-01T14:00:00Z"
    assert corps["en_retard"] is False


def test_retour_tardif_accepte(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(DEBUT)
    agir("collect", reservation, responsable)
    a_l_heure(FIN + timedelta(hours=4))
    reponse = agir("return", reservation, responsable)
    assert reponse.status_code == 200
    # Une fois rendue, la réservation n'est plus en retard.
    assert reponse.json()["en_retard"] is False


@pytest.mark.parametrize(
    "statut",
    [
        Statut.PENDING,
        Statut.APPROVED,
        Statut.REJECTED,
        Statut.CANCELLED,
        Statut.RETURNED,
    ],
)
def test_retour_hors_collected_refuse(
    agir, session, emprunteur, responsable, equipement, statut
):
    reservation = _reservation(session, emprunteur, equipement, statut)
    assert agir("return", reservation, responsable).status_code == 409
    session.refresh(reservation)
    assert reservation.statut == statut
    assert reservation.rendu_le is None


def test_retour_libere_la_suite_et_annulation_reste_interdite_apres_retrait(
    agir, a_l_heure, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(DEBUT)
    agir("collect", reservation, responsable)
    assert agir("cancel", reservation, emprunteur).status_code == 409


# --- Retard --------------------------------------------------------------------


def test_retard_calcule_d_apres_l_heure_serveur(
    client, entetes_de, a_l_heure, session, emprunteur, responsable, equipement
):
    reservation = _reservation(session, emprunteur, equipement, Statut.APPROVED)
    a_l_heure(DEBUT)
    client.post(
        f"/reservations/{reservation.id}/collect", headers=entetes_de(responsable)
    )

    def retard() -> bool:
        reponse = client.get("/reservations", headers=entetes_de(emprunteur))
        return reponse.json()[0]["en_retard"]

    a_l_heure(FIN)  # fin exactement atteinte : pas encore en retard
    assert retard() is False
    a_l_heure(FIN + timedelta(seconds=1))
    assert retard() is True
    # Rien n'est stocké : remonter l'horloge efface le retard.
    a_l_heure(FIN - timedelta(minutes=1))
    assert retard() is False


@pytest.mark.parametrize("statut", [Statut.PENDING, Statut.APPROVED, Statut.RETURNED])
def test_jamais_en_retard_hors_collected(
    client, entetes_de, a_l_heure, session, emprunteur, equipement, statut
):
    _reservation(session, emprunteur, equipement, statut)
    a_l_heure(FIN + timedelta(hours=4))
    reponse = client.get("/reservations", headers=entetes_de(emprunteur))
    assert reponse.json()[0]["en_retard"] is False


# --- Droits --------------------------------------------------------------------


@pytest.mark.parametrize("action", ["collect", "return"])
@pytest.mark.parametrize(
    ("acteur", "attendu"),
    [("anonyme", 401), ("proprietaire", 403), ("tiers", 403)],
)
def test_seul_le_responsable_retire_ou_rend(
    agir, a_l_heure, session, emprunteur, tiers, equipement, action, acteur, attendu
):
    statut = Statut.APPROVED if action == "collect" else Statut.COLLECTED
    reservation = _reservation(session, emprunteur, equipement, statut)
    a_l_heure(DEBUT)
    par = {"anonyme": None, "proprietaire": emprunteur, "tiers": tiers}[acteur]
    assert agir(action, reservation, par).status_code == attendu
    session.refresh(reservation)
    assert reservation.statut == statut


@pytest.mark.parametrize("action", ["collect", "return"])
def test_reservation_absente_404(client, entetes_de, responsable, action):
    reponse = client.post(
        f"/reservations/999999/{action}", headers=entetes_de(responsable)
    )
    assert reponse.status_code == 404
