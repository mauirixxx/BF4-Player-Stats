# Alembic 0030 weapon ranking covering index (deployed 2026-12-16 UTC on RNT-02 PostgreSQL 16 port 5433)

Migration `0030_weapon_rank_cover_idx` follows `0029_vehicle_rank_cover_idx`. It adds non-unique B-tree index `public.ix_soldier_weapon_stats_rank_cover` on `public.soldier_weapon_stats`, keyed by `(weapon_id, soldier_id)`, including `(kills, time_equipped_seconds, shots_fired, shots_hit, source_fetched_at)`. The original primary key and the existing production-only kills-ordered index remain intact. No table rows, constraints, collection budgets or ranking retention semantics change.

- **Rationale:** on RNT-02 both the existing Xbox One weapon #150 accuracy source query and an alternative bitmap query hit the 120-second timeout. HypoPG estimated a 20.09 GiB covering index and roughly 34–48% lower planning costs across the sampled scopes, with index-only scans. These estimates are not measured execution times. The raw weapon table has approximately 218 million rows.
- **Deployment:** compatibility must be rolled out to all strict revision guards before migrating PostgreSQL 16 port 5433. Use concurrent creation in an Alembic autocommit block; verify the exact definition and both `indisvalid` and `indisready`. Do not silently stamp a pre-existing or invalid index. Downgrade concurrently drops only the new index. HypoPG is diagnostic, not a migration dependency.
- **Storage and safety:** production has an independently created `ix_soldier_weapon_stats_weapon_kills` index on `(weapon_id, kills DESC, soldier_id)` (~12 GiB). It is not created by the historical Alembic chain and is deliberately retained in 0030. The catalog query now checks existence per distinct cross-catalog weapon ID rather than scanning all matching positive rows. Verify production catalog/website/Discord and usage before a separate retirement migration; the new index cannot provide ordered kills Top 10 scans. 
- **Ranking rollout:** keep publishers and retention paused until a bounded weapon canary succeeds, its blocks decode correctly, and the superseded generation is deleted. Resume gradually; monitor live/unpointed generations, failures, physical compact/TOAST/WAL growth and autovacuum. The covering index is a query-performance improvement, not the retention fix.
- **Production verification (2026-12-16 UTC):** Alembic upgrade completed at 03:52:25 UTC (540.56 seconds including preflight and verification). Both the new covering index and the pre-existing kills index were valid and ready; definitions matched the intended keys and included columns. Measured sizes: covering index 16 GB, existing kills index 12 GB, database 175 GB, compact blocks 29 GB (PostgreSQL binary units). All 12 collectors ran image `bf4-player-stats:git-353fae7` and logged successful collection jobs after the revision change, with zero container restarts. The 10 compact publisher compatibility modules, RNT-02 ranking utilities, and TCOU queue feeder were updated before the migration. TCOU leaderboard catalog query was updated while preserving unrelated local changes and returned 174 weapon entries during verification.
- **Bounded weapon canary:** previously timed-out `weapon:150:xboxone:accuracy` completed publication in 7.18 seconds (end-to-end, versus the earlier 120-second source-query timeout). New generation 722720 had 150,464 rows in 151 blocks, all decoded and validated; superseded generation 720344 and its blocks were removed. Global published scopes remained 2,624, active leases zero, historical nonpublished generations unchanged (52 validated, one failed), and compact relation remained 29 GB at the displayed precision. Neither the ordinary publisher fleet nor the paused retention timers were resumed by this canary. Controlled multi-scope soak and storage monitoring remain necessary before restoring all publishers. The old kills index remains in place; no retirement migration was applied.

# Alembic 0029 vehicle ranking covering index (deployed 2026-12-15 UTC on RNT-02 PostgreSQL 16 port 5433)

Migration `0029_vehicle_rank_cover_idx` follows `0028_runtime_budget_range`. It adds the non-unique B-tree index `public.ix_soldier_vehicle_stats_rank_cover` to `public.soldier_vehicle_stats`, with key columns `(vehicle_id, soldier_id)` and included columns `(kills, time_in_seconds, source_fetched_at)`. The original primary key `(soldier_id, vehicle_id)` is unchanged. No tables, row shapes, domains, privileges, or runtime-budget values change.

- **Rationale (2026-12-15):** on RNT-02 (PostgreSQL 16, port 5433), two bounded vehicle publications exceeded the existing 120-second source-query timeout. HypoPG 1.4.6 estimated the covering index at 5.21 GiB and selected an index-only scan for four representative vehicle ranking queries. Estimated planner costs fell by 80.7–93.0%; these are not measured runtimes or a guarantee of heap-free scans. A narrower two-key index had modest predicted benefit for the two failed console scopes.
- **Migration:** use Alembic's autocommit block with `CREATE INDEX CONCURRENTLY`; downgrade drops only this index concurrently. No `IF NOT EXISTS` on upgrade: a failed concurrent creation can leave an invalid index; inspect `pg_index.indisvalid` and `indisready` and the definition before retrying. If the failed index is invalid, deliberately drop that index concurrently before retrying; if the name instead belongs to a valid index, stop and reconcile the definition and revision rather than blindly dropping or stamping.
- **Rollout:** deploy the shared compatibility allowlist to all collectors, queue feeder, compact publishers/retention and general ranking utilities **before** migrating the production primary. Verify a valid, ready index and the exact key/include order. Keep ranking publishers paused until a bounded real-data canary completes and its superseded generation is safely removed. Monitor index size, collector latency, WAL and storage churn; this index is not a fix for compact TOAST retention.
- **Production verification (2026-12-15 UTC):** migration completed at 21:21:46 UTC after 192.68 seconds. Alembic head is `0029_vehicle_rank_cover_idx`; the exact B-tree index definition matched the migration, with `indisvalid=true` and `indisready=true`. Measured index size 4,276 MB (~4.18 GiB), database 159 GB, compact blocks 29 GB (PostgreSQL binary units). All 12 production collectors run `bf4-player-stats:git-72ac617` and recorded successful jobs after the revision change; the shared compatibility module was also updated for the compact publishers, RNT-02 rank utilities, and TCOU queue feeder.
- **Bounded vehicle canaries:** the previously timed-out `vehicle:20:ps4:kills` and `vehicle:40:xboxone:kills` scopes completed in 31.37 s and 8.62 s respectively. Generations 722718 and 722719 contained 202,855 and 127,796 rows; all 331 blocks decoded successfully, and both superseded generations and their blocks were removed. Global scope count remained 2,624, with zero active leases and unchanged historical nonpublished generation counts. General and compact ranking timers remain paused pending the remaining weapon ranking canary and controlled publisher rollout. These are end-to-end publication times, not isolated query timings; the earlier attempts hit the 120-second source query timeout.
- HypoPG is an optional diagnostic extension, not a migration dependency. 0029 does not install it or depend on hypothetical indexes.

# Alembic 0028 runtime budget range (deployed 2026-12-14 UTC on RNT-02 PostgreSQL 16 port 5433)

Migration `0028_runtime_budget_range` follows `0027_soldier_ban_status`. The singleton `runtime_budgets` table retains its boolean primary key, integer `physical_dispatches_per_hour` and `background_slots_per_hour`, and timestamptz `updated_at`. The physical budget must be positive; the background budget must be between 1 and the physical budget. The former 5760 ceiling is removed (the integer type still bounds representable values). Existing values are unchanged by migration. Downgrade requires reducing both budgets to at most 5760 first. Per-egress pacing is unchanged.

# Alembic 0027 production verification — 2026-11-23 UTC

Standalone `bf4ps-db` upgraded from `0026_general_rank_snapshots` to `0027_soldier_ban_status` and verified with PostgreSQL: nine documented columns, zero initial rows. BA import and BF4DB refresh workers remain inactive.

## General Ranking Monitor live host telemetry (2026-11-23 UTC)

- Installed `bf4ps-general-rank-telemetry.service` on `bf4ps-db` with `DynamicUser=yes`, no database credentials, read-only system information, and `NoNewPrivileges` / `ProtectSystem=strict`. The HTTP listener binds only `192.168.10.66:8769` and allows requests only from the `tcou` internal IP `192.168.10.71` (or loopback). It exposes no authentication material; never expose this port to the Internet.
- The existing authenticated `/bf4ps-admin-api/general-ranking-status` endpoint on `tcou` now retrieves host telemetry with a 1.5-second timeout, while preserving the existing PostgreSQL snapshot data if host telemetry is unavailable.
- The General Ranking Monitor shows the current publisher metric/platform and elapsed time from `/proc` (the in-progress generation is not visible in a separate DB transaction until commit), the running refresh-script process, timer enablement, host-wide CPU utilization, 1/5/15-minute load averages, core count, available memory, swap use, and database filesystem free space. CPU utilization is measured between successive requests; the first sample may be unavailable.
- Source: `player-collector/scripts/bf4ps_general_rank_telemetry.py`, `website/api/admin_console_api.py`, `website/site/admin-general-ranking.html`. The deployed telemetry unit file is `/etc/systemd/system/bf4ps-general-rank-telemetry.service`.
- Validation: internal host endpoint returned active publisher, enabled timer, and live `defuse_score/all` process; monitor page HTTP 200; unauthenticated admin API HTTP 401; JavaScript syntax validated; admin service active.

## General ranking refresh rollout and filtered reader (2026-11-23 UTC)

