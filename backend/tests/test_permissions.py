"""Matrice des permissions : chaque route, chaque profil (anonyme, emprunteur
propriétaire, emprunteur tiers, responsable). Le serveur tranche, jamais l'interface."""

from datetime import UTC, datetime, timedelta

import pytest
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
def acteurs(session: Session) -> dict[str, Utilisateur | None]:
    return {
        "anonyme": None,
        "proprietaire": _utilisateur(session, Role.EMPRUNTEUR, "p@example.test"),
        "tiers": _utilisateur(session, Role.EMPRUNTEUR, "t@example.test"),
        "responsable": _utilisateur(session, Role.RESPONSABLE, "r@example.test"),
    }


@pytest.fixture
def equipement(session: Session) -> Equipement:
    equipement = Equipement(nom="Trépied")
    session.add(equipement)
    session.flush()
    return equipement


def _reservation_de(session, proprietaire, equipement, statut, decalage_h=0):
    reservation = Reservation(
        utilisateur=proprietaire,
        equipement=equipement,
        debut=DEBUT + timedelta(hours=decalage_h),
        fin=DEBUT + timedelta(hours=decalage_h + 1),
        statut=statut,
    )
    session.add(reservation)
    session.commit()  # un refus annule la transaction : la préparation doit survivre
    return reservation


# Code attendu par (action, acteur) sur une réservation `pending` du propriétaire.
# 404 pour le tiers : il ne doit pas deviner qu'elle existe.
MATRICE = {
    "approve": {"anonyme": 401, "proprietaire": 403, "tiers": 403, "responsable": 200},
    "reject": {"anonyme": 401, "proprietaire": 403, "tiers": 403, "responsable": 200},
    "cancel": {"anonyme": 401, "proprietaire": 200, "tiers": 404, "responsable": 200},
}


@pytest.mark.parametrize(
    ("action", "acteur"),
    [(a, qui) for a, ligne in MATRICE.items() for qui in ligne],
)
def test_matrice_des_decisions(
    client, entetes_de, session, acteurs, equipement, action, acteur
):
    reservation = _reservation_de(
        session, acteurs["proprietaire"], equipement, Statut.PENDING
    )
    reponse = client.post(
        f"/reservations/{reservation.id}/{action}",
        headers=entetes_de(acteurs[acteur]),
    )
    assert reponse.status_code == MATRICE[action][acteur]


def test_refus_d_acces_ne_change_pas_le_statut(
    client, entetes_de, session, acteurs, equipement
):
    reservation = _reservation_de(
        session, acteurs["proprietaire"], equipement, Statut.PENDING
    )
    for action, acteur in (
        ("approve", "proprietaire"),
        ("reject", "tiers"),
        ("cancel", "tiers"),
        ("approve", "anonyme"),
    ):
        client.post(
            f"/reservations/{reservation.id}/{action}",
            headers=entetes_de(acteurs[acteur]),
        )
    session.refresh(reservation)
    assert reservation.statut == Statut.PENDING


@pytest.mark.parametrize(
    ("acteur", "attendu"),
    [("anonyme", 401), ("proprietaire", 201), ("tiers", 201), ("responsable", 403)],
)
def test_matrice_de_la_demande(
    client, entetes_de, acteurs, equipement, acteur, attendu
):
    corps = {
        "equipement_id": equipement.id,
        "debut": (DEBUT + timedelta(days=30)).isoformat(),
        "fin": (DEBUT + timedelta(days=30, hours=1)).isoformat(),
    }
    reponse = client.post(
        "/reservations", json=corps, headers=entetes_de(acteurs[acteur])
    )
    assert reponse.status_code == attendu


def test_la_demande_du_responsable_ne_cree_rien(
    client, entetes_de, session, acteurs, equipement
):
    corps = {
        "equipement_id": equipement.id,
        "debut": (DEBUT + timedelta(days=30)).isoformat(),
        "fin": (DEBUT + timedelta(days=30, hours=1)).isoformat(),
    }
    client.post("/reservations", json=corps, headers=entetes_de(acteurs["responsable"]))
    assert session.query(Reservation).count() == 0


def test_liste_par_profil(client, entetes_de, session, acteurs, equipement):
    a = _reservation_de(session, acteurs["proprietaire"], equipement, Statut.PENDING)
    b = _reservation_de(session, acteurs["tiers"], equipement, Statut.PENDING, 5)

    def ids(acteur):
        reponse = client.get("/reservations", headers=entetes_de(acteurs[acteur]))
        assert reponse.status_code == 200
        return {r["id"] for r in reponse.json()}

    assert ids("proprietaire") == {a.id}
    assert ids("tiers") == {b.id}
    assert ids("responsable") == {a.id, b.id}
    assert client.get("/reservations", headers=entetes_de(None)).status_code == 401


def test_un_filtre_envoye_par_le_client_ne_donne_pas_acces_aux_autres(
    client, entetes_de, session, acteurs, equipement
):
    _reservation_de(session, acteurs["tiers"], equipement, Statut.PENDING)
    reponse = client.get(
        f"/reservations?utilisateur_id={acteurs['tiers'].id}",
        headers=entetes_de(acteurs["proprietaire"]),
    )
    assert reponse.json() == []


def test_le_catalogue_est_public(client, equipement):
    assert client.get("/equipements").status_code == 200
    assert client.get(f"/equipements/{equipement.id}").status_code == 200


def test_toute_route_metier_exige_une_identite(client):
    """Garde-fou : une future route ajoutée sans authentification fera échouer
    ce test, sauf si elle est ajoutée explicitement à la liste des routes publiques."""
    from app.main import app

    publiques = {
        ("GET", "/health"),
        ("GET", "/equipements"),
        ("GET", "/equipements/{equipement_id}"),
        ("POST", "/comptes"),
        ("POST", "/connexion"),
    }
    for chemin_modele, methodes in app.openapi()["paths"].items():
        for methode in methodes:
            if (methode.upper(), chemin_modele) in publiques:
                continue
            chemin = chemin_modele.replace("{reservation_id}", "1").replace(
                "{equipement_id}", "1"
            )
            reponse = client.request(methode.upper(), chemin)
            assert reponse.status_code == 401, (methode, chemin_modele)


def test_la_liste_nomme_l_equipement_et_l_emprunteur_sans_e_mail(
    client, entetes_de, session, acteurs, equipement
):
    _reservation_de(session, acteurs["proprietaire"], equipement, Statut.PENDING)
    # Retiré du catalogue : l'historique doit tout de même afficher son nom.
    equipement.reservable = False
    session.commit()

    (ligne,) = client.get(
        "/reservations", headers=entetes_de(acteurs["responsable"])
    ).json()

    assert ligne["equipement_nom"] == "Trépied"
    assert ligne["emprunteur_nom"] == "P N"
    assert "@" not in str(ligne)
