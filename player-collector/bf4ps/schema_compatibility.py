"""Explicitly reviewed schema compatibility; unknown revisions fail closed."""
RUNTIME_BUDGET_REVISION = "0028_runtime_budget_range"
VEHICLE_RANK_COVER_REVISION = "0029_vehicle_rank_cover_idx"
WEAPON_RANK_COVER_REVISION = "0030_weapon_rank_cover_idx"
GENERAL_RANK_REVISIONS = frozenset({
    "0026_general_rank_snapshots", "0027_soldier_ban_status",
    RUNTIME_BUDGET_REVISION, VEHICLE_RANK_COVER_REVISION, WEAPON_RANK_COVER_REVISION,
})
COMPACT_V2_REVISIONS = GENERAL_RANK_REVISIONS | {
    "0023_compact_exclusion_guard", "0024_profile_lookup_idx",
    "0025_compact_lookup_fk_idx",
}
COMPACT_REVISIONS = COMPACT_V2_REVISIONS | {
    "0020_compact_rank_snapshots", "0021_reconcile_player_exclusions",
    "0022_compact_blocks_only_format",
}
FEEDER_REVISIONS = GENERAL_RANK_REVISIONS - {"0026_general_rank_snapshots"}
COLLECTOR_REVISIONS = COMPACT_REVISIONS | {
    "0008_runtime_budgets", "0009_manual_requests",
    "0010_manual_api_function", "0011_manual_verification",
    "0012_manual_verify_api", "0013_indexed_equipment_rankings",
    "0014_equipment_populations", "0015_rank_generations",
    "0016_rank_scope_versions", "0017_rank_immutable_scores",
    "0018_distributed_rank_queue", "0019_soldier_search_trigrams",
}