- Installed `bf4ps-general-rank-refresh.service` and `bf4ps-general-rank-refresh.timer` on standalone `bf4ps-db`; first sequential run started at 06:57 UTC, with the first refreshed `kills/all` generation 2 successfully published (654,592 rows in 68.76 seconds). All 56 combinations (14 metrics × 4 platforms) are queued sequentially; **do not treat the initial run as complete until the service reports DONE**.
- Timer runs twice daily at 00:15 and 12:15 UTC, with up to 10 minutes randomized delay. Script installed at `/usr/local/sbin/bf4ps-general-rank-refresh.py`; dedicated code/venv at `/opt/bf4ps-general-rank-0026`. Script source committed to `player-collector/scripts/bf4ps_general_rank_refresh.py`. Publishers use local PostgreSQL peer authentication as the `postgres` OS account and a global advisory lock.
- After each successful scope publication, retention deletes at most two obsolete generations, retaining the two newest generations per metric/platform and never deleting a currently published generation. Cleanup is executed outside the publication transaction. Monitor total database size and WAL while the initial backfill proceeds.
- Live `kills/all` name/alias search previously timed out at 20 seconds (HTTP 503); optimized candidate-first snapshot lookup returned HTTP 200 in **0.65 seconds** for `mauirixxx` (one match). Division 1 returned HTTP 200 in **1.63 seconds** (19,637 matching soldiers). This is deployed to `tcou` and committed in `website/api/general_rank_snapshot_reader.py`.
- Historical pre-0026 text below is retained as historical planning context. Current production Alembic head is 0026; the standalone primary has no physical replicas.

## Production general leaderboard snapshot reader activation (2026-11-23 UTC)

- The live `bf4ps-leaderboard-api.service` on `tcou` now selects published general-ranking snapshots when available and falls back to the original calculation for unpublished metric/platform scopes.
- Production `kills/all` generation 1 is active, population 654,592. Snapshot fast-path for unfiltered pages selects at most the requested page by `(generation_id, position)` and enriches the visible soldiers; live HTTP `/general-leaderboard?metric=kills&platform=all&page=1&page_size=50` returned HTTP 200 in approximately **0.069 s**. Local Python query took approximately **0.20 s**. Other metrics/platforms still require their own publications.
- Granted `SELECT` on `public.general_rank_generations`, `public.general_rank_rows`, and `public.general_rank_published` to website database role `bf4ps_stage9c_d2` on the standalone primary. This was an operational privilege grant applied after migration; retain it in future provisioning and reconcile grants into migration tooling when planning a fresh installation.
- Source: `website/api/general_rank_snapshot_reader.py`, `website/api/general_rank_snapshot_fast.py`, and `website/api/general_leaderboard.py`. The original query is preserved as the fallback and on-host backup `general_leaderboard.py.pre-snapshot-0026`.
- Snapshot refresh scheduling, other 55 scopes, retention, and optimized search/division filtering remain outstanding. The unfiltered fast path reports published population; if a soldier is removed after publication, visible-page enrichment skips the missing soldier until republished.

## Production 0026 rollout and first general-ranking canary (2026-11-23 UTC)

- **Deployed:** Alembic `0026_general_rank_snapshots` on standalone `bf4ps-db`; verified live head `0026_general_rank_snapshots`.
- Updated compatibility guards on ten collector containers (MAK-01/02/03/04/06, HNL-01/02/03, KAH-01, RNT-01) and four compact publishers (MAK-01/02/03/04). All containers observed running after restart. Collector scripts were patched in-place and a `bf4-player-stats:collector-schema-0026-guard` image saved per host; use that image or a fresh build for future container recreation, rather than the old `collector-schema-0025` image. Backup copies of modified scripts retained.
- First production `kills/all` publication succeeded: generation 1, population **654,592**, elapsed **53.959 seconds**. Direct recomputation population **654,592**; top-50 comparison **0 mismatches** (soldier ID, value, rank, position). Comparison query elapsed **6.62 seconds**.
- Baseline WAL LSN `90/9D8D9B8`; after `90/195AA000`, difference **260,163,144 bytes** (includes concurrent writes). Database size **292,833,229,847** to **292,963,834,903 bytes** (includes concurrent writes).
- **Not yet deployed:** website general-ranking snapshot reader, automated general-ranking refresh, general-ranking generation retention. The website's existing general leaderboard remains the live-calculation path and may still time out. Other metric/platform snapshots are not published.
- Historical statements below that say 0026 is proposed/unapplied describe the **pre-rollout** state; the current production head is 0026. Never reintroduce obsolete replica gates.

> **Production topology correction — 2026-11-20 UTC:** BF4PS production now runs on the standalone PostgreSQL 16 primary `bf4ps-db` (`192.168.10.66`). **There is no BF4PS streaming-replica fleet.** The former MAK-DB-02 / MAK-DB-01 / HNL-DB-01 / RNT-DB-01 / KAH-DB-01 topology is retired **for BF4PS**. Those hosts may still run PostgreSQL for other purposes; their health, WAL replay and disk headroom are not BF4PS rollout gates. Historical fleet observations below are dated history, not current deployment instructions. The new primary uses `/fast/pgdata` (observed online with ~761 GB free on 2026-11-20); `/fast/pgfast` is a separate filesystem. Current live Alembic revision must be reverified on `bf4ps-db` before applying 0026; the repository records 0025 as the last confirmed deployed revision and 0026 as proposed. The standalone ranking gate must not be replaced with the obsolete replica-dependent gate.\n\n# BF4 Player Stats database schema reference

Status: **developer reference for the current Alembic head**

Last confirmed deployed Alembic revision: `0025_compact_lookup_fk_idx` on the former primary (2026-11-06); **verify the live revision on the new standalone `bf4ps-db` primary before migration**. Repository includes proposed `0026_general_rank_snapshots`, not yet confirmed deployed. The former replica fleet observations are historical.

## Standalone BF4PS primary ranking admission gate (2026-11-20)

The production database moved to `bf4ps-db` (192.168.10.66) as an intentionally
standalone PostgreSQL 16 primary. The existing `public.bf4ps_rank_gate_ready()`
function was deployed outside Alembic and hardcoded a `mak_db_01` physical
replica. That requirement is impossible on the new primary.

The tracked operational SQL in
`player-collector/deploy/sql/rank_gate_standalone_primary.sql` replaces only
that function. It requires: primary (not recovery); gate armed for the current
postmaster after the last ranking success; the gate's target WAL LSN locally
flushed; **zero physical replication slots**; and **zero WAL sender replicas**.
Any future replica or slot causes the gate to fail closed until its topology
policy is deliberately updated. This protects local WAL durability, **not**
replica replay or HA. The separate gate arm function and grants remain intact.
The function is an operational SQL artifact, not an Alembic schema revision:
the production Alembic head stays at `0025_compact_lookup_fk_idx`; the proposed
`0026` remains unapplied. Never rerun the historical
`website/scripts/provision_rank_continuous_gate.sql` on this primary because
it reinstalls the obsolete four-replica gate.

## Proposed 0026 general ranking snapshot schema (NOT DEPLOYED)

Migration `0026_general_rank_snapshots` extends `0025_compact_lookup_fk_idx` with independent general ranking tables. This migration exists in source only; production remains at 0025 until rollout verification.

- `general_rank_generations`: identity bigint `generation_id` PK, `metric` (14 allowlisted general metrics), `platform` (`all`, `pc`, `ps4`, `xboxone`), nonnegative `population`, `created_at`, nullable `completed_at`.
- `general_rank_rows`: composite PK (`generation_id`, `position`); generation FK CASCADE; `soldier_id` bigint, `value` bigint, `rank` bigint, `division` smallint 1–10, nullable `hours_source_seconds` bigint. Unique (`generation_id`, `soldier_id`). Index (`generation_id`, `division`, `position`). `soldier_id` deliberately has no FK to mutable `soldiers`: immutable snapshots may retain a deleted identity until next publication; the reader must join current soldiers and exclude missing identities.
- `general_rank_published`: PK (`metric`, `platform`), generation FK (restrict deletion while published), `published_at`. Publisher must verify generation scope, row count and completion before atomically updating pointer; fencing and refresh/retention are implementation requirements, not provided by migration.

Do not apply this migration until writer/reader parity and capacity testing is complete.

## 0025 fleet rollout (2026-11-06 UTC)

- Production Alembic revision `0025_compact_lookup_fk_idx` verified on MAK-DB-02 and replicas MAK-DB-01, HNL-DB-01, RNT-DB-01; KAH-DB-01 not independently verified.
- Four compact-ranking services MAK-01 through MAK-04 and MAK-01 compact retention updated for revision 0025; verified publication and deletion.
- All nine standard production collector containers (MAK-01/02/03/04, HNL-01/02/03, KAH-01, RNT-01) rebuilt with updated startup and operator-control revision guards as `bf4-player-stats:collector-schema-0025`, restarted, and verified running with successful collection logs. Previous containers retained as `bf4ps-production-collector-pre0025` for rollback.
- `repair_weapon_leaderboard.py` and `repair_vehicle_leaderboard.py` revision guards updated in repository; these are maintenance tools, not continuously running services.
- Platoon and website service code examined for strict 0023/0024 Alembic revision checks; no matching active guard found. The website admin console displays Alembic revision but does not enforce it in the inspected path.
- This migration is additive; no additional Alembic upgrade is required on collector hosts, which share the production PostgreSQL primary. Ensure future collector images incorporate these guard updates rather than reverting to `collector-cooldown-0023`.

## Ranking gate recovery and storage findings (2026-11-12 UTC)

- Four compact scheduler nodes MAK-01..04 receive a code-only stale/idle gate recovery path. When the existing `bf4ps_rank_gate_ready()` fails, a scheduler checks no active job leases and that no publication succeeded within 2 minutes; no more than once per 5 minutes it invokes the existing SECURITY DEFINER `bf4ps_rank_gate_arm()`. This records a new WAL replay target; the existing replication gate remains authoritative. The scheduler role is intentionally not granted direct access to the private WAL gate table. This is an operational self-healing mitigation, not a proof that the underlying finish/arm race cannot recur.
- On MAK-DB-02 at 2026-11-12 04:33 UTC: database ~346 GB, compact blocks ~299 GB (of which ~297 GB is TOAST), estimated 12.85 million dead compact block tuples versus 2.15 million live, and ~178 GiB filesystem available. The compact blocks dominate storage growth; discovered soldiers are not the dominant size contributor.
- Autovacuum was actively scanning `pg_toast.pg_toast_981356`; ordinary VACUUM can reuse space but does not necessarily shrink the on-disk relation. Avoid VACUUM FULL or unplanned rewrites on this active ~299 GB relation; monitor disk, vacuum progress, generation retention, and publication rates before expanding writers.

