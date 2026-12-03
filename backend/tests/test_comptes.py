from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import motdepasse
from app.identite import DUREE_SESSION, empreinte, ouvrir_session
from app.models import Role, SessionConnexion, Utilisateur
from app.seed import HASH_INUTILISABLE, MOT_DE_PASSE_DEMO, inserer_donnees_fictives

MOT_DE_PASSE = "un-mot-de-passe-long"


def _inscription(**changements) -> dict:
    corps = {
        "nom": "Martin",
        "prenom": "Alex",
        "email": "alex@example.test",
        "mot_de_passe": MOT_DE_PASSE,
    }
    return corps | changements


@pytest.fixture
def compte(client: TestClient) -> dict:
    reponse = client.post("/comptes", json=_inscription())
    assert reponse.status_code == 201
    return reponse.json()


def _connexion(client: TestClient, mot_de_passe: str = MOT_DE_PASSE, **changements):
    corps = {"email": "alex@example.test", "mot_de_passe": mot_de_passe} | changements
    return client.post("/connexion", json=corps)


# --- Inscription ---------------------------------------------------------------


def test_inscription_cree_un_emprunteur(client: TestClient, session: Session) -> None:
    reponse = client.post("/comptes", json=_inscription(email="Alex@Example.TEST"))

    assert reponse.status_code == 201
    donnees = reponse.json()
    assert donnees["role"] == "emprunteur"
    assert donnees["email"] == "alex@example.test"
    # Ni hash ni mot de passe dans la réponse.
    assert set(donnees) == {"id", "role", "nom", "prenom", "email"}
    utilisateur = session.get(Utilisateur, donnees["id"])
    assert utilisateur is not None
    assert utilisateur.password_hash.startswith("$argon2id$")
    assert MOT_DE_PASSE not in utilisateur.password_hash


@pytest.mark.parametrize("role", ["responsable", "emprunteur"])
def test_inscription_refuse_un_role_envoye_par_le_client(
    client: TestClient, role: str
) -> None:
    reponse = client.post("/comptes", json=_inscription(role=role))
    assert reponse.status_code == 422


@pytest.mark.parametrize(
    "changement",
    [
        {"mot_de_passe": "court"},
        {"mot_de_passe": "x" * 129},
        {"email": "pas-une-adresse"},
        {"nom": ""},
    ],
)
def test_inscription_donnees_invalides(client: TestClient, changement: dict) -> None:
    assert client.post("/comptes", json=_inscription(**changement)).status_code == 422


def test_inscription_e_mail_deja_utilise(client: TestClient, compte: dict) -> None:
    reponse = client.post("/comptes", json=_inscription(email="ALEX@example.test"))
    assert reponse.status_code == 409


# --- Hash ----------------------------------------------------------------------


def test_hash_argon2id_sale_et_verifiable() -> None:
    premier = motdepasse.hacher(MOT_DE_PASSE)
    second = motdepasse.hacher(MOT_DE_PASSE)

    assert premier.startswith("$argon2id$")
    assert premier != second  # sel aléatoire
    assert motdepasse.verifier(MOT_DE_PASSE, premier)
    assert not motdepasse.verifier("autre-mot-de-passe", premier)


@pytest.mark.parametrize("hash_stocke", [None, "", HASH_INUTILISABLE, "pas-un-hash"])
def test_hash_absent_ou_illisible_ne_correspond_jamais(
    hash_stocke: str | None,
) -> None:
    assert not motdepasse.verifier(MOT_DE_PASSE, hash_stocke)


# --- Connexion -----------------------------------------------------------------


def test_connexion_donne_un_jeton_qui_ouvre_l_acces(
    client: TestClient, session: Session, compte: dict
) -> None:
    reponse = _connexion(client)

    assert reponse.status_code == 200
    donnees = reponse.json()
    assert donnees["token_type"] == "bearer"
    jeton = donnees["access_token"]
    # Seule l'empreinte est en base, jamais le jeton.
    connexion = session.scalar(select(SessionConnexion))
    assert connexion is not None
    assert connexion.jeton_hash == empreinte(jeton)
    assert jeton not in connexion.jeton_hash

    moi = client.get("/moi", headers={"Authorization": f"Bearer {jeton}"})
    assert moi.status_code == 200
    assert moi.json()["id"] == compte["id"]


@pytest.mark.parametrize(
    "changement",
    [
        {"mot_de_passe": "mauvais-mot-de-passe"},
        {"email": "inconnu@example.test"},
    ],
)
def test_connexion_refusee_sans_distinguer_la_cause(
    client: TestClient, compte: dict, changement: dict
) -> None:
    reponse = _connexion(client, **changement)

    assert reponse.status_code == 401
    assert reponse.json() == {"detail": "E-mail ou mot de passe incorrect"}


