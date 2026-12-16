"""Add a covering raw weapon index for compact ranking source queries.

Revision ID: 0030_weapon_rank_cover_idx
Revises: 0029_vehicle_rank_cover_idx

Additive only. Retain the existing kills-ordered production index until
the replacement and website catalog change have been verified.
"""
from alembic import op

revision = "0030_weapon_rank_cover_idx"
down_revision = "0029_vehicle_rank_cover_idx"
branch_labels = None
depends_on = None


def upgrade():
    # Fail closed on a conflicting name (including an interrupted,
    # invalid concurrent build) rather than silently stamping the revision.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY ix_soldier_weapon_stats_rank_cover "
            "ON public.soldier_weapon_stats (weapon_id, soldier_id) "
            "INCLUDE (kills, time_equipped_seconds, shots_fired, shots_hit, source_fetched_at)"
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY public.ix_soldier_weapon_stats_rank_cover"
        )