## Compact publisher backpressure (production, revision 0030)

The scheduler and exact-scope claim both consult `bf4ps.compact_pressure`. Admission is rechecked after acquiring the singleton `equipment_rank_capacity` lock, before acquiring a job. No Alembic migration or database grant is required. Each production publisher must have an operator-configured integer GiB ceiling in `player-collector/compact-pressure-limit-gib.txt` (not committed to source); absent or invalid settings/telemetry fail closed. The ceiling uses catalog-derived TOAST total physical bytes, not live payload or reclaimable bytes. It is deliberately fixed across restarts; choose it from the verified post-maintenance baseline, not a moving baseline. Do not silently raise it on a pressure trip.

Default admission: at most two simultaneous builds (also subject to the existing global capacity), 120 recently successful/failed/claimed distinct scopes per rolling hour and a 12-hour minimum per-scope refresh. At 2,000,000 estimated dead TOAST chunks, admission drops to one simultaneous build and 30 scopes/hour; at 5,000,000 or the configured physical ceiling, new work pauses. Already claimed builds may complete. Statistics are estimates and can lag; the independent scope budget and physical ceiling are necessary safeguards, not an exact disk quota. A failed telemetry read denies new claims. The throttled tier provides conservative recovery but does not persist a separate hysteresis latch. Direct production one-scope runs use the same checks; scratch behavior remains unchanged. The existing WAL gate remains authoritative. These initial conservative thresholds require a sustained soak and review before any increase.

## Admin compact vacuum observation (PostgreSQL 16, revision 0030)
 
`website/scripts/provision_admin_compact_vacuum.sql` provisions the read-only `public.bf4ps_admin_compact_vacuum()` SECURITY DEFINER function, separate from the Alembic revision chain. Install as the trusted database owner; revoke PUBLIC execution and grant EXECUTE only to `bf4ps_admin_moderation`. The function returns JSONB with `available`, `vacuum` and `toast_vacuum`, restricted to the compact block relation and its catalog-identified TOAST relation in the current database. No SQL text, arbitrary session details or broad `pg_read_all_stats` grant is exposed to the admin API. Each progress record includes phase, elapsed seconds, initial heap block total, block size, scanned/vacuumed blocks, completed index passes and current dead tuple batch count. A missing function, hidden progress or query failure means unknown, not idle. Scan percentage is not the percentage of total VACUUM completed, and the initial heap can be smaller than the current relation.

## Production compact-block autovacuum settings (2026-11-06)

`public.equipment_rank_compact_blocks` uses table-local reloptions: `autovacuum_vacuum_scale_factor=0.01`, `autovacuum_vacuum_threshold=1000`, `autovacuum_analyze_scale_factor=0.02`. Applied on MAK-DB-02 to encourage earlier vacuum during continuous generation turnover. This is a production reloptions setting, not an Alembic migration; verify against `pg_class.reloptions` during future provisioning. Vacuum reuses dead space but does not delete retained ranking generations or necessarily shrink database files.

## Mandatory SQL development rule

**Before writing or modifying SQL, persistence code, integration harnesses, or operational queries, consult this document AND the current Alembic migrations. Never infer a table, column, relationship, timestamp name, or row shape from memory or naming conventions.**

The Alembic migration chain remains the executable source of truth. This document is the human-readable map. If they disagree, stop and reconcile the documentation before continuing implementation.

For live validation, PostgreSQL introspection (`information_schema`, `pg_catalog`, or SQLAlchemy `inspect()`) may additionally be used to confirm that the target database is actually at the expected migration revision.

## Migration chain

| Revision | Parent | Change |
|---|---|---|
| `0001_initial_schema` | base | Initial BF4PS schema |
| `0002_drop_gun_master_score` | `0001_initial_schema` | Removes non-authoritative `gun_master_score` from detailed current/history |
| `0003_request_gates` | `0002_drop_gun_master_score` | Adds PostgreSQL-coordinated outbound request gates |
| `0004_stage9c_supervision_runs` | `0003_request_gates` | Adds inert Stage 9C watchdog run/lease state (no data backfill or activation) |
| `0005_stage9c_dispatch_ledger` | `0004_stage9c_supervision_runs` | Adds durable outbound dispatch ledger |
| `0006_stage9c_soak_round_ledger` | `0005_stage9c_dispatch_ledger` | Adds Stage 9C soak run/round/job ledgers; originally designated scratch-only, but production was independently observed at this revision on 2026-10-14 UTC |
| `0007_physical_dispatch_gate` | `0006_stage9c_soak_round_ledger` | Adds request ordinal and physical-request uniqueness to outbound dispatches; does not activate collection |
| `0008_runtime_budgets` | `0007_physical_dispatch_gate` | Fleet physical dispatch and background admission ceilings |
| `0009_manual_requests` | `0008_runtime_budgets` | Inert manual request ledger and cooldown anchors; no website role or public API |
| `0010_manual_api_function` | `0009_manual_requests` | Restricted manual-request SQL API |
| `0011_manual_verification` | `0010_manual_api_function` | Pending Battlelog soldier verification |
| `0012_manual_verify_api` | `0011_manual_verification` | Restricted verification request SQL API |
| `0013_indexed_equipment_rankings` | `0012_manual_verify_api` | Indexed weapon and vehicle leaderboard read models |
| `0014_equipment_populations` | `0013_indexed_equipment_rankings` | Equipment population data |
| `0015_rank_generations` | `0014_equipment_populations` | Rank generation state |
| `0016_rank_scope_versions` | `0015_rank_generations` | Rank scope versions |
| `0017_rank_immutable_scores` | `0016_rank_scope_versions` | Immutable rank score snapshots |
| `0018_distributed_rank_queue` | `0017_rank_immutable_scores` | Adds durable equipment ranking jobs, worker registry, and single-row global ranking capacity |
| `0019_soldier_search_trigrams` | `0018_distributed_rank_queue` | Adds pg_trgm and concurrent GIN lower(name) indexes for soldier current and historical substring search |
| `0020_compact_rank_snapshots` | `0019_soldier_search_trigrams` | Compact blocks, lookup, and independent publication pointer |
| `0021_reconcile_player_exclusions` | `0020_compact_rank_snapshots` | Reconciles production exclusions and trigger |
| `0022_compact_blocks_only_format` | `0021_reconcile_player_exclusions` | Permits snapshot format 2 |
| `0023_compact_exclusion_guard` | `0022_compact_blocks_only_format` | Adds exclusion fingerprint column |
| `0024_profile_lookup_idx` | `0023_compact_exclusion_guard` | Concurrent soldier-first Battlelog profile-link lookup index for homepage search |
| `0025_compact_lookup_fk_idx` | `0024_profile_lookup_idx` | Concurrent `(generation_id, block_id)` index on `equipment_rank_compact_lookup` to accelerate cascading deletion from compact blocks |
| `0026_general_rank_snapshots` | `0025_compact_lookup_fk_idx` | Independent general ranking snapshots |
| `0027_soldier_ban_status` | `0026_general_rank_snapshots` | Independent BA and BF4DB ban status |
| `0028_runtime_budget_range` | `0027_soldier_ban_status` | Remove hardcoded upper runtime-budget bound |
| `0029_vehicle_rank_cover_idx` | `0028_runtime_budget_range` | Concurrent covering raw vehicle ranking index |
| `0030_weapon_rank_cover_idx` | `0029_vehicle_rank_cover_idx` | Concurrent covering raw weapon ranking index |

### Important migration consequence: Gun Master

`gun_master_score` existed in the initial migration but **does not exist at the current head**. Live Battlelog validation showed the source field remained zero for players known to play and win Gun Master rounds, so BF4PS intentionally does not retain it.

## Global domain values

- Platforms: `pc`, `ps4`, `xboxone`
- Resources: `detailed`, `profile`, `weapons`, `vehicles`
- Collection states: `never_attempted`, `success`, `temporary_failure`, `unavailable`
- Collector lanes: `background`, `interactive`
- Job priority classes: `interactive`, `active`, `recent`, `bootstrap`
- Job statuses: `pending`, `claimed`, `running`

**Collection-state spelling is schema-significant.** The pristine/unattempted value is exactly `never_attempted`; `never` is not a legal collection-state value. Harnesses and operational SQL must use the exact domain values above rather than abbreviated or remembered spellings.

## Core identity and discovery tables

### `soldiers`

One row per BF4 soldier identity per platform.

| Column | Notes |
|---|---|
| `soldier_id` | bigint identity PK |
| `persona_id` | bigint, required |
| `platform` | required; `pc`/`ps4`/`xboxone` |
| `current_name` | required, non-empty |
| `first_seen_at` | timestamptz |
| `last_seen_at` | timestamptz |
| `created_at` | timestamptz |
| `updated_at` | timestamptz |

Unique: (`persona_id`, `platform`).

### `soldier_ban_status` (Alembic 0027; deployed 2026-11-23 UTC)

Optional one-to-one PC ban-verification cache. No rows are created by the migration;
missing row and NULL status both mean **unknown**, never clean. Separate provider
statuses are deliberately independent (BA and BF4DB can disagree).

| Column | Notes |
|---|---|
| `soldier_id` | bigint PK and FK to `soldiers.soldier_id` ON DELETE CASCADE |
| `ba_banned` | nullable boolean: TRUE banned, FALSE verified not banned, NULL unknown |
| `bf4db_banned` | nullable boolean with the same independent three-state semantics |
| `ba_checked_at` | nullable timestamptz; most recent successful authoritative BA status check |
| `bf4db_checked_at` | nullable timestamptz; most recent successful authoritative BF4DB status check |
| `agency_player_uuid` | nullable UUID; identity returned by Battlefield Agency for BF4DB lookup |
| `ba_reason` | nullable text, reported BA reason |
| `bf4db_reason` | nullable text, reported BF4DB reason |
| `updated_at` | timestamptz NOT NULL DEFAULT now(); application must update on writes |

