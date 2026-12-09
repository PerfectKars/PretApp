"""Deux connexions PostgreSQL et deux transactions réellement simultanées.

La fixture `session` (une seule transaction annulée) ne peut pas le reproduire :
ces tests écrivent pour de vrai dans la base de test, puis nettoient.
"""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.disponibilite import (
    ConflitDisponibilite,
    RetraitImpossible,
    TransitionInterdite,
    approuver,
    retirer,
    verrouiller_equipement,
)
from app.models import (
    CONTRAINTE_DISPONIBILITE,
    Equipement,
    Reservation,
    Role,
    Statut,
    Utilisateur,
)


@pytest.fixture
def demandes(engine: Engine) -> Iterator[tuple[int, int]]:
    """Deux demandes `pending` sur le même équipement et la même période."""
    debut = datetime(2026, 11, 2, 10, tzinfo=UTC)
    with Session(engine) as session:
        utilisateur = Utilisateur(
            role=Role.EMPRUNTEUR,
            nom="Martin",
            prenom="Alex",
            email="concurrence@example.test",
            password_hash="!",
        )
        equipement = Equipement(nom="Trépied")
        reservations = [
            Reservation(
                utilisateur=utilisateur,
                equipement=equipement,
                debut=debut,
                fin=debut + timedelta(hours=2),
            )
            for _ in range(2)
        ]
        session.add_all(reservations)
        session.commit()
        ids = (reservations[0].id, reservations[1].id)
        utilisateur_id, equipement_id = utilisateur.id, equipement.id

    yield ids

    with Session(engine) as session:
        session.execute(delete(Reservation).where(Reservation.id.in_(ids)))
        session.execute(delete(Equipement).where(Equipement.id == equipement_id))
        session.execute(delete(Utilisateur).where(Utilisateur.id == utilisateur_id))
        session.commit()


def _attendre_un_blocage(engine: Engine, tache: Future) -> None:
    """Rend la main quand PostgreSQL signale une transaction en attente de verrou :
    la simultanéité est constatée, pas supposée d'après une durée."""
    requete = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    limite = time.monotonic() + 5
    while time.monotonic() < limite:
        assert not tache.done(), "La seconde transaction aurait dû attendre"
        with engine.connect() as connexion:
            if connexion.scalar(requete):
                return
        time.sleep(0.02)
    pytest.fail("Aucune transaction en attente de verrou")


def _approuver_en_sql(session: Session, reservation_id: int) -> None:
    session.execute(
        update(Reservation)
        .where(Reservation.id == reservation_id)
        .values(statut=Statut.APPROVED)
    )


def _statuts(engine: Engine, ids: tuple[int, int]) -> list[str]:
    with Session(engine) as session:
        requete = (
            select(Reservation.statut)
            .where(Reservation.id.in_(ids))
            .order_by(Reservation.id)
        )
        return list(session.scalars(requete))


