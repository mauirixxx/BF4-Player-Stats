from bf4ps.schema_compatibility import (
    COLLECTOR_REVISIONS, FEEDER_REVISIONS, GENERAL_RANK_REVISIONS,
    COMPACT_REVISIONS, COMPACT_V2_REVISIONS, RUNTIME_BUDGET_REVISION,
    VEHICLE_RANK_COVER_REVISION, WEAPON_RANK_COVER_REVISION,
)


def test_additive_runtime_budget_and_rank_cover_revisions():
    for revisions in (COLLECTOR_REVISIONS, FEEDER_REVISIONS,
                      GENERAL_RANK_REVISIONS, COMPACT_REVISIONS,
                      COMPACT_V2_REVISIONS):
        assert RUNTIME_BUDGET_REVISION in revisions
        assert VEHICLE_RANK_COVER_REVISION in revisions
        assert WEAPON_RANK_COVER_REVISION in revisions
        assert "0027_soldier_ban_status" in revisions
        assert "9999_unknown" not in revisions


def test_minimum_schema_boundaries():
    assert "0008_runtime_budgets" in COLLECTOR_REVISIONS
    assert "0007_physical_dispatch_gate" not in COLLECTOR_REVISIONS
    assert "0020_compact_rank_snapshots" in COMPACT_REVISIONS
    assert "0020_compact_rank_snapshots" not in COMPACT_V2_REVISIONS
    assert "0026_general_rank_snapshots" in GENERAL_RANK_REVISIONS
    assert "0026_general_rank_snapshots" not in FEEDER_REVISIONS
