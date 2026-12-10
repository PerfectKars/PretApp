"""Parcours complet par l'API, de l'inscription au retour, sur PostgreSQL."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import motdepasse
from app.horloge import maintenant
from app.main import app
from app.models import Equipement, Role, Utilisateur
from tests.conftest import HEURE_SERVEUR

MOT_DE_PASSE = "parcours-fictif-1234"


def _se_connecter(client: TestClient, email: str) -> dict[str, str]:
    reponse = client.post(
        "/connexion", json={"email": email, "mot_de_passe": MOT_DE_PASSE}
    )
    assert reponse.status_code == 200
    return {"Authorization": f"Bearer {reponse.json()['access_token']}"}


def test_de_l_inscription_au_retour(client: TestClient, session: Session) -> None:
    # Seules données posées hors de l'API : le responsable (aucune route ne peut
    # en créer) et l'équipement (le catalogue est en lecture seule).
    session.add_all(
        [
            Utilisateur(
                role=Role.RESPONSABLE,
                nom="Parcours",
                prenom="Responsable",
                email="responsable.parcours@example.test",
                password_hash=motdepasse.hacher(MOT_DE_PASSE),
            ),
            Equipement(nom="Caméra du parcours", description=None, reservable=True),
        ]
    )
    session.flush()
    horloge = {"heure": HEURE_SERVEUR}
    app.dependency_overrides[maintenant] = lambda: horloge["heure"]

    # Deux emprunteurs s'inscrivent et demandent des périodes qui se chevauchent.
    for prenom in ("premier", "second"):
        reponse = client.post(
            "/comptes",
            json={
                "nom": "Parcours",
                "prenom": prenom,
                "email": f"{prenom}.parcours@example.test",
                "mot_de_passe": MOT_DE_PASSE,
            },
        )
        assert reponse.status_code == 201
    premier = _se_connecter(client, "premier.parcours@example.test")
    second = _se_connecter(client, "second.parcours@example.test")

    equipement = next(
        e for e in client.get("/equipements").json() if e["nom"] == "Caméra du parcours"
    )
    debut = HEURE_SERVEUR + timedelta(hours=1)
    fin = debut + timedelta(hours=2)
    periode = {
        "equipement_id": equipement["id"],
        "debut": debut.isoformat(),
        "fin": fin.isoformat(),
    }
    demandes = []
    for entetes in (premier, second):
        reponse = client.post("/reservations", json=periode, headers=entetes)
        assert reponse.status_code == 201
        assert reponse.json()["statut"] == "pending"
        demandes.append(reponse.json()["id"])
    retenue, concurrente = demandes

    # Le responsable valide la première : la seconde ne peut plus l'être.
    responsable = _se_connecter(client, "responsable.parcours@example.test")

    def decider(reservation_id: int, action: str):
        return client.post(
            f"/reservations/{reservation_id}/{action}", headers=responsable
        )

    assert decider(retenue, "approve").json()["statut"] == "approved"
    assert decider(concurrente, "approve").status_code == 409
    assert decider(concurrente, "reject").json()["statut"] == "rejected"

    # Retrait pendant la période, puis retour après la fin : en retard entre-temps.
    horloge["heure"] = debut
    assert decider(retenue, "collect").json()["statut"] == "collected"
    horloge["heure"] = fin + timedelta(minutes=30)
    (en_cours,) = client.get("/reservations", headers=premier).json()
    assert en_cours["en_retard"] is True
    rendue = decider(retenue, "return").json()
    assert (rendue["statut"], rendue["en_retard"]) == ("returned", False)

    # Historique : chacun voit le sien, le responsable voit les deux.
    (historique,) = client.get("/reservations", headers=premier).json()
    assert historique["retire_le"] is not None and historique["rendu_le"] is not None
    assert [r["id"] for r in client.get("/reservations", headers=second).json()] == [
        concurrente
    ]
    tout = {r["id"] for r in client.get("/reservations", headers=responsable).json()}
    assert set(demandes) <= tout

    # La déconnexion révoque le jeton.
    assert client.post("/deconnexion", headers=premier).status_code == 204
    assert client.get("/reservations", headers=premier).status_code == 401
