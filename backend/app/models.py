from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    column,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Role(StrEnum):
    EMPRUNTEUR = "emprunteur"
    RESPONSABLE = "responsable"


class Statut(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    COLLECTED = "collected"
    RETURNED = "returned"


# Statuts qui occupent l'équipement sur leur période.
STATUTS_BLOQUANTS = (Statut.APPROVED, Statut.COLLECTED)
CONTRAINTE_DISPONIBILITE = "ex_reservation_periode_bloquante"


def _valeurs_sql(valeurs: type[StrEnum] | tuple[StrEnum, ...]) -> str:
    return ", ".join(f"'{membre.value}'" for membre in valeurs)


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    __table_args__ = (CheckConstraint(f"role IN ({_valeurs_sql(Role)})", name="role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(String(20))
    nom: Mapped[str] = mapped_column(String(100))
    prenom: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))

    # passive_deletes : l'ORM laisse la FK RESTRICT refuser la suppression
    # au lieu de vider reservation.utilisateur_id.
    reservations: Mapped[list[Reservation]] = relationship(
        back_populates="utilisateur", passive_deletes="all"
    )


class SessionConnexion(Base):
    """Connexion ouverte : le jeton lui-même n'est jamais stocké, seulement son
    empreinte SHA-256. Une fuite de la base ne donne donc aucune session valide."""

    __tablename__ = "session_connexion"

    id: Mapped[int] = mapped_column(primary_key=True)
    # CASCADE : sans utilisateur, ses connexions n'ont plus de sens.
    utilisateur_id: Mapped[int] = mapped_column(
        ForeignKey("utilisateur.id", ondelete="CASCADE"), index=True
    )
    jeton_hash: Mapped[str] = mapped_column(String(64), unique=True)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expire_le: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    utilisateur: Mapped[Utilisateur] = relationship()


class Equipement(Base):
    __tablename__ = "equipement"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    reservable: Mapped[bool] = mapped_column(default=True)

    # passive_deletes : l'ORM laisse la FK RESTRICT refuser la suppression
    # au lieu de vider reservation.equipement_id.
    reservations: Mapped[list[Reservation]] = relationship(
        back_populates="equipement", passive_deletes="all"
    )


class Reservation(Base):
    __tablename__ = "reservation"
    __table_args__ = (
        CheckConstraint(f"statut IN ({_valeurs_sql(Statut)})", name="statut"),
        CheckConstraint("fin > debut", name="fin_apres_debut"),
        CheckConstraint("rendu_le >= retire_le", name="retour_apres_retrait"),
        # Interdit deux réservations bloquantes du même équipement dont les
        # périodes [début, fin) se chevauchent, même en cas d'écritures simultanées.
        ExcludeConstraint(
            (column("equipement_id"), "="),
            (func.tstzrange(column("debut"), column("fin"), text("'[)'")), "&&"),
            where=text(f"statut IN ({_valeurs_sql(STATUTS_BLOQUANTS)})"),
            using="gist",
            name=CONTRAINTE_DISPONIBILITE,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT : impossible de supprimer un utilisateur ou un équipement référencé.
    utilisateur_id: Mapped[int] = mapped_column(
        ForeignKey("utilisateur.id", ondelete="RESTRICT"), index=True
    )
    equipement_id: Mapped[int] = mapped_column(
        ForeignKey("equipement.id", ondelete="RESTRICT"), index=True
    )
    debut: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fin: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    statut: Mapped[str] = mapped_column(String(20), default=Statut.PENDING)
    # Heures réelles de sortie et de retour, posées par le serveur : `debut` et `fin`
    # sont la période demandée, ces deux-là ce qui s'est vraiment passé.
    retire_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rendu_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    utilisateur: Mapped[Utilisateur] = relationship(back_populates="reservations")
    equipement: Mapped[Equipement] = relationship(back_populates="reservations")

    # Lus par l'API : l'écran affiche des noms, pas des identifiants.
    @property
    def equipement_nom(self) -> str:
        return self.equipement.nom

    @property
    def emprunteur_nom(self) -> str:
        return f"{self.utilisateur.prenom} {self.utilisateur.nom}"