**Operational contract:** Do not equate absence from a partial Agency ban-list
page, a failed API request, or an unresolved Agency identity with FALSE.
Only set FALSE after an explicit authoritative non-ban response, or after
verifying a complete, consistent authoritative dataset with matching identities.
A lifted Agency ban is not an active ban; its state must be interpreted before
updating `ba_banned`. Preserve prior verified values on transient errors;
refresh timestamps only after successful checks. The authenticated BA v1
on-demand profile provides BA status, alias enrichment and cached BF4DB status;
NULL cached BF4DB data does not advance its check timestamp. Historical bulk
import and BF4DB sweep workers are retired. See BAN-STATUS-INTEGRATION.md.

### `soldier_sources`

Composite PK: (`soldier_id`, `source_type`). `soldier_id` -> `soldiers` CASCADE. Source types: `bf4sw`, `manual`.

Columns: `soldier_id`, `source_type`, `first_seen_at`, `last_seen_at`.

### `soldier_names`

Historical/observed names for a soldier.

Columns: `soldier_name_id` PK, `soldier_id` FK CASCADE, `name`, `first_seen_at`, `last_seen_at`.

Unique: (`soldier_id`, `name`).

Search acceleration: `pg_trgm` GIN expression indexes on `lower(soldiers.current_name)` and `lower(soldier_names.name)` support `LIKE '%term%'` queries. Built concurrently to avoid long exclusive table locks.

### `battlelog_profiles`

Columns: `profile_id` PK, `battlelog_username`, `battlelog_user_id`, `country_code`, `country_name`, `access_state`, `last_checked_at`, `last_success_at`, `last_error`, `created_at`, `updated_at`.

`access_state`: `public_country`, `public_no_country`, `friends_only`, `not_found`, `error`.

Battlelog username is uniquely indexed case-insensitively.

### `profile_soldiers`

Many-to-many link between Battlelog profiles and soldiers.

Composite PK: (`profile_id`, `soldier_id`). Also contains `first_seen_at`, `last_seen_at`. A soldier-first B-tree index `ix_profile_soldiers_soldier_last_seen` on (`soldier_id`, `last_seen_at DESC`) accelerates the homepage search's latest linked Battlelog profile lookup. It was created concurrently on MAK-DB-02 on 2026-11-05, while production Alembic was still at 0023.

## Detailed statistics

### `detailed_stats_current`

Exactly one current detailed-stat row per soldier (`soldier_id` is PK/FK CASCADE).

**Timestamp semantics:** this table uses `source_fetched_at`. It does **not** have `observed_at`.

Metadata columns:

- `soldier_id`
- `source_fetched_at`
- `updated_at`

Retained detailed fields at current head (48):

`rank`, `time_played_seconds`, `assault_score`, `engineer_score`, `support_score`, `recon_score`, `commander_score`, `squad_score`, `vehicle_score`, `award_score`, `unlock_score`, `total_score`, `combat_score`, `conquest_score`, `rush_score`, `team_deathmatch_score`, `domination_score`, `obliteration_score`, `defuse_score`, `capture_the_flag_score`, `air_superiority_score`, `carrier_assault_score`, `chain_link_score`, `kills`, `deaths`, `kill_assists`, `wins`, `losses`, `shots_fired`, `shots_hit`, `repairs`, `revives`, `heals`, `resupplies`, `avenger_kills`, `savior_kills`, `suppression_assists`, `quit_percentage`, `flags_captured`, `flags_defended`, `dogtags_taken`, `vehicles_destroyed`, `vehicle_damage`, `headshots`, `longest_headshot`, `highest_kill_streak`, `nemesis_kills`, `highest_nemesis_streak`.

All retained statistic fields are nullable. Most are bigint. `quit_percentage` is numeric(10,6); `longest_headshot` is numeric(14,4).

### `detailed_stats_history`

Append-on-change detailed snapshots.

**Timestamp semantics:** this table uses `observed_at`. It does **not** have `source_fetched_at`.

Columns: `snapshot_id` PK, `soldier_id` FK CASCADE, the same 48 retained detailed fields as current, and `observed_at`.

Index: (`soldier_id`, `observed_at DESC`).

## Weapon and vehicle tables

### `weapon_catalog`

Columns: `weapon_id` PK, unique `weapon_guid`, `name`, `slug`, `category`, `first_seen_at`, `last_seen_at`.

### `soldier_weapon_stats`

Composite PK: (`soldier_id`, `weapon_id`).

At revision 0030: additional covering B-tree index `ix_soldier_weapon_stats_rank_cover` on (`weapon_id`, `soldier_id`) INCLUDE (`kills`, `time_equipped_seconds`, `shots_fired`, `shots_hit`, `source_fetched_at`). Production also retains the independently installed `ix_soldier_weapon_stats_weapon_kills` on (`weapon_id`, `kills` DESC, `soldier_id`); do not infer that this operational index exists on fresh installations.

Columns: `soldier_id`, `weapon_id`, `kills`, `headshots`, `shots_fired`, `shots_hit`, `time_equipped_seconds`, `source_fetched_at`, `updated_at`.

### `vehicle_catalog`

Columns: `vehicle_id` PK, unique `vehicle_guid`, `name`, `slug`, `category`, `first_seen_at`, `last_seen_at`.

### `soldier_vehicle_stats`

Composite PK: (`soldier_id`, `vehicle_id`).

At revision 0029: additional covering B-tree index `ix_soldier_vehicle_stats_rank_cover` on (`vehicle_id`, `soldier_id`) INCLUDE (`kills`, `time_in_seconds`, `source_fetched_at`).

Columns: `soldier_id`, `vehicle_id`, `kills`, `time_in_seconds`, `destroy_x_in_y`, `source_fetched_at`, `updated_at`.

## Collection state

### `collection_state`

**Critical row-shape rule:** `collection_state` is **one row per soldier**. `soldier_id` is its PK/FK CASCADE. It is NOT one row per (`soldier_id`, `resource`) and it has NO `resource` column.

Each resource is represented by a prefixed family of columns. For each of `detailed`, `profile`, `weapons`, and `vehicles`:

- `<resource>_state`
- `<resource>_last_attempt_at`
- `<resource>_last_success_at`
- `<resource>_next_due_at`
- `<resource>_consecutive_failures`
- `<resource>_last_error_class`
- `<resource>_last_error_message`

The table also has `updated_at`.

Every `<resource>_state` column is constrained to exactly one of:

- `never_attempted` — no collection attempt has yet been recorded for that resource;
- `success` — the latest collection state is successful;
- `temporary_failure` — the latest attempt failed in a retryable/temporary manner;
- `unavailable` — the resource is currently classified as unavailable.

Example for detailed collection: use `detailed_state`, `detailed_last_success_at`, etc. Do **not** write `WHERE resource = 'detailed'` against this table. A pristine detailed-state predicate uses `detailed_state = 'never_attempted'`, not `detailed_state = 'never'`.

## Discovery cursor

### `discovery_state`

Columns: `source_name` PK, `last_alias_id`, `last_poll_at`, `last_success_at`, `last_error`, `updated_at`.

`last_alias_id >= 0`.

## Collector registry

### `collectors`

| Column | Notes |
|---|---|
| `collector_uuid` | UUID PK, default `gen_random_uuid()` |
| `collector_name` | required, non-empty |
| `hostname` | required, non-empty |
| `lane` | `background` or `interactive` |
| `egress_key` | required, non-empty |
| `enabled` | boolean |
| `drained` | boolean |
| `software_version` | nullable |
| `started_at` | nullable timestamptz |
| `last_heartbeat_at` | nullable timestamptz |
| `heartbeat_state` | `unknown`, `healthy`, `lost` |
| `heartbeat_lost_at` | nullable timestamptz |
| `current_job_id` | nullable FK to `collection_jobs.job_id`, SET NULL |
| `created_at` | timestamptz |
| `updated_at` | timestamptz |
| `retired_at` | nullable timestamptz |

Active collector names are case-insensitively unique where `retired_at IS NULL`.

## Collection queue

### `collection_jobs`

**This table DOES have a `resource` column.** Resource filtering such as `resource = 'detailed'` belongs here.

Columns:

- `job_id` bigint identity PK
- `soldier_id` FK -> `soldiers` CASCADE
- `resource`
- `lane`
- `priority_class`
- `reason`
- `status`
- `priority_value`
- `eligible_at`
- `attempt_count`
- `collector_uuid` nullable FK -> `collectors`, SET NULL
- `lease_token` nullable UUID
- `claimed_at`
- `started_at`
- `lease_expires_at`
- `last_error_class`
- `last_error_at`
- `created_at`
- `updated_at`

Unique: (`soldier_id`, `resource`).

Lease-shape constraint:

- `pending`: no owner/token/claim/start/expiry
- `claimed`: owner/token/claimed/expiry required, `started_at` NULL
- `running`: owner/token/claimed/start/expiry required

This ownership shape plus the lease token is part of stale-owner fencing.

## Manual request ledger (feature branch migration 0009; not live)

### `manual_collection_requests`

`request_id` bigint identity PK; `soldier_id` bigint FK to `soldiers` RESTRICT;
`request_kind` text (`add`, `refresh`); `status` text (`accepted`, `queued`,
`collecting`, `completed`, `retrying`, `rejected`); `requested_at` timestamptz;
`completed_at` nullable timestamptz; `status_detail` nullable text.
Index on (`soldier_id`, `requested_at DESC`) and (`status`, `requested_at`).
This table is an audit ledger, **not** an executable queue. No application
permission is granted by this migration.

### `manual_request_cooldowns`

One row per soldier. `soldier_id` bigint PK/FK to `soldiers` CASCADE;
`last_accepted_at` timestamptz; `last_request_id` bigint FK to the request
ledger RESTRICT. The future request transaction must atomically serialize
per-soldier acceptance and enforce a 60-minute cooldown. A successful
collection does not itself reset this request cooldown.

## Collection event ledger

### `collection_events`

Append-style operational event ledger.

