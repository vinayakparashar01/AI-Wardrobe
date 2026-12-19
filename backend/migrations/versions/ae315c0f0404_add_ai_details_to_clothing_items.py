"""add ai_details to clothing_items

Revision ID: ae315c0f0404
Revises: 9485ff946b5f
Create Date: 2026-12-19 16:39:07.338889

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'ae315c0f0404'
down_revision: Union[str, Sequence[str], None] = '9485ff946b5f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'clothing_items',
        sa.Column(
            'ai_details',
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('clothing_items', 'ai_details')
