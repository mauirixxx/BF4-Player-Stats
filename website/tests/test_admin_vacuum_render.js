// Run with node website/tests/test_admin_vacuum_render.js.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../site/admin-console.html'), 'utf8');
const start = html.indexOf('let lastDatabaseSample=null;');
const end = html.indexOf("$('refreshDatabase').addEventListener", start);
assert.ok(start >= 0 && end > start);

const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    textContent: '', disabled: false, replaceChildren() {}, append() {}
  });
  return elements.get(id);
}
let response = {};
let fail = false;
const ctx = vm.createContext({
  $: element,
  fmt: n => Number(n || 0).toLocaleString('en-US'),
  request: async () => { if (fail) throw Error('monitor offline'); return response; },
  document: {createElement: () => ({style: {}, append() {}})}
});
vm.runInContext(html.slice(start, end), ctx);

async function run(ranking_storage) {
  response = {size_bytes: 1024, connections: 1, sampled_at: 100, storage: {}, ranking_storage};
  await vm.runInContext('loadDatabase()', ctx);
}

(async () => {
  const base = {blocks_bytes: 1024, toast: {total_bytes: 1024}};
  await run(base);
  assert.equal(element('dbRankVacuum').textContent, 'Vacuum status unavailable');
  assert.equal(element('dbToastVacuum').textContent, 'Vacuum status unavailable');
  await run({...base, vacuum_monitor_available: true});
  assert.equal(element('dbRankVacuum').textContent, 'No compact-block vacuum active');
  assert.equal(element('dbToastVacuum').textContent, 'No TOAST vacuum active');
  await run({...base, vacuum_monitor_available: true, toast_vacuum: {
    phase: 'vacuuming heap', heap_blks_total: 1024, heap_blks_scanned: 1024,
    heap_blks_vacuumed: 256, index_vacuum_count: 1, num_dead_tuples: 1234,
    block_size: 8192, elapsed_seconds: 3600
  }});
  assert.equal(element('dbToastVacuum').textContent, 'vacuuming heap');
  assert.match(element('dbToastDetail').textContent, /100\.0% of initial heap scanned/);
  assert.match(element('dbToastDetail').textContent, /256 heap blocks vacuumed/);
  fail = true;
  await vm.runInContext('loadDatabase()', ctx);
  assert.equal(element('dbToastVacuum').textContent, 'Vacuum status unavailable');
  console.log('Vacuum display regression checks passed');
})().catch(err => {console.error(err); process.exitCode = 1;});
