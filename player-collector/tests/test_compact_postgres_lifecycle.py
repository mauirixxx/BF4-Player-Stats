"""Run only against a disposable, freshly migrated local scratch cluster."""
import os, sys, subprocess, unittest, uuid
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from cleanup_compact_production import QUERY
from bf4ps.schema_compatibility import WEAPON_RANK_COVER_REVISION

URL=os.getenv('BF4PS_RANK_TEST_DATABASE_URL')
@unittest.skipUnless(URL,'requires disposable scratch database')
class Lifecycle(unittest.TestCase):
    def test_lifecycle(self):
        u=make_url(URL)
        self.assertEqual((u.host,u.port,u.database),('127.0.0.1',55439,'bf4ps_ranking_scratch'))
        e=create_engine(URL)
        def sql(q, **p):
            with e.begin() as c:
                r=c.execute(text(q),p)
                return r.scalar() if r.returns_rows else None
        self.assertEqual(sql('SELECT version_num FROM alembic_version'),WEAPON_RANK_COVER_REVISION)
        self.assertTrue(sql("SELECT indisvalid AND indisready FROM pg_index WHERE indexrelid=to_regclass('public.ix_soldier_vehicle_stats_rank_cover')"))
        self.assertIn('(vehicle_id, soldier_id) INCLUDE (kills, time_in_seconds, source_fetched_at)', sql("SELECT pg_get_indexdef(to_regclass('public.ix_soldier_vehicle_stats_rank_cover'))"))
        self.assertTrue(sql("SELECT indisvalid AND indisready FROM pg_index WHERE indexrelid=to_regclass('public.ix_soldier_weapon_stats_rank_cover')"))
        self.assertIn('(weapon_id, soldier_id) INCLUDE (kills, time_equipped_seconds, shots_fired, shots_hit, source_fetched_at)', sql("SELECT pg_get_indexdef(to_regclass('public.ix_soldier_weapon_stats_rank_cover'))"))
        self.assertEqual(sql('SELECT count(*) FROM equipment_rank_generations'),0)
        w,t=str(uuid.uuid4()),str(uuid.uuid4())
        item=sql("INSERT INTO weapon_catalog(weapon_guid,name,first_seen_at,last_seen_at) VALUES ('test','test',now(),now()) RETURNING weapon_id")
        s=sql("INSERT INTO soldiers(persona_id,platform,current_name,first_seen_at,last_seen_at) VALUES (123456,'pc','test',now(),now()) RETURNING soldier_id")
        sql("INSERT INTO collection_state(soldier_id,weapons_state) VALUES (:s,'success')",s=s)
        sql("INSERT INTO soldier_weapon_stats(soldier_id,weapon_id,kills,headshots,shots_fired,shots_hit,time_equipped_seconds,source_fetched_at) VALUES (:s,:i,10,1,100,20,60,now())",s=s,i=item)
        sql("INSERT INTO equipment_rank_scope_versions(kind,item_id,platform) VALUES ('weapon',:i,'pc') ON CONFLICT DO NOTHING",i=item)
        sql("INSERT INTO equipment_rank_workers(worker_id,hostname) VALUES (:w,'test')",w=w)
        sql("INSERT INTO equipment_rank_jobs(kind,item_id,platform,metric,claimed_by,claim_token,claim_epoch,lease_expires_at) VALUES ('weapon',:i,'pc','kills',:w,:t,1,now()+interval '1 hour')",i=item,w=w,t=t)
        def build(ok=True):
            r=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'build_compact_rank.py'),'--kind','weapon','--item',str(item),'--platform','pc','--metric','kills','--snapshot-format','2','--publish','--rank-worker-id',w,'--rank-claim-token',t,'--rank-claim-epoch','1'],env={**os.environ,'BF4PS_DATABASE_URL':URL},capture_output=True,text=True,timeout=60)
            print(r.stdout,r.stderr,flush=True)
            self.assertEqual(r.returncode==0,ok)
            return r.stdout
        def pointer(): return sql('SELECT generation_id FROM equipment_rank_compact_published')
        build(); a=pointer()
        self.assertIn('UNCHANGED',build()); self.assertEqual(pointer(),a)
        sql('UPDATE soldier_weapon_stats SET source_fetched_at=now()')
        self.assertIn('UNCHANGED',build()); self.assertEqual(pointer(),a)
        sql('UPDATE soldier_weapon_stats SET kills=11')
        build(); b=pointer(); self.assertNotEqual(a,b)
        self.assertEqual(sql('SELECT count(*) FROM equipment_rank_generations'),1)
        sql("CREATE FUNCTION test_deny_delete() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'forced failure'; END $$")
        sql('CREATE TRIGGER test_deny_delete BEFORE DELETE ON equipment_rank_generations FOR EACH ROW EXECUTE FUNCTION test_deny_delete()')
        sql('DELETE FROM soldier_weapon_stats')
        self.assertIn('deferred',build()); c=pointer(); self.assertNotEqual(b,c)
        self.assertEqual(sql('SELECT row_count FROM equipment_rank_generations WHERE generation_id=:g',g=c),0)
        self.assertIn('UNCHANGED',build()); self.assertEqual(pointer(),c)
        sql("UPDATE equipment_rank_jobs SET lease_expires_at=now()-interval '1 second'")
        build(False); self.assertEqual(pointer(),c)
        sql('DROP TRIGGER test_deny_delete ON equipment_rank_generations')
        with e.begin() as conn:
            ids=conn.execute(QUERY,{'keep':1,'limit':20}).scalars().all()
            self.assertEqual(ids,[b])
            conn.execute(text('DELETE FROM equipment_rank_generations WHERE generation_id=ANY(:ids)'),{'ids':ids})
        self.assertEqual(pointer(),c)
        self.assertEqual(sql('SELECT count(*) FROM equipment_rank_generations'),1)
        e.dispose()