Columns: `event_id` PK, `occurred_at`, `collector_uuid`, `collector_name_snapshot`, `hostname_snapshot`, `egress_key_snapshot`, `job_id`, `soldier_id`, `persona_id`, `platform`, `resource`, `lane`, `event_type`, `attempt_number`, `result`, `duration_ms`, `http_status`, `error_class`, `error_message`, `lease_token`, `metadata` JSONB.

Several identity fields are intentionally nullable/snapshotted so historical events survive later registry/soldier changes.

Operational event semantics include:

- `collection_attempt_started`: committed immediately before a physical outbound collection request, so request evidence survives later normalization or persistence rollback;
- `collection_success` / `collection_failure`: normal terminal collection outcomes;
- `collection_persistence_failure`: a post-request database/persistence failure recorded in a fresh transaction after the failed persistence transaction rolls back. This is diagnostic evidence, not a second physical attempt.

Significant collection/persistence failures belong in this ledger as structured durable evidence as well as normal process/service logs. Routine debug/info log lines are not duplicated into PostgreSQL.

## Outbound request coordination

### `request_gates` (added in `0003_request_gates`)

One row per egress gate.

Columns:

- `egress_key` text PK, non-empty
- `next_request_at` timestamptz, required
- `updated_at` timestamptz, required, default `now()`

This is PostgreSQL-coordinated shared pacing state; it is not collector-local timing state.

## Stage 9C supervision run ledger (added in `0004_stage9c_supervision_runs`)

### `stage9c_supervision_runs`

This table is **not a collector heartbeat** and is not automatically
populated by the migration. It provides the future run-scoped coordination
surface for the Stage 9C watchdog and guards.

| Column | Notes |
|---|---|
| `run_id` | UUID primary key, explicitly generated by an authorized launcher |
| `state` | `prepared`, `active`, `aborted`, or `completed` |
| `cutover_at` | timezone-aware immutable accepted cutover (enforced by application logic) |
| `since_event_id` | bigint nonnegative exclusive event boundary |
| `started_at`, `deadline_at` | nullable until activation; deadline exactly six hours after start |
| `watchdog_owner` | nullable UUID writer identity |
| `watchdog_generation` | nonnegative bigint, default 0, for writer fencing |
| `heartbeat_at`, `lease_expires_at` | nullable timestamptz; active rows require an ordered lease |
| `abort_at`, `abort_reason` | nullable paired fields; aborted rows require both |
| `created_at`, `updated_at` | timestamptz, default now(); updates must explicitly advance updated_at |

A partial unique index permits at most **one** `state='active'` row.
Checks enforce legal states, nonnegative boundary/generation, activation
dates, six-hour deadline, active lease shape, and abort metadata pairing.
The migration does **not** install triggers for state transitions:
immutable boundary, monotonic generations, sticky abort, lease fencing,
and database-time freshness comparisons **must be implemented and tested
in transactional application SQL before activation**. Never interpret
the presence of this table as permission to start Stage 9C.

The migration does not modify `collection_jobs`, `collection_events`,
`collectors`, or `request_gates`. Existing Stage 9B evidence and
pending retry debt remain untouched. Operational scripts that hardcode
Alembic head `0003_request_gates` require a coordinated revision-policy
update before applying `0004` to the production database.

## Dispatch and soak ledgers (migrations 0005–0007)

### `outbound_dispatches` (0005, modified in 0007)

Columns: `dispatch_id` UUID primary key, `job_id` bigint, `attempt_number` integer, `resource` text, `lease_token` UUID, `collector_uuid` UUID, `egress_key` text, `lane` text, `payload_fingerprint` text, `admitted_at` timestamptz, `phase` text (default `admitted`), `send_marked_at` timestamptz nullable, `acknowledged_at` timestamptz nullable, and (0007) `request_ordinal` integer not null, default 1, check > 0.

`phase` must be `admitted`, `may_have_sent`, `acknowledged`, or `ambiguous`; check constraints enforce positive job/attempt, legal resource/lane, nonblank egress/fingerprint, phase-specific timestamps and chronological send/ack markers. No FK is declared for job or collector identities in this ledger.

At 0005–0006, unique identity is (`job_id`, `attempt_number`, `resource`, `lease_token`). Migration 0007 **replaces** it with (`job_id`, `attempt_number`, `resource`, `lease_token`, `request_ordinal`), allowing multiple physical HTTP requests per job attempt. Indexes: `ix_outbound_dispatch_background_admitted` (partial `lane='background'`), `ix_outbound_dispatch_egress_admitted` (`egress_key`, `admitted_at`), and at 0007 `ix_outbound_dispatch_admitted_at` (`admitted_at`). The 0005 and 0007 downgrades refuse when dispatch evidence exists.

### Stage 9C soak attribution (0006)

- `soak_runs`: `run_id` text PK, `cohort_digest` text, `baseline_event_id` bigint, `attempt_ceiling` and `site_attempt_ceiling` integer, nullable `start_at`/`deadline_at` timestamptz, `state` text default `prepared`, nullable `stop_reason`, `created_at`/`updated_at` timestamptz. State domain: `prepared`, `running`, `stopping`, `completed`, `failed`, `stopped`.
- `soak_rounds`: composite PK (`run_id`, `round_number`), `run_id` FK to `soak_runs` RESTRICT, `round_number` integer 1–12, `eligible_at` timestamptz, `state` text default `planned`, nullable `enqueued_at`/`completed_at`. State domain: `planned`, `enqueued`, `completed`, `failed`.
- `soak_round_jobs`: composite PK (`run_id`, `round_number`, `soldier_id`), composite FK to `soak_rounds` RESTRICT, `job_id` bigint unique, `outcome` text default `pending`. Outcome domain: `pending`, `success`, `failed`, `abandoned`. Index `ix_soak_round_jobs_round` on (`run_id`, `round_number`).

**Deployment note:** Migration 0006's docstring explicitly restricted application to isolated Stage 9C scratch testing. However, a read-only production check on 2026-10-14 UTC found `bf4_playerstats` already at `0006_stage9c_soak_round_ledger`, with zero `outbound_dispatches` and zero `soak_runs` rows at that instant. This documents an observed state, not retroactive approval for the original deployment. Migration 0007 is an explicit, separate production change; inspect live schema and ledger again before applying. This reference describes migration head, not a claim that production is already at head.

## Foreign-key relationship summary

- `soldier_sources.soldier_id` -> `soldiers` CASCADE
- `soldier_names.soldier_id` -> `soldiers` CASCADE
- `profile_soldiers.profile_id` -> `battlelog_profiles` CASCADE
- `profile_soldiers.soldier_id` -> `soldiers` CASCADE
- current/history/weapon/vehicle/collection-state soldier references -> `soldiers` CASCADE
- `collection_jobs.collector_uuid` -> `collectors` SET NULL
- `collectors.current_job_id` -> `collection_jobs` SET NULL
- `collection_events.collector_uuid` -> `collectors` SET NULL
- `collection_events.soldier_id` -> `soldiers` SET NULL

## Known SQL foot-guns

1. **Do not assume `collection_state.resource` exists.** It does not. Use resource-prefixed columns.
2. **Do not abbreviate collection-state domain values.** The pristine value is `never_attempted`; `never` is invalid. Check the exact domain above before writing predicates.
3. **Do not assume detailed current/history share timestamp names.** Current = `source_fetched_at`; history = `observed_at`.
4. **Do not resurrect `gun_master_score`.** It is intentionally absent at current head.
5. **Do not claim a job with an arbitrary collector UUID.** `collection_jobs.collector_uuid` is FK-constrained to `collectors`; register the collector first.
6. **Do not bypass the queue ownership tuple.** Job ownership is not merely `job_id`; collector UUID + lease token participate in fencing.
7. **Do not duplicate feeder eligibility from memory.** When a harness must predict feeder selection, compare its SQL directly with the production feeder implementation.
8. **Do not assume a migration file alone describes current head.** Apply every later migration mentally/documentarily; e.g. `0001` contains Gun Master columns that `0002` removes.

## Maintenance rule

Every schema-changing Alembic migration must update this document in the **same feature branch/change set**. A schema change is not considered implementation-complete until:

1. the migration exists;
2. upgrade/downgrade behavior is tested where applicable;
3. this reference reflects the resulting head schema; and
4. SQL/persistence code is checked against the resulting schema.

The next planned improvement is a schema-introspection validation utility that compares selected critical invariants in this reference against a live BF4PS database. The utility should validate rather than generate authoritative schema: Alembic remains the executable source of truth.
## Proposed 0013 indexed leaderboard read models — feature branch only

The production database remains at observed revision `0012_manual_verify_api`. Migration `0013_indexed_equipment_rankings` is **not deployed** and must be rehearsed on isolated PostgreSQL before promotion. The original section above is historical and not an assertion that production is at `0009`.

`weapon_leaderboard_metrics`: composite primary key (`soldier_id`, `weapon_id`), `kills bigint NOT NULL`, `kpm numeric NULL`, `accuracy numeric NULL`, `source_fetched_at timestamptz NOT NULL`. Both IDs reference their source tables with `ON DELETE CASCADE`. Ordered indexes `(weapon_id, kills DESC NULLS LAST, soldier_id)`, `(weapon_id, kpm DESC NULLS LAST, soldier_id)`, `(weapon_id, accuracy DESC NULLS LAST, soldier_id)`.

`vehicle_leaderboard_metrics`: composite primary key (`soldier_id`, `vehicle_id`), `kills bigint NOT NULL`, `kpm numeric NULL`, `source_fetched_at timestamptz NOT NULL`. `vehicle_id` is the **canonical family ID**, not necessarily a raw source vehicle ID. Ordered indexes `(vehicle_id, kills DESC NULLS LAST, soldier_id)` and `(vehicle_id, kpm DESC NULLS LAST, soldier_id)`.

The migration is intentionally inert: no automatic backfill, no triggers, no API cutover. Metric population, family mapping parity, live collector transaction integration, exclusions, tie ranks, population and percentile correctness are separate mandatory gates. Do not query these empty tables in production until backfill and ongoing maintenance are verified. The schema remains under review and may change before deployment.