def test_compte_fictif_sans_mot_de_passe_ne_peut_pas_se_connecter(
    client: TestClient, session: Session
) -> None:
    session.add(
        Utilisateur(
            role=Role.RESPONSABLE,
            nom="D",
            prenom="S",
            email="alex@example.test",
            password_hash=HASH_INUTILISABLE,
        )
    )
    session.flush()
    assert _connexion(client, mot_de_passe="!").status_code == 401


def test_connexion_supprime_les_sessions_expirees_de_l_utilisateur(
    client: TestClient, session: Session, compte: dict, heure_serveur
) -> None:
    utilisateur = session.get(Utilisateur, compte["id"])
    _, ancienne = ouvrir_session(
        session, utilisateur, heure_serveur - DUREE_SESSION * 2
    )

    _connexion(client)

    assert session.get(SessionConnexion, ancienne.id) is None
    assert session.scalar(select(func.count()).select_from(SessionConnexion)) == 1


# --- Identité des requêtes -----------------------------------------------------


@pytest.mark.parametrize(
    "entetes",
    [
        {},
        {"Authorization": "Bearer jeton-inconnu"},
        {"Authorization": "Basic abc"},
        {"X-Utilisateur-Id": "1"},  # l'ancien accès provisoire n'existe plus
    ],
)
def test_requete_sans_jeton_valide_refusee(client: TestClient, entetes: dict) -> None:
    reponse = client.get("/moi", headers=entetes)

    assert reponse.status_code == 401
    assert reponse.json() == {"detail": "Identification requise"}
    assert reponse.headers["WWW-Authenticate"] == "Bearer"


def test_session_expiree_refusee(
    client: TestClient, session: Session, compte: dict, heure_serveur
) -> None:
    utilisateur = session.get(Utilisateur, compte["id"])
    jeton, connexion = ouvrir_session(session, utilisateur, heure_serveur)
    entetes = {"Authorization": f"Bearer {jeton}"}

    # Dernière seconde valide, puis l'instant d'expiration (exclu).
    connexion.expire_le = heure_serveur + timedelta(seconds=1)
    assert client.get("/moi", headers=entetes).status_code == 200
    connexion.expire_le = heure_serveur
    assert client.get("/moi", headers=entetes).status_code == 401


def test_duree_de_session_bornee(session: Session, compte: dict, heure_serveur) -> None:
    utilisateur = session.get(Utilisateur, compte["id"])
    _, connexion = ouvrir_session(session, utilisateur, heure_serveur)
    assert connexion.expire_le - connexion.cree_le == DUREE_SESSION


# --- Déconnexion ---------------------------------------------------------------


def test_deconnexion_invalide_le_jeton(client: TestClient, compte: dict) -> None:
    jeton = _connexion(client).json()["access_token"]
    entetes = {"Authorization": f"Bearer {jeton}"}

    assert client.post("/deconnexion", headers=entetes).status_code == 204
    assert client.get("/moi", headers=entetes).status_code == 401


def test_deconnexion_ne_touche_pas_les_autres_sessions(
    client: TestClient, compte: dict
) -> None:
    premier = _connexion(client).json()["access_token"]
    second = _connexion(client).json()["access_token"]

    client.post("/deconnexion", headers={"Authorization": f"Bearer {premier}"})

    assert (
        client.get("/moi", headers={"Authorization": f"Bearer {second}"}).status_code
        == 200
    )


def test_deconnexion_sans_session_refusee(client: TestClient) -> None:
    assert client.post("/deconnexion").status_code == 401


# --- Données fictives ----------------------------------------------------------


def test_comptes_fictifs_se_connectent_avec_le_mot_de_passe_de_demo(
    client: TestClient, session: Session
) -> None:
    inserer_donnees_fictives(session)

    for email in ("alex.martin@example.test", "sam.durand@example.test"):
        reponse = client.post(
            "/connexion", json={"email": email, "mot_de_passe": MOT_DE_PASSE_DEMO}
        )
        assert reponse.status_code == 200


def test_seed_donne_un_mot_de_passe_aux_anciens_comptes_fictifs(
    session: Session,
) -> None:
    inserer_donnees_fictives(session)
    alex = session.scalar(
        select(Utilisateur).where(Utilisateur.email == "alex.martin@example.test")
    )
    alex.password_hash = HASH_INUTILISABLE

    inserer_donnees_fictives(session)

    assert alex.password_hash.startswith("$argon2id$")
