from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

DUREE_MAXIMALE = timedelta(days=30)
# Forme minimale d'une adresse : la vraie preuve est un e-mail de confirmation,
# hors du périmètre de ce projet.
FORME_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class EquipementOut(BaseModel):
    """Ce que l'API expose d'un équipement ; découplé du modèle SQLAlchemy."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nom: str
    description: str | None


class ReservationIn(BaseModel):
    """Demande envoyée par le client : ni utilisateur, ni statut (fixés par l'API)."""

    # Un champ inconnu (`statut`, `utilisateur_id`...) est refusé, pas ignoré.
    model_config = ConfigDict(extra="forbid")

    equipement_id: int
    # AwareDatetime : une date sans fuseau est refusée (422).
    debut: AwareDatetime
    fin: AwareDatetime

    @field_validator("debut", "fin")
    @classmethod
    def en_utc(cls, valeur: datetime) -> datetime:
        return valeur.astimezone(UTC)

    @model_validator(mode="after")
    def periode_valide(self) -> ReservationIn:
        if self.fin <= self.debut:
            raise ValueError("La fin doit être après le début")
        if self.fin - self.debut > DUREE_MAXIMALE:
            raise ValueError("La durée maximale est de 30 jours")
        return self


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    equipement_id: int
    # Reste lisible même si l'équipement a quitté le catalogue.
    equipement_nom: str
    # Prénom et nom seulement : l'écran du responsable n'a pas besoin de l'e-mail.
    emprunteur_nom: str
    debut: datetime
    fin: datetime
    statut: str
    # Heures réelles ; vides tant que l'événement n'a pas eu lieu.
    retire_le: datetime | None
    rendu_le: datetime | None
    # Calculé à chaque réponse d'après l'heure serveur, jamais stocké.
    en_retard: bool = False


class InscriptionIn(BaseModel):
    """Création de compte. Pas de champ `role` : un compte public est toujours
    emprunteur, et tout champ inconnu est refusé."""

    model_config = ConfigDict(extra="forbid")

    nom: str = Field(min_length=1, max_length=100)
    prenom: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=255, pattern=FORME_EMAIL)
    # 12 caractères minimum, 128 maximum (borne le coût du hash).
    mot_de_passe: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def email_en_minuscules(cls, valeur: str) -> str:
        return valeur.lower()


class ConnexionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=255)
    mot_de_passe: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def email_en_minuscules(cls, valeur: str) -> str:
        return valeur.lower()


class UtilisateurOut(BaseModel):
    """Jamais de hash ni de jeton dans une réponse."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    nom: str
    prenom: str
    email: str


class JetonOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expire_le: datetime