## Migration 0018: distributed equipment ranking queue

Production revision confirmed on MAK-DB-02 (2026-10-22). Migration `0018_distributed_rank_queue` adds:

- `equipment_rank_capacity`: `id` smallint primary key constrained to `1`, `max_active_builds` integer (default 1), `lease_seconds` integer (default 180); bounds enforced by check constraints.
- `equipment_rank_workers`: `worker_id` UUID primary key, `hostname` text required, `site` text nullable, `started_at` and `heartbeat_at` timestamptz with `now()` defaults.
- `equipment_rank_jobs`: composite primary key (`kind`, `item_id`, `platform`, `metric`); `next_due_at`, `claimed_by` (FK to `equipment_rank_workers.worker_id`), `claim_token`, `claim_epoch`, `lease_expires_at`, `attempts`, `last_success_at`, `last_error`, `updated_at`. `kind` is `weapon` or `vehicle`; platform is `all`, `pc`, `ps4`, or `xboxone`.

The migration creates scheduling/coordination state; it does not change the existing `soldier_weapon_stats` and `soldier_vehicle_stats` row shapes.

## Migration 0020: compact ranking snapshots (historical migration; feature now active)

The feature branch `feature/compact-rank-snapshots` introduces additive migration
`0020_compact_rank_snapshots`, following production head `0019_soldier_search_trigrams`.
Production schema is at 0023; compact publication is active. The legacy
`equipment_rank_rows` and `equipment_rank_published` tables were emptied on 2026-11-05 while retaining their definitions.

- `equipment_rank_compact_blocks`: PK `(generation_id, block_id)`; FK generation
  with cascading delete; first/last position and binary immutable payload.
- `equipment_rank_compact_lookup`: PK `(generation_id, soldier_id)`; block ID and
  zero-based block offset; FK `(generation_id, block_id)` to compact blocks with
  cascading delete; secondary `(soldier_id, generation_id)` index.
- `equipment_rank_compact_published`: scope PK `(kind, item_id, platform, metric)`;
  generation FK; timestamp. This pointer is independent of legacy publication.

Migration 0020 is **schema only** until the writer, reader, parity, exclusion
validation, and safe generation retention have been implemented and tested.
Do not activate compact publication or drop legacy storage from this migration.

The candidate codec `player-collector/bf4ps/compact_rank_codec.py` uses
`BF4RC1`-prefixed zlib-compressed JSON arrays of up to 1000 immutable rows.
Each row stores soldier ID, competition rank, kills, KPM, accuracy, and fetched
at. KPM/accuracy are serialized as decimal strings to avoid precision loss.
The payload does not include soldier names; these must be read from `soldiers`
using the same read snapshot and the compact lookup index.

## Compact ranking integration (feature branch, NOT ACTIVE)

`player-collector/build_compact_rank.py` builds immutable blocks and per-soldier
lookup records. Its default mode rolls back. Publication is restricted to the
`bf4ps_ranking_scratch` database; production publishing is explicitly rejected
until distributed lease fencing, retention and parity tests are complete.

`website/api/rank_read_path_compact.py` is a separately gated candidate reader.
`BF4PS_COMPACT_RANK_READS=1` enables it only when the new schema exists and a
valid compact pointer is present; do not set this in production yet. The reader
falls back when no valid generation exists or when an excluded identity remains
in the generation. It preserves rank ties, immutable scores, names and persona
search, pagination and division calculations. Current candidate scans all
compressed blocks for division and filtered counts; performance and search
parity require measurement before deployment.

No production schema migration, ranking writer, feature flag, or table cleanup
has been executed as part of this branch. Legacy rankings remain unchanged.

### Candidate test coverage (2026-10-31)

`website/tests/test_compact_rank_reader.py` exercises the gated reader with a
fake SQL connection: tied ranks, pagination, exact numeric score precision,
name/persona filtering, divisions, and fallback on exclusion or missing
publication. These are **unit tests, not a migrated PostgreSQL integration
harness**. Do not claim the 0020 end-to-end scratch test has passed until the
migration is applied to a disposable PostgreSQL database and the real builder,
reader, and cleanup paths are exercised together. The builder currently
materializes the ranked query result before inserts to avoid interleaving a
server-side cursor and DML on the same connection. Production writer fencing,
search performance, generation retention, and complete migration validation
remain release blockers.

## Migration 0021: reconcile externally provisioned player exclusions

Production inspection on MAK-DB-02 confirmed `public.player_exclusions` exists
outside Alembic head 0019. Its composite PK is `(platform, persona_id)`;
fields: `reason_code text NOT NULL`, `private_note text NULL`,
`created_by text NOT NULL`, `created_at timestamptz NOT NULL DEFAULT now()`,
`updated_at timestamptz NOT NULL DEFAULT now()`, and
`active boolean NOT NULL DEFAULT true`. Constraints enforce persona ID > 0
and platform in `pc`, `ps4`, `xboxone`. A partial btree index
`ix_player_exclusions_active` covers `(platform, persona_id) WHERE active`.
The `bf4ps_exclusion_soldiers` trigger runs before soldier insert or
persona/platform update, calling security-definer
`public.bf4ps_reject_excluded_soldier()` (fixed pg_catalog/pg_temp search path)
to reject active exclusions with SQLSTATE 23514.

Additive migration `0021_reconcile_player_exclusions` creates these objects on
fresh installations and validates the table shape on existing installations.
It does not drop them on downgrade, to preserve pre-existing production
moderation safeguards. Migration 0021 and subsequent 0022/0023 are deployed to production.

### Compact candidate stress/retention notes (RNT-01 isolated PostgreSQL)

100,003 synthetic PC weapon soldiers: 6.18 s build/publish, 74 MB peak
Python RSS, 685 KB compressed payload, about 12.5 MB block + lookup
relation storage. Page/search/division reads were 0.28–0.48 s locally.
Synthetic data compressibility and latency are not representative of actual
player distributions. Reader now requires generation input scope version to
match the current scope version, failing closed after source invalidation.
Scratch publication can validate an optional worker/token/epoch lease under
row lock; production publication remains prohibited. Scratch-only
`cleanup_compact_rank.py` preserves published and newest two generations per
scope, and excludes any legacy rank references. No production cleanup enabled.

### RNT-01 end-to-end scratch results (2026-10-31)

On a separate localhost-only PostgreSQL 16.15 cluster (port 55432), applied
migrations 0001 through 0021, seeded 100,003 synthetic soldiers and published
multiple compact generations. Real reader returned correct name/persona
searches, tied ranks, pagination and divisions. Direct PostgreSQL window-rank
comparison matched soldier IDs, competition ranks and deterministic positions
on pages 1, 10, 500, 1000 and 2001. After incrementing the source scope
version inside a transaction, the reader correctly fell back. Publishing with
an absent worker claim was rejected; a valid worker/token/epoch lease published.
Scratch retention deleted four unreferenced generations, preserved the newest
two (including the current publication pointer), and the reader remained
functional afterward. Targeted Python tests: 11 passed.

**Remaining production blockers:** realistic data and concurrent worker stress;
complete website route/response parity and error handling; production migration
review and access grants; an enforced (not optional) distributed claim for any
future production writer; robust orphan generation cleanup; and testing
production-size WAL, replica replay and rollback. Feature flag remains off.

### Additional safety review (candidate)

Compact publication now requires worker UUID, claim UUID, and claim epoch
regardless of database; production publication is still explicitly blocked.
The website HTTP leaderboard handler now selects REPEATABLE READ and bypasses
its process-local Top-10 cache when compact reads are enabled, matching the
precomputed reader's transaction isolation and cache behavior. The compact
reader is still disabled by default. Full live HTTP response compatibility,
replica/WAL impact, and production access grants require verification.

### Production privilege reconnaissance (read-only, 2026-10-31)

Current primary `mak-db-02` has application roles including
`bf4ps_stage9c_d2`, `bf4ps_stage9c_d4`, `bf4ps_admin_moderation`, and
`bf4_playerstats_test_migrator`. `bf4ps_stage9c_d2` has SELECT on
`equipment_rank_generations`, `equipment_rank_scope_versions`, and
`player_exclusions`; it has no observed DML grants on ranking generation
or job tables in the inspected grants. New compact tables do not yet exist
in production, so no reader/writer grants have been provisioned. Dedicated
least-privilege compact reader and writer roles/grants must be designed and
verified before production activation. No grants changed in this audit.

### Isolated HTTP and concurrency validation (RNT-01)

With `BF4PS_ISOLATED_HTTP_TEST=1` and compact reads enabled, the real
`leaderboard_api.py` was launched on localhost port 18765 against the scratch
PostgreSQL cluster. HTTP 200 responses verified page 1 and deep page 2001,
name search, divisions 1 and 10, and accuracy sort; invalid page/sort returned
HTTP 400. The isolated HTTP database exception is allowed only when the
requested database is exactly `bf4ps_ranking_scratch` and PostgreSQL server
address is loopback; the production database guard is otherwise unchanged.

Two simultaneous 100,003-player builders using a valid versus deliberately
invalid claim token produced one successful publication (generation 10) and
one rejected stale-claim publication. An earlier attempt with an expired
lease correctly rejected both builders. One isolated 100,003-row generation
and pointer publication produced approximately **47 MB of WAL** as measured
by `pg_current_wal_lsn()` difference; this is a synthetic-data, local-only
measurement, not an HA replica replay measurement. Production primary
read-only check showed three async streaming replicas and 0-byte replay lag
at observation. No production rank writes or migrations occurred.

TCOU production leaderboard loopback HTTP smoke check returned 200 with the
existing response envelope (population/filtered_count/page/page_size/
total_pages/rows). No website service restart or production flag change.

**Unfinished:** complete HTTP parity across vehicle-family aggregation and
all platform/metric combinations, production grants, real-data WAL/replica
soak, and production publication rollout. Keep production feature disabled.

### Cross-platform compact verification

