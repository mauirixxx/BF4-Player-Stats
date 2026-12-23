"""Conservative production compact-publication admission (no schema changes).

The estimate can lag or reset, so independent physical-size and hourly
admission limits are mandatory. Recheck inside the serialized claim.
"""
from dataclasses import dataclass
from pathlib import Path
from sqlalchemy import text

MIN_REFRESH_SECONDS = 12 * 3600
NORMAL_HOURLY = 120
THROTTLED_HOURLY = 30
SOFT_DEAD = 2_000_000
HARD_DEAD = 5_000_000
GIB = 1024 ** 3
LIMIT_FILE = Path(__file__).resolve().parents[1] / 'compact-pressure-limit-gib.txt'

TOAST = text("""
SELECT s.n_dead_tup, s.n_live_tup,
       pg_total_relation_size(c.reltoastrelid) AS toast_bytes,
       current_setting('track_counts') AS track_counts
FROM pg_class c JOIN pg_stat_all_tables s ON s.relid=c.reltoastrelid
WHERE c.oid=to_regclass('public.equipment_rank_compact_blocks')
""")
RECENT = text("""
SELECT count(*) FILTER (WHERE lease_expires_at > clock_timestamp()) AS active,
       count(*) FILTER (WHERE last_success_at > clock_timestamp()-interval '1 hour'
                         OR lease_expires_at > clock_timestamp()
                         OR (last_error IS NOT NULL AND updated_at > clock_timestamp()-interval '1 hour')) AS recent
FROM equipment_rank_jobs
""")

@dataclass(frozen=True)
class Pressure:
    state: str
    allow: bool
    reason: str
    max_parallel: int = 0

def evaluate(*, dead, size_bytes, limit_bytes, active, recent, track_counts):
    """Independent hard size stop, dead-tuple thresholds and hourly budget."""
    if (track_counts != 'on' or any(type(n) is not int or n < 0 for n in
            (dead, size_bytes, limit_bytes, active, recent))
            or limit_bytes == 0 or size_bytes == 0):
        return Pressure('paused', False, 'missing_or_invalid_telemetry')
    if size_bytes >= limit_bytes:
        return Pressure('paused', False, 'physical_toast_ceiling')
    if dead >= HARD_DEAD:
        return Pressure('paused', False, 'dead_toast_hard_limit')
    throttled = dead >= SOFT_DEAD
    state = 'throttled' if throttled else 'normal'
    parallel = 1 if throttled else 2
    budget = THROTTLED_HOURLY if throttled else NORMAL_HOURLY
    if recent >= budget:
        return Pressure(state, False, 'hourly_scope_budget', parallel)
    if active >= parallel:
        return Pressure(state, False, 'pressure_concurrency_limit', parallel)
    return Pressure(state, True, 'admit', parallel)

def check_pressure(conn):
    """Read only, fail closed. The limit file must exist on every publisher."""
    try:
        raw = LIMIT_FILE.read_text().strip()
        if not raw.isascii() or not raw.isdecimal() or not 1 <= int(raw) <= 100000:
            return Pressure('paused', False, 'invalid_physical_limit')
        limit = int(raw) * GIB
    except (OSError, ValueError):
        return Pressure('paused', False, 'missing_physical_limit')
    # SQL exceptions escape so callers roll back and do not grant admission.
    t = conn.execute(TOAST).mappings().first()
    if not t:
        return Pressure('paused', False, 'missing_toast_stats')
    r = conn.execute(RECENT).mappings().one()
    return evaluate(dead=t['n_dead_tup'], size_bytes=t['toast_bytes'],
                    limit_bytes=limit, active=r['active'], recent=r['recent'],
                    track_counts=t['track_counts'])
