-- Install as the trusted database owner (postgres on RNT-02).
-- Expose only compact ranking vacuum progress, not arbitrary session queries.
BEGIN;
CREATE OR REPLACE FUNCTION public.bf4ps_admin_compact_vacuum()
RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
  WITH target AS (
    SELECT oid, reltoastrelid
    FROM pg_catalog.pg_class
    WHERE oid = pg_catalog.to_regclass('public.equipment_rank_compact_blocks')
  ), progress AS (
    SELECT p.phase, p.heap_blks_scanned, p.heap_blks_total,
           p.heap_blks_vacuumed, p.index_vacuum_count, p.num_dead_tuples,
           p.relid::regclass::text AS relation_name,
           extract(epoch FROM statement_timestamp()-a.query_start)::bigint AS elapsed_seconds,
           current_setting('block_size')::bigint AS block_size,
           p.relid=t.reltoastrelid AS is_toast
    FROM pg_catalog.pg_stat_progress_vacuum p
    CROSS JOIN target t
    LEFT JOIN pg_catalog.pg_stat_activity a ON a.pid=p.pid
    WHERE p.datname=current_database() AND p.relid IN (t.oid,t.reltoastrelid)
  )
  SELECT jsonb_build_object(
    'available', pg_has_role('pg_read_all_stats','USAGE')
      AND EXISTS (SELECT 1 FROM target)
      AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_stat_progress_vacuum
                      WHERE datname=current_database() AND relid IS NULL),
    'vacuum', (SELECT to_jsonb(p) FROM progress p WHERE NOT p.is_toast LIMIT 1),
    'toast_vacuum', (SELECT to_jsonb(p) FROM progress p WHERE p.is_toast LIMIT 1)
  )
$$;
REVOKE ALL ON FUNCTION public.bf4ps_admin_compact_vacuum() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bf4ps_admin_compact_vacuum() TO bf4ps_admin_moderation;
COMMIT;
