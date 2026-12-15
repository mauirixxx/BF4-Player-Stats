"""Add a covering raw vehicle index for compact ranking source queries.

Revision ID: 0029_vehicle_rank_cover_idx
Revises: 0028_runtime_budget_range

Only an index is added; row shapes, constraints, and collector scheduling
are unchanged. A concurrent build avoids blocking ordinary DML.
"""
from alembic import op

revision = "0029_vehicle_rank_cover_idx"
down_revision = "0028_runtime_budget_range"
branch_labels = None
depends_on = None


def upgrade():
    # A failed concurrent build can leave an invalid index with this name.
    # Deliberately fail closed if it already exists: IF NOT EXISTS could
    # silently stamp 0029 while that unusable index remains.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY ix_soldier_vehicle_stats_rank_cover "
            "ON public.soldier_vehicle_stats (vehicle_id, soldier_id) "
            "INCLUDE (kills, time_in_seconds, source_fetched_at)"
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY public.ix_soldier_vehicle_stats_rank_cover"
        )
