"""Store bounded synthetic Dense intake jobs and their finalized Source snapshots."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'dense_intake_jobs',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('subject', sa.Text(), nullable=False),
        sa.Column('request_id', sa.Uuid(), nullable=False),
        sa.Column('canonical_reference', sa.Text(), nullable=False),
        sa.Column('snapshot_digest', sa.Text(), nullable=False),
        sa.Column('snapshot', JSONB(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('stage', sa.Text(), nullable=True),
        sa.Column('failure', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('deadline', sa.DateTime(timezone=True), nullable=False),
        sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('attempts', JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('proposal_id', sa.Uuid(), nullable=True),
        sa.UniqueConstraint('subject', 'request_id', name='uq_dense_job_request'),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','uncertain','expired','cancelled')",
            name='dense_job_status',
        ),
        sa.CheckConstraint("(status = 'succeeded') = (proposal_id IS NOT NULL)", name='dense_job_proposal'),
        sa.CheckConstraint("(status IN ('queued','running')) = (snapshot IS NOT NULL)", name='dense_job_snapshot'),
    )
    active = sa.text("status IN ('queued','running')")
    for column in ('subject', 'canonical_reference'):
        op.create_index(f'uq_dense_job_active_{column}', 'dense_intake_jobs', [column],
                        unique=True, postgresql_where=active)
    op.create_index('uq_dense_job_running', 'dense_intake_jobs', ['status'], unique=True,
                    postgresql_where=sa.text("status = 'running'"))
    op.create_index('ix_dense_job_queue', 'dense_intake_jobs', ['created_at'],
                    postgresql_where=sa.text("status = 'queued'"))


def downgrade() -> None:
    op.drop_table('dense_intake_jobs')
