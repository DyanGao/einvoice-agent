"""disclosed decisions: what the decision engine decided without a person
(app/decide/engine.py, Disclosure), stored sealed beside its reasons. Empty
for decisions made before; the checks fill it the next time they run.

Revision ID: c4f9a2d6e8b1
Revises: b6e2f8a4d1c9
"""

import sqlalchemy as sa
from alembic import op

revision = "c4f9a2d6e8b1"
down_revision = "b6e2f8a4d1c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("decisions", sa.Column("disclosed", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    op.drop_column("decisions", "disclosed")
