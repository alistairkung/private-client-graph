"""Allow an internal Dense comparison job to retain a private canonical result."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('dense_intake_jobs', sa.Column('comparison_state', JSONB(), nullable=True))
    op.drop_constraint('dense_job_proposal', 'dense_intake_jobs', type_='check')
    op.create_check_constraint(
        'dense_job_result', 'dense_intake_jobs',
        "(CASE WHEN proposal_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN comparison_state IS NOT NULL THEN 1 ELSE 0 END) = "
        "CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END",
    )


def downgrade() -> None:
    op.create_check_constraint('dense_job_proposal', 'dense_intake_jobs',
                               "(status = 'succeeded') = (proposal_id IS NOT NULL)")
    op.drop_constraint('dense_job_result', 'dense_intake_jobs', type_='check')
    op.drop_column('dense_intake_jobs', 'comparison_state')
