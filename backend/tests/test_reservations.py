from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Equipement, Reservation, Role, Statut, Utilisateur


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


@pytest.fixture
def demander(client: TestClient, entetes_de):
    def appeler(utilisateur: Utilisateur | None, corps: dict):
        return client.post("/reservations", json=corps, headers=entetes_de(utilisateur))

    return appeler


def _corps(equipement: Equipement, debut: datetime, duree: timedelta) -> dict:
    return {
        "equipement_id": equipement.id,
        "debut": debut.isoformat(),
        "fin": (debut + duree).isoformat(),
    }


# --- Cas accepté ---------------------------------------------------------------


def test_demande_enregistree_en_attente(
    demander,
    client: TestClient,
    session: Session,
    emprunteur: Utilisateur,
    equipement: Equipement,
) -> None:
    # 10 h à Paris le 2 novembre = UTC+1 (heure d'hiver) = 9 h UTC.
    corps = {
        "equipement_id": equipement.id,
        "debut": "2026-11-02T10:00:00+01:00",
        "fin": "2026-11-03T10:00:00+01:00",
    }

    reponse = demander(emprunteur, corps)

    assert reponse.status_code == 201
    donnees = reponse.json()
    assert donnees["statut"] == "pending"
    assert donnees["debut"] == "2026-11-02T09:00:00Z"
    assert donnees["fin"] == "2026-11-03T09:00:00Z"
    reservation = session.get(Reservation, donnees["id"])
    assert reservation is not None
    assert reservation.utilisateur_id == emprunteur.id
    assert reservation.statut == Statut.PENDING


def test_demandes_en_attente_qui_se_chevauchent_acceptees(
    demander,
    client: TestClient,
    emprunteur: Utilisateur,
    equipement: Equipement,
    heure_serveur: datetime,
) -> None:
    corps = _corps(equipement, heure_serveur + timedelta(days=1), timedelta(days=2))

    assert demander(emprunteur, corps).status_code == 201
    assert demander(emprunteur, corps).status_code == 201


@pytest.mark.parametrize(
    ("decalage", "duree"),
    [
        (timedelta(0), timedelta(hours=1)),  # début = maintenant
        (timedelta(days=1), timedelta(days=30)),  # exactement 30 jours
    ],
)
def test_limites_acceptees(
    demander,
    client: TestClient,
    emprunteur: Utilisateur,
    equipement: Equipement,
    heure_serveur: datetime,
    decalage: timedelta,
    duree: timedelta,
) -> None:
    corps = _corps(equipement, heure_serveur + decalage, duree)
    assert demander(emprunteur, corps).status_code == 201


# --- 401 : identité absente -------------------------------------------------------


def test_sans_identite(
    demander, client: TestClient, equipement: Equipement, heure_serveur: datetime
) -> None:
    corps = _corps(equipement, heure_serveur + timedelta(days=1), timedelta(days=1))
    assert demander(None, corps).status_code == 401


def test_identite_verifiee_avant_le_contenu(demander, client: TestClient) -> None:
    """Un anonyme n'apprend rien sur les règles de validation."""
    assert demander(None, {"debut": "pas une date"}).status_code == 401


# --- 404 : équipement absent ou non visible -------------------------------------


def test_equipement_inexistant(
    demander, client: TestClient, emprunteur: Utilisateur, heure_serveur: datetime
) -> None:
    corps = {
        "equipement_id": 999999,
        "debut": (heure_serveur + timedelta(days=1)).isoformat(),
        "fin": (heure_serveur + timedelta(days=2)).isoformat(),
    }
    assert demander(emprunteur, corps).status_code == 404


def test_equipement_retire(
    demander,
    client: TestClient,
    session: Session,
    emprunteur: Utilisateur,
    heure_serveur: datetime,
) -> None:
    retire = Equipement(nom="Casque VR", reservable=False)
    session.add(retire)
    session.flush()
    corps = _corps(retire, heure_serveur + timedelta(days=1), timedelta(days=1))

    assert demander(emprunteur, corps).status_code == 404


# --- 422 : données invalides -------------------------------------------------------


@pytest.mark.parametrize(
    ("decalage", "duree", "message"),
    [
        (-timedelta(minutes=1), timedelta(hours=1), "dans le passé"),
        (timedelta(days=1), timedelta(0), "après le début"),
        (timedelta(days=1), -timedelta(hours=1), "après le début"),
        (timedelta(days=1), timedelta(days=30, seconds=1), "30 jours"),
    ],
    ids=["debut-passe", "fin-egale-debut", "fin-avant-debut", "plus-de-30-jours"],
)
def test_periode_invalide(
    demander,
    client: TestClient,
    emprunteur: Utilisateur,
    equipement: Equipement,
    heure_serveur: datetime,
    decalage: timedelta,
    duree: timedelta,
    message: str,
) -> None:
    corps = _corps(equipement, heure_serveur + decalage, duree)

    reponse = demander(emprunteur, corps)

    assert reponse.status_code == 422
    assert message in reponse.json()["detail"][0]["msg"]


def test_date_sans_fuseau(
    demander, client: TestClient, emprunteur: Utilisateur, equipement: Equipement
) -> None:
    corps = {
        "equipement_id": equipement.id,
        "debut": "2026-11-02T10:00:00",
        "fin": "2026-11-03T10:00:00",
    }

    reponse = demander(emprunteur, corps)

    assert reponse.status_code == 422
    assert reponse.json()["detail"][0]["type"] == "timezone_aware"


@pytest.mark.parametrize("champ", ["statut", "utilisateur_id"])
def test_champ_reserve_a_l_api_refuse(
    demander,
    client: TestClient,
    emprunteur: Utilisateur,
    equipement: Equipement,
    heure_serveur: datetime,
    champ: str,
) -> None:
    """Le client ne peut ni s'auto-valider ni réserver au nom d'un autre."""
    corps = _corps(equipement, heure_serveur + timedelta(days=1), timedelta(days=1))
    corps[champ] = "approved" if champ == "statut" else emprunteur.id + 1

    reponse = demander(emprunteur, corps)

    assert reponse.status_code == 422
    assert reponse.json()["detail"][0]["type"] == "extra_forbidden"


def test_champ_manquant(demander, client: TestClient, emprunteur: Utilisateur) -> None:
    reponse = demander(emprunteur, {"equipement_id": 1})
    assert reponse.status_code == 422


# --- Liste ----------------------------------------------------------------------


def test_liste_limitee_aux_reservations_de_l_appelant(
    client: TestClient, session: Session, entetes_de, emprunteur, equipement
) -> None:
    autre = Utilisateur(
        role=Role.EMPRUNTEUR,
        nom="N",
        prenom="P",
        email="x@example.test",
        password_hash="!",
    )
    session.add(autre)
    session.flush()
    debut = datetime(2026, 11, 2, 10).astimezone()
    for proprietaire in (emprunteur, autre):
        session.add(
            Reservation(
                utilisateur=proprietaire,
                equipement=equipement,
                debut=debut,
                fin=debut + timedelta(hours=1),
                statut=Statut.PENDING,
            )
        )
    session.flush()

    reponse = client.get("/reservations", headers=entetes_de(emprunteur))
    assert reponse.status_code == 200
    assert [r["id"] for r in reponse.json()] == [r.id for r in emprunteur.reservations]


def test_liste_sans_identite(client: TestClient) -> None:
    assert client.get("/reservations").status_code == 401