RNT-01 scratch HTTP comparison passed 20 of 20 combinations (weapon kills/KPM/accuracy and vehicle kills/KPM, each on PC/PS4/Xbox/ALL). PC population 100003, PS4 2, Xbox 2, ALL 100007. Compared JSON top-10 IDs, ranks, positions, population against direct PostgreSQL window functions. Multi-variant vehicle families use legacy SUM/MAX aggregation from raw stats; compact single-item metric source is not yet proven equivalent. The website now explicitly falls back for these families. Production remains disabled.

### Isolated physical streaming replica check

RNT-01 scratch primary port 55432 was cloned via pg_basebackup to a second PostgreSQL 16 cluster on localhost port 55433 (hot standby). Under repeated 100003-player compact publications, pg_stat_replication showed streaming async replay with 2024 bytes of replay lag at one observation. Direct compact reader against standby returned population 100003 and 50 rows. This tests physical WAL replay locally, not real-data WAN replication or production latency. No production replica changed. Verified audited multi-variant vehicle family request (canonical item 2) bypasses compact reader and uses legacy fallback. Production roles and grants remain a rollout gate.

### Repeated publication standby replay stress

RNT-01 localhost PostgreSQL primary and physical standby replayed a second full 20-scope publication matrix (100003 PC, 100007 ALL for large scopes). Total elapsed 78.48 seconds; WAL LSN advanced approximately 290 MB across the matrix, including PostgreSQL overhead. Standby remained streaming with 2024 bytes replay gap during workload and 0 bytes after completion. Read-only compact reader on standby returned 50 rows and population 100003. Same-host scratch synthetic-data benchmark only: WAN production replica performance and real-data compression remain unverified. Added automated vehicle-family fallback guard test; 12 targeted tests passed.

### Compact builder legacy-source alignment (candidate, not activated)

The compact candidate builder now constructs its cohort from the same raw
`soldier_weapon_stats` / `soldier_vehicle_stats` and successful
`collection_state` resource status used by the legacy leaderboard. Weapon
statistics use per-soldier MAX, minimum 100 shots for accuracy, and minimum
60 seconds for KPM. Vehicles deduplicate raw IDs before SUM of distinct
variants or MAX of mirrored variants, including usage seconds; the audited
28-entry family map is matched to `website/api/leaderboard_api.py`. Active
`player_exclusions` are excluded. The resulting legacy cohort, not the
separately maintained metric-table `equipment_population`, determines compact
row count. This is candidate implementation only: no production activation,
no demonstrated full live-data parity, and no WAN replication sign-off.

### Nonempty scratch candidate verification

On RNT-01 scratch port 55432, a bounded fixture with three successful
collector-state soldiers and raw vehicle variants for canonical SUM (2/30)
and MAX (47/67) families passed seven rolled-back compact builder dry runs:
vehicle kills/KPM for each family, and weapon kills/KPM/accuracy. A discovered
`Decimal` JSON serialization failure for aggregated kills was corrected in
`compact_rank_codec.py` by converting non-null kills to integer before encoding.
The five targeted reader/fallback tests also passed. This confirms executable
nonempty source and encoding, but does not yet establish independent row-by-row
legacy parity or production performance. No production changes were made.


### Scratch legacy parity and least-privilege verification (2026-10-31)

An independent nonempty scratch comparison captured the builder's encoded
rows and queried the legacy `leaderboard_api.get_page` SQL with compact and
precomputed reads disabled. Seven scopes matched exactly on soldier IDs,
competition ranks, kills, KPM, accuracy, order, and cohort population:
vehicle SUM family 2 kills/KPM; vehicle MAX family 47 kills/KPM; weapon 1
kills/KPM/accuracy. The executable scratch harness is
`website/tests/compact_rank_scratch_parity.py`; it requires the existing
scratch database and its bounded fixture, and does not publish generations.

A transaction-scoped least-privilege rehearsal created NOLOGIN reader/writer
roles, granted only required source and compact table privileges, and checked
`has_table_privilege`: reader SELECT permitted, reader INSERT/raw vehicle
SELECT denied; writer compact INSERT/raw vehicle SELECT permitted, soldier
UPDATE denied. The transaction was rolled back, leaving no roles or grants.
This is a permission design rehearsal, not production role provisioning.
The scratch standby reported streaming with zero replay-byte backlog at the
sampled instant. This does not establish production WAN replica performance.

### Recovered format-1 ordinary-page reader optimization (2026-11-03)

The persistent feature branch now bounds ordinary, unfiltered page reads by
`equipment_rank_compact_blocks.first_position`/`last_position`, decoding only
blocks overlapping the requested page. It retains the existing full-generation
active-exclusion join against `equipment_rank_compact_lookup` and `soldiers`
**before** returning any page. Search and division still use the full-scan
path. The reader's freshness threshold is 72 hours; writer refresh scheduling
must be reviewed before production. The recovery is format 1 only: it does
**not** restore lost format-2 migration `0022`, format-2 writer, or its original
97 ms benchmark, and no production performance claim is made. The targeted
local tests passed 14/14 after recovery. Production remains disabled.

### Recovered migration 0022 and new exclusion safeguard 0023 (2026-11-03)

The surviving RNT-01 scratch databases were already stamped at
`0022_compact_blocks_only_format`, and direct schema inspection confirmed
`equipment_rank_generations.snapshot_format` allows `0,1,2`, **without** an
exclusion fingerprint column. The reconstructed `0022` therefore changes only
`ck_rank_generation_snapshot_format` from `(0,1)` to `(0,1,2)`.

New additive migration `0023_compact_exclusion_guard` adds nullable
`equipment_rank_generations.exclusion_fingerprint text`. Existing format-2
generations are deliberately not trusted until rebuilt with a fingerprint.
The writer requires 0023 for format-2 builds and emits compressed blocks with
no `equipment_rank_compact_lookup` rows. Its fingerprint is SHA-256 of the
sorted active `(platform,persona_id)` set, encoded as `platform:persona_id\n`.
The writer rechecks the fingerprint before publication; the reader compares
the active set in its REPEATABLE READ snapshot, falling back to legacy on
activation or restoration. This avoids timestamp assumptions or new triggers.
Search and division remain full scans. The opt-in feature stays OFF in
production. These are reconstructed changes, not a reproduction of the
historical 97 ms benchmark. Both migrations are pending isolated tests.

Recovery verification: RNT-01 isolated `bf4ps_ranking_scratch` upgraded
0022 -> 0023, downgraded 0023 -> 0022, and upgraded again successfully.
Format-1 and format-2 three-row writer dry runs both rolled back successfully;
16/16 targeted unit tests passed. The original 214,779-row HTTP benchmark has
not yet been reproduced. Production is unchanged.

Additional recovered real-data fixture check (2026-11-03): the surviving
RNT-01 `bf4ps_ranking_real_parity` database was upgraded from 0022 to 0023.
A format-2 PC vehicle canonical-2 kills build processed **214,779** rows in
**6.22 seconds** and rolled back, without publishing or changing production.
This validates the reconstructed blocks-only writer against the original
large fixture, but does **not** reproduce the historical 97 ms HTTP benchmark.

### Real-data format-2 publication and HTTP gate recovery (2026-11-03)

RNT-01 isolated `bf4ps_ranking_real_parity` published **generation 37**
for PC vehicle canonical family 2 kills: 214,779 rows in **5.20 seconds**.
Database verification confirmed `status=published`, publication pointer 37,
`snapshot_format=2`, 215 compressed blocks spanning positions 1..214779,
**zero** per-player compact lookup rows, and a non-null exclusion fingerprint.
No production writes or migrations were performed.

The website's compact gate previously sent all multi-variant vehicle families
through legacy even when canonical family 2/47 had independently verified
parity. The recovered gate permits only canonical 2 and 47 among multi-variant
families; unverified families retain legacy fallback. A regression test now
checks family 2 enters compact and family 41 remains on legacy. **17/17**
targeted tests pass. HTTP 24-request p95 is still pending measurement; the
historical 97 ms figure is not yet reproduced. Production compact reads OFF.

### Reproduced isolated HTTP format-2 baseline (user-run, 2026-11-03)

The RNT-01 isolated HTTP endpoint using `bf4ps_ranking_real_parity`
returned 24/24 successful requests against published generation 37,
with eight concurrent client workers, 50 rows/page, and pages 1, 100,
and 1000. The user-run script asserted HTTP 200, population 214779,
50 returned rows, and a non-null compact `rank_updated_at` on every request.
After three sequential warmups, measured client-observed wall-clock latency:
**p50 98.59 ms; interpolated p95 176.10 ms; maximum 184.21 ms**.
The historical 97 ms p95 has **not** been reproduced (current p95 is
81.5% higher). These are client-side timings on one isolated host, not
production/WAN measurements. The endpoint's SQLAlchemy engine has
`pool_size=3,max_overflow=2`, which may contribute under eight concurrent
workers; this is a hypothesis, not yet a measured bottleneck. Do not
attribute the difference without component timing or controlled comparisons.
The opt-in compact feature remains disabled in production.

### Controlled HTTP pool comparison (2026-11-03)

RNT-01 ran two independent isolated localhost HTTP servers against the
same published format-2 generation 37 (214779 PC vehicle family-2 kills
entries). Port 18765 used the original SQLAlchemy pool (size 3 + overflow
2, at most 5 connections); port 18766 used pool size 8 + overflow 0.
Three alternating-order rounds per server, each with three warmup requests
and 24 timed requests from eight client workers, passed HTTP 200, 50 rows,
correct population and compact `rank_updated_at` assertions.

| Round | 5-connection p50/p95/max (ms) | 8-connection p50/p95/max (ms) |
| --- | --- | --- |
| 1 | 68.34 / 83.51 / 103.78 | 71.99 / 123.74 / 131.06 |
| 2 | 65.78 / 93.59 / 96.36 | 70.42 / 90.89 / 103.02 |
| 3 | 69.63 / 94.13 / 106.85 | 69.44 / 88.60 / 95.23 |

