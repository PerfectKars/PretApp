"""contrainte de disponibilite

Revision ID: a7c1e5d90b24
Revises: 32587d4b8f8b
Create Date: 2026-12-01 12:30:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c1e5d90b24"
down_revision: str | Sequence[str] | None = "32587d4b8f8b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # btree_gist : permet à un index GiST de comparer aussi un entier avec `=`.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    # Écrite à la main : Alembic ne détecte pas les contraintes d'exclusion.
    op.execute(
        """
        ALTER TABLE reservation
        ADD CONSTRAINT ex_reservation_periode_bloquante
        EXCLUDE USING gist (
            equipement_id WITH =,
            tstzrange(debut, fin, '[)') WITH &&
        )
        WHERE (statut IN ('approved', 'collected'))
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ex_reservation_periode_bloquante", "reservation")
    # L'extension reste installée : d'autres objets de la base peuvent s'en servir.