def test_contrainte_seule_arbitre_deux_ecritures_simultanees(
    engine: Engine, demandes: tuple[int, int]
) -> None:
    """Sans aucun verrou applicatif : PostgreSQL refuse quand même la seconde."""
    premiere_id, seconde_id = demandes

    def seconde_ecriture() -> None:
        with Session(engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '10s'"))
            _approuver_en_sql(session, seconde_id)
            session.commit()

    with ThreadPoolExecutor(max_workers=1) as executeur:
        with Session(engine) as premiere:
            _approuver_en_sql(premiere, premiere_id)  # écrite, pas encore validée
            tache = executeur.submit(seconde_ecriture)
            _attendre_un_blocage(engine, tache)
            premiere.commit()

        with pytest.raises(IntegrityError, match=CONTRAINTE_DISPONIBILITE):
            tache.result(timeout=10)

    assert _statuts(engine, demandes) == [Statut.APPROVED, Statut.PENDING]


def test_deux_approbations_simultanees_une_seule_reussit(
    engine: Engine, demandes: tuple[int, int]
) -> None:
    premiere_id, seconde_id = demandes

    def seconde_approbation() -> None:
        with Session(engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '10s'"))
            approuver(session, session.get_one(Reservation, seconde_id))

    with ThreadPoolExecutor(max_workers=1) as executeur:
        with Session(engine) as premiere:
            reservation = premiere.get_one(Reservation, premiere_id)
            # Retient le commit d'`approuver` le temps que la seconde arrive.
            valider = premiere.commit
            tache: Future | None = None

            def commit_retarde() -> None:
                nonlocal tache
                premiere.flush()
                tache = executeur.submit(seconde_approbation)
                _attendre_un_blocage(engine, tache)
                valider()

            premiere.commit = commit_retarde
            approuver(premiere, reservation)

        assert tache is not None
        with pytest.raises(ConflitDisponibilite):
            tache.result(timeout=10)

    assert _statuts(engine, demandes) == [Statut.APPROVED, Statut.PENDING]


def test_annulation_et_validation_simultanees_ne_s_ecrasent_pas(
    engine: Engine, demandes: tuple[int, int]
) -> None:
    """La validation lit `pending` *avant* d'attendre le verrou : elle doit relire
    le statut après, sinon elle écraserait l'annulation."""
    premiere_id, _ = demandes
    chargee = threading.Event()

    def validation() -> None:
        with Session(engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '10s'"))
            reservation = session.get_one(Reservation, premiere_id)  # lit `pending`
            chargee.set()
            approuver(session, reservation)

    with ThreadPoolExecutor(max_workers=1) as executeur:
        with Session(engine) as annulation:
            reservation = annulation.get_one(Reservation, premiere_id)
            verrouiller_equipement(annulation, reservation.equipement_id)
            tache = executeur.submit(validation)
            assert chargee.wait(5)
            _attendre_un_blocage(engine, tache)
            reservation.statut = Statut.CANCELLED
            annulation.commit()

        with pytest.raises(TransitionInterdite):
            tache.result(timeout=10)

    assert _statuts(engine, demandes) == [Statut.CANCELLED, Statut.PENDING]


@pytest.fixture
def deux_periodes_successives(engine: Engine) -> Iterator[tuple[int, int]]:
    """Deux réservations `approved` du même équipement, l'une après l'autre : elles
    ne se chevauchent pas, la contrainte d'exclusion les accepte toutes les deux."""
    debut = datetime(2026, 11, 2, 10, tzinfo=UTC)
    with Session(engine) as session:
        utilisateur = Utilisateur(
            role=Role.EMPRUNTEUR,
            nom="Martin",
            prenom="Alex",
            email="retrait@example.test",
            password_hash="!",
        )
        equipement = Equipement(nom="Trépied")
        reservations = [
            Reservation(
                utilisateur=utilisateur,
                equipement=equipement,
                debut=debut + timedelta(hours=2 * i),
                fin=debut + timedelta(hours=2 * i + 2),
                statut=Statut.APPROVED,
            )
            for i in range(2)
        ]
        session.add_all(reservations)
        session.commit()
        ids = (reservations[0].id, reservations[1].id)
        utilisateur_id, equipement_id = utilisateur.id, equipement.id
    yield ids

    with Session(engine) as session:
        session.execute(delete(Reservation).where(Reservation.id.in_(ids)))
        session.execute(delete(Equipement).where(Equipement.id == equipement_id))
        session.execute(delete(Utilisateur).where(Utilisateur.id == utilisateur_id))
        session.commit()


def test_deux_retraits_simultanes_un_seul_sort_l_equipement(
    engine: Engine, deux_periodes_successives: tuple[int, int]
) -> None:
    """Chaque retrait est valide pris seul (sa propre période est en cours, rien
    n'est sorti). Sans verrou, les deux passeraient : l'équipement sortirait deux
    fois. Le second doit attendre, voir le premier, puis être refusé."""
    premiere_id, seconde_id = deux_periodes_successives
    debut = datetime(2026, 11, 2, 10, tzinfo=UTC)

    def second_retrait() -> None:
        with Session(engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '10s'"))
            reservation = session.get_one(Reservation, seconde_id)
            retirer(session, reservation, debut + timedelta(hours=2))

    with ThreadPoolExecutor(max_workers=1) as executeur:
        with Session(engine) as premier:
            reservation = premier.get_one(Reservation, premiere_id)
            verrouiller_equipement(premier, reservation.equipement_id)
            tache = executeur.submit(second_retrait)
            _attendre_un_blocage(engine, tache)
            reservation.statut = Statut.COLLECTED
            reservation.retire_le = debut
            premier.commit()

        with pytest.raises(RetraitImpossible):
            tache.result(timeout=10)

    assert _statuts(engine, deux_periodes_successives) == [
        Statut.COLLECTED,
        Statut.APPROVED,
    ]
