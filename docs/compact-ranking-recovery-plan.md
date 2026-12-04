# Compact ranking recovery runbook
Updated 2026-12-04. Target RNT-02 PostgreSQL 16 port 5433 only.

## Objective
Keep one published generation per scope, avoid writes for unchanged ranking content, remove superseded generations after successful publication, and reclaim existing bloated compact storage.

## Verified preflight
- Git main fetched and development branch fast-forwarded to 97c97a7; existing builder patch preserved.
- Live revision 0027_soldier_ban_status; relevant foreign keys match migrations 0015/0020/0022/0023/0025.
- 2026-12-04 19:58 UTC: database 1732 GiB, compact blocks 1652 GiB, TOAST 1649 GiB; 2624 active pointers, 61901 unpointed compact generations, one failed legacy generation.
- All active pointers reference published format 2; 1188468276 represented ranking rows, zero scope mismatches, zero legacy rows/pointers. Six active leases at inspection.
- Estimated TOAST dead tuples 348909903; live 127415656.

## Implementation gates
- [ ] Complete unchanged-content comparison before writing any new blocks; compare ordered visible fields, exclusion fingerprint and population. Preserve source timestamps; refresh verification freshness under existing scope and lease fences.
- [ ] Test post-commit superseded deletion, failed deletion recovery, unchanged/changed content, stale claims, exclusion changes and empty scopes.
- [ ] Remove deliberate rollback retention; keep safeguards for abandoned builds. Commit and push code and documentation.
- [ ] Verify publisher permissions and deploy corrected code before resuming publication.

## Maintenance and recovery
- [ ] Inventory all writers/readers, verify backups and available capacity, check live constraints, indexes, grants, triggers and dependencies.
- [ ] Enable website maintenance, drain and stop all compact publishers and retention; verify no active leases or transactions accessing target relations.
- [ ] Preserve active generations and all associated blocks, pointers and any required lookup rows in independently verified durable staging. Verify counts, scope identities, payload checksums and block coverage. Preserve noncompact data.
- [ ] Rehearse transactional preserve/truncate/reload on isolated data. Use explicit relation list, never TRUNCATE CASCADE. Preserve original table identities and sequence high-water mark. Abort on unexpected dependencies or validation failures.
- [ ] During maintenance, lock target relations, revalidate staged data against frozen production pointers, reload only preserved data and verify before commit. Keep backup until acceptance; rollback on any mismatch.
- [ ] Analyze rebuilt relations, verify website parity, disk usage and ZFS snapshot accounting; resume corrected publishers and retention, then website.
- [ ] Monitor generation counts, storage, failed cleanup and freshness over subsequent sweeps.

## Stop conditions
Unexpected schema, active writers, missing backup, insufficient capacity, mismatched payloads or scope counts, failed tests, or unverified deployment. Do not destroy source data before validation. No unrelated database changes.

## Change log
2026-12-04: Preflight verified live revision, counts and foreign keys. Existing publisher patch remains uncommitted. No production maintenance or destructive cleanup started.

2026-12-04: Implemented unchanged-content reuse and post-commit cleanup in builder, and removed published rollback retention. Existing --keep applies only to abandoned validated generations. Unchanged verification updates completed_at and pointer published_at, not payload source timestamps or input_max_fetched_at. Nine targeted unit tests passed (four authorization, five content comparison); database transaction/fencing, empty scopes, deletion failure and deployment still require integration validation. No production changes.

2026-12-04: Disposable PostgreSQL 16 UTF8 cluster on loopback port 55439 migrated from 0001 through 0027. Actual builder lifecycle integration passed in 4.613s: initial, identical, timestamp-only, changed, superseded deletion, forced delete failure, empty/repeated empty, expired claim, retention selection and deletion, active pointer preservation. Mid-build scope/exclusion races and production grants remain unverified. No production changes.
