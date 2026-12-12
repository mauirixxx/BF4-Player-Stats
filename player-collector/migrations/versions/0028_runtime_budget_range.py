"""Allow positive runtime budgets without a fixed fleet ceiling."""
from alembic import op

revision = "0028_runtime_budget_range"
down_revision = "0027_soldier_ban_status"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("runtime_budgets_physical_range", "runtime_budgets", type_="check")
    op.create_check_constraint("runtime_budgets_physical_range", "runtime_budgets",
                               "physical_dispatches_per_hour > 0")


def downgrade():
    # PostgreSQL rejects this constraint if the configured budget exceeds 5760.
    # Reduce the runtime budget explicitly before downgrading.
    op.drop_constraint("runtime_budgets_physical_range", "runtime_budgets", type_="check")
    op.create_check_constraint("runtime_budgets_physical_range", "runtime_budgets",
                               "physical_dispatches_per_hour BETWEEN 1 AND 5760")
