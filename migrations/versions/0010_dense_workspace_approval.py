"""Record the approval commitment of a synthetic Workspace Dense job."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('dense_intake_jobs', sa.Column('workspace_approval', JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('dense_intake_jobs', 'workspace_approval')