The historical p95 target (97 ms) was met in 5 of 6 rounds, including
all three five-connection rounds. Eight connections did not consistently
improve latency; pool contention is not established as the dominant cost.
The earlier single-run 176.10 ms p95 remains a valid observed result,
showing that repeatability/system-load investigation is still needed.
No ranking algorithm changes or production feature activation were made.

### Sustained isolated format-2 HTTP load test (2026-11-03)

Both RNT-01 localhost servers were exercised for ten alternating-order
rounds of 100 timed requests per server (2000 total, eight concurrent
client workers, pages 1/100/1000/4000, four warmups per round). Every
response passed HTTP 200, population 214779, 50 rows and non-null compact
`rank_updated_at` assertions; **zero failures**. Total elapsed 19.4 seconds.

| Statistic | Port 18765: max 5 DB connections | Port 18766: max 8 DB connections |
| --- | ---: | ---: |
| Timed requests | 1000 | 1000 |
| p50 | 68.24 ms | 72.12 ms |
| p95 | 113.14 ms | 106.79 ms |
| p99 | 150.31 ms | 122.74 ms |
| Maximum | 198.53 ms | 169.81 ms |
| Requests above 97 ms | 121 | 113 |
| Failures | 0 | 0 |

The eight-connection server had lower tail latency in this test, but
neither configuration sustained the historical 97 ms p95 target. Pool
contention is not established as the sole cause. These timings are local
client-observed HTTP results, not production or WAN measurements. Continue
profiling under repeatable load before production activation.

## Production compact ranking reader cutover (2026-11-03)

Production Alembic head was reverified on MAK-DB-02 as `0023_compact_exclusion_guard` before the cutover. The existing website PostgreSQL role `bf4ps_stage9c_d2` was granted **SELECT only** on `public.equipment_rank_compact_published`, `public.equipment_rank_compact_blocks`, and `public.equipment_rank_compact_lookup`. Existing SELECT access to `equipment_rank_generations`, `equipment_rank_scope_versions`, `player_exclusions`, and `soldiers` was verified. No schema migration or DML grant was required.

The production leaderboard API on `tcou` now includes `website/api/rank_read_path_compact.py` plus `bf4ps/compact_rank_codec.py` and `bf4ps/compact_exclusions.py`. Its systemd drop-in `/etc/systemd/system/bf4ps-leaderboard-api.service.d/compact-rank-reads.conf` sets `BF4PS_COMPACT_RANK_READS=1`. The precomputed/legacy fallback remains for missing, stale, or unsupported compact scopes. Disable the drop-in flag and restart `bf4ps-leaderboard-api.service` to roll back compact reads.

Production HTTP smoke tests returned 200 for weapon first page (10 rows, population 208,277; ~18.6 ms), page 2 (~12 ms), division filter (~718 ms), name search (~629 ms), and vehicle first page (~14 ms). The leaderboard API was running with zero unexpected restarts. These checks establish **reader activation**, not complete compact coverage or continuous writer/retention verification. The admin ranking monitor still reports legacy queue telemetry until separately upgraded.

## Production data-only retirement — 2026-11-05 UTC

No schema change or new Alembic revision was made: production remains `0023_compact_exclusion_guard`. Legacy `equipment_rank_rows` was truncated to zero rows and `equipment_rank_published` cleared to zero pointers; both tables and indexes remain for schema compatibility. Legacy row relation measured 32 kB afterward. Do not repopulate them with obsolete workers. The 2,624 `equipment_rank_compact_published` pointers and shared `equipment_rank_generations` were preserved, as were compact blocks and lookup. Database size fell from 212 GB to approximately 115 GB; three replicas were caught up. The active website uses compact ranking with direct live-calculation fallback, not legacy precompute. Four publishers run on MAK-01–04. Compact retention was temporarily paused after multi-minute cascading generation deletes blocked publisher capacity locks. See `docs/compact-production-cutover.md`. Older feature-state descriptions in this file are historical.

## Migration 0024: soldier-first Battlelog profile lookup index (2026-11-05)

Migration `0024_profile_lookup_idx` follows `0023_compact_exclusion_guard`. It creates `ix_profile_soldiers_soldier_last_seen` on `public.profile_soldiers(soldier_id, last_seen_at DESC)` using `CREATE INDEX CONCURRENTLY IF NOT EXISTS` in an Alembic autocommit block; downgrade drops the index concurrently. The index was **already built manually in production** on MAK-DB-02 on 2026-11-05 to restore homepage soldier search performance. The index was built while `alembic_version` remained **0023**; revision reconciliation is a separate operation and must not be mistaken for a second index build. Check the current revision before applying. The original composite primary key (`profile_id`, `soldier_id`) remains unchanged.

The homepage global search uses indexed current-name and historical-alias matching, then enriches at most 100 candidates with the most recently linked Battlelog account and country flag. Before this index, the lateral enrichment repeatedly sequential-scanned `profile_soldiers`; afterward the query plan used the new index, and the full `kitty` search's measured execution dropped from approximately 6.86 seconds to 30 milliseconds in EXPLAIN ANALYZE (point-in-time tests). Live endpoint `kitty` returned HTTP 200 in 0.43 seconds and `stinky_` in 0.017 seconds. No search-result fields were removed.

### 0024 rollout record — 2026-11-05 UTC

The index was created concurrently on the primary before version reconciliation. The first attempt to advance Alembic failed and rolled back because the original proposed revision identifier exceeded the existing `alembic_version.version_num` VARCHAR(32) limit. The canonical revision was shortened to `0024_profile_lookup_idx`; the index was verified valid/ready, and the Alembic version was advanced in a guarded transaction on MAK-DB-02. Production returned `0024_profile_lookup_idx`. A complete clean checkout of GitHub `main` (commit `0c57407` at distribution time), including the Alembic migration chain and documentation, was staged at `/opt/bf4ps-schema-0024` on MAK-01/02/03/04/05, HNL-01/02/03, KAH-01 and RNT-01. This is a **reference checkout**, not a replacement of active worker code or an instruction to run the migration independently on each node. The fleet shares one database schema; no worker restarts are necessary solely for this index. Existing local modified worker checkouts were left untouched.

## BF4BR one-way identity import (tcou, 2026-11-08)

The standalone `bf4ps.bf4br_identity_sync` reads BF4BR PostgreSQL 18
`public.players` and `public.player_name_history` using a dedicated SELECT-only
role. It writes BF4PS `soldiers`, `soldier_names`, and `collection_state`, and
stores independent monotonic source-ID cursors in existing `discovery_state`
rows `bf4br_identities` and `bf4br_names` (`last_alias_id` reused as generic
source row ID). No Alembic schema change is needed.

BF4BR platform codes 1/32/64 map to BF4PS pc/ps4/xboxone. The importer never
replaces existing BF4PS `current_name`, never invents report-era name dates,
and skips active `player_exclusions`. Source observations use BF4BR
`current_name_observed_at` and `player_name_history.observed_at`, not report
creation dates. It does not enqueue BF4BR jobs or trigger bulk BF4PS collection.

Service: `bf4ps-bf4br-sync.service`; timer: `bf4ps-bf4br-sync.timer`.
Credential: `/etc/bf4-player-stats/bf4br-sync.env` (not tracked in Git).
BF4BR server (`reports`, 192.168.200.49) PostgreSQL 18 pg_hba.conf permits
read-only role `bf4br_identity_sync` from tcou 192.168.10.71/32 only.
The existing BF4SW discovery service and its checkpoints are independent.

[executed on device: tcou (720a0073-649a-4660-8c09-00c2e6d0e587)]
## Homepage exact counter refresh split (2026-11-24 UTC)

The existing `bf4ps-homepage-summary.timer` on `tcou` runs every 60 seconds **after completion**, but its full exact summary query takes approximately 91 seconds due to the weapon/vehicle totals, resulting in about 150 seconds between publications. This is not Cloudflare caching. The homepage now additionally reads `homepage-live-counts.json` every 30 seconds, produced by `bf4ps-homepage-live-counts.timer` using `website/api/homepage_live_counts.py`. The fast exporter computes exact, exclusion-aware `soldiers` and `full_soldiers` using the existing `soldiers`, `collection_state`, and `player_exclusions` schema; measured completion ~5 seconds. The other metrics remain sourced from the existing slower summary. Both JSON files are atomically replaced. This is a code and systemd deployment only; no Alembic migration or new database table is required.

## Fleet operations telemetry (2026-11-24)

The authenticated Operations Monitor queries a read-only HTTP telemetry service on the 11 verified BF4PS worker hosts. This does not modify the database schema. Source: `player-collector/scripts/bf4ps_fleet_telemetry.py`, systemd unit: `player-collector/systemd/bf4ps-fleet-telemetry.service`, aggregator: `website/api/fleet_status.py`. Each host has `/etc/default/bf4ps-fleet-telemetry` with `BF4PS_TELEMETRY_BIND=<host-private-IP>`. Listener port 8772 accepts `/status` only from tcou (`192.168.10.71`) and loopback. Restrict port 8772 to tcou in host/network firewall rules; do not publish to Internet. Data contains systemd state and Docker container status, not credentials. Service restarts on failure and is enabled at boot. The admin API fetches all 11 hosts concurrently with a 1.8-second per-host timeout, showing `unknown` when unreachable.

Stats collector hosts: mak-01/02/03/04/06, hnl-01/02/03, kah-01, rnt-01. Platoon collection hosts: mak-05 and hnl-03. Compact publishers: mak-01/02/03/04. Total unique worker hosts: 11. A running systemd platoon worker does **not** prove successful Battlelog collection; errors and flapping require separate diagnosis. This monitor intentionally does not restart or modify worker services.


## Standalone ranking admission correction (2026-11-26)

Production RNT-02 PostgreSQL 16 port 5433: remove the global last_success_at timestamp comparison from the standalone gate to avoid concurrent publisher finish/arm races. Retain current-postmaster arm, local WAL flush target, writable-primary and no-replica checks. Synchronous commit is on; no database/role override was found. No Alembic revision change.
