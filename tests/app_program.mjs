import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { loadBundle } from '../tools/host/shell/portable/bundle.mjs';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';

const project = fileURLToPath(new URL('../samples/apps/warehouse/warehouse.xapp', import.meta.url));
const entry = fileURLToPath(new URL('../start.mjs', import.meta.url));
function temp(t) {
  const dir = fs.mkdtempSync(join(tmpdir(), 'warehouse-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('the CLI checks unreachable modules and rejects layout changes inside a module', t => {
  const dir = temp(t);
  fs.writeFileSync(join(dir, 'main.xang'), 'ok\n');
  const manifest = join(dir, 'test.xapp');
  fs.writeFileSync(manifest, JSON.stringify({ version: 1, entry: 'main.xang', modules: ['later.xang'] }));
  for (const bad of ['not xang\n', '# @state 1\nok\n']) {
    fs.writeFileSync(join(dir, 'later.xang'), bad);
    const result = spawnSync(process.execPath, [entry, '--app', manifest, '--check'],
      { encoding: 'utf8', timeout: 30000, windowsHide: true });
    assert.ifError(result.error);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /アプリの部品 1/);
    assert.doesNotMatch(result.stdout, /Open |App boot OK/);
  }
});

test('private snapshots, shared event limits and rollback after a later module fails', async t => {
  const lab = temp(t);
  const { app: src, bundle } = loadBundle(project, lab);
  const { MachineRoom, options } = await prepare(lab, { bundle });
  const room = new MachineRoom({ ...options, ai: false, app: src, agent: true });
  t.after(() => room.close());
  const a = await room.control({ action: 'start' });
  const b = await room.control({ action: 'start' });
  for (const [token, op, count] of [[a.token, 1, 1], [b.token, 0, 0]]) {
    const r = await room.control({ action: 'act', token, sequence: 1, values: [op, 262143] });
    assert.deepEqual(r.state.observe, [262143, count]);
  }
  const read = token => room.control({ action: 'source', module: 1, token });
  const beforeEdit = (await read(a.token)).source;
  const beforeLine = 'set r2 1+r2', afterLine = 'set r2 4+r2';
  const edited = await room.control({ action: 'edit', module: 1, token: a.token, sequence: 2,
    before: beforeLine, after: afterLine });
  assert.equal(edited.state.undo, true);
  assert.equal((await read(a.token)).source, beforeEdit.replace(beforeLine, afterLine));
  assert.equal((await read(b.token)).source, beforeEdit);
  assert.equal(fs.readFileSync(new URL('../samples/apps/warehouse/inventory.xang', import.meta.url), 'ascii'), beforeEdit);
  const env = process.env;
  t.after(() => { process.env = env; });
  process.env = { ...env, XOS_DEVICE: options.device, XOS_PORTABLE: '1' };
  const lib = name => import(pathToFileURL(join(lab, 'tree/tools/host/shell', name + '.mjs')));
  const { App } = await lib('guest/app');
  const { Program, moduleImage } = await lib('guest/program');
  const { modulePort } = await lib('runtime/io');
  const { appLimits } = await lib('runtime/app-limits');
  const make = (program, source = src) => new App(source, null, program);
  const base = new Program(bundle);
  const warehouse = make(base);
  assert.throws(() => make(base.revise(0), src.toString().replace('4096', '8192')), /メモリ/);
  const before = warehouse.pages;
  warehouse.check();
  assert.equal(warehouse.pages, before);
  const act = (app, op, page) => app.event(3, 0, 0, [op, page]);
  act(warehouse, 1, 262143);
  const saved = warehouse.pages;
  assert.equal(base.cache.size, 2);
  const changed = base.revise(1, base.source(1).replace('set r2 1+r2', 'set r2 4+r2'));
  assert.notEqual(changed.cache.get(1), base.cache.get(1));
  assert.equal(changed.cache.get(2), base.cache.get(2));
  assert.equal(changed.entry, base.entry);
  act(warehouse, 1, 262142);
  act(warehouse, 1, 0);
  assert.equal(saved.count, 1);
  assert.equal(saved.read(bundle, 262142)[0], 0);
  assert.equal(warehouse.pages.count, 3);
  for (const page of [-1, 262144]) assert.throws(() => act(warehouse, 1, page), /ページ/);
  const display = base.source(2);
  for (const [fault, pattern] of [
    ['fail', /拒否/], ['store 31 65\nok', /描画/], ['store 576 3\nok', /部品番号/],
    ['store 577 1\nstore 579 579\nok', /ページ/],
    ['store 576 2\nok', /部品実行上限32回/],
  ]) {
    const bad = make(base.revise(2, 'load r0 24\neq r0 3 bad\n' + display + '\n:bad\n' + fault + '\n'));
    bad.pages = saved;
    const initial = bad.ram;
    assert.throws(() => act(bad, 1, 262143), pattern);
    assert.equal(bad.ram, initial);
    assert.equal(bad.pages, saved);
    assert.equal(saved.read(bundle, 262143)[0], 1);
  }
  // Successive modules share both budgets, even if app code spoofs boot.
  const image = moduleImage('store 24 0\ncopy 80 90 4\nok\n');
  const step = modulePort(image, 4096);
  const size = image.readUInt32LE(image.readUInt32LE(12));
  const ram = new Int32Array(4096);
  const budget = { boot: false, transfers: 20, copies: 7, instructions: 1000000 };
  step(ram, budget);
  assert.equal(budget.copies, 3);
  assert.equal(budget.instructions, 1000000 - (20 - budget.transfers) * size);
  assert.throws(() => step(ram, budget), /通常・コピー語数上限/);
  const limited = { ...budget, copies: 20, instructions: size };
  assert.throws(() => step(ram, limited), /通常・転送上限1回/);
  const small = { ...bundle, pages: 1 };
  const pages = new Program(small).emptyPages();
  pages.count = appLimits.dirtyPages;
  const full = make(new Program(small));
  full.pages = pages;
  assert.throws(() => act(full, 1, 0), /変更ページ上限/);
  assert.equal(full.pages, pages);
});

test('edit one module live, reject stale requests and restore code and page contents', () => {
  const source = fs.readFileSync(new URL('../samples/apps/warehouse/inventory.xang', import.meta.url), 'ascii');
  const patch = { action: 'edit', sequence: 2, module: 1, before: 'set r2 1+r2', after: 'set r2 4+r2' };
  const sourceRequest = { action: 'source', module: 1 };
  const act = (sequence, op, page = 262143) => ({ action: 'act', sequence, values: [op, page] });
  const requests = [
    { action: 'modules' }, sourceRequest, act(1, 1),
    { ...patch, module: '../inventory.xang' }, { ...patch, module: 3 },
    { ...patch, after: 'invalid' }, { ...patch, after: 'fail' }, { ...patch, sequence: 1 },
    patch, sourceRequest, act(3, 1), act(4, 0, 0), act(5, 0), { action: 'undo', sequence: 6 },
    sourceRequest, act(7, 1), { action: 'close', sequence: 8 },
  ];
  const child = spawnSync(process.execPath, [entry, '--app', project, '--agent', '--no-open'],
    { input: requests.map(x => JSON.stringify(x)).join('\n') + '\n', timeout: 45000, encoding: 'utf8' });
  assert.ifError(child.error);
  assert.equal(child.status, 0, child.stderr);
  const results = child.stdout.trim().split('\n').map(JSON.parse);
  assert.deepEqual(results[1].modules, ['main.xang', 'inventory.xang', 'display.xang']);
  assert.equal(results[2].source, source);
  assert.ok(results.slice(4, 9).every(r => r.error));
  assert.equal(results[10].source, source.replace(patch.before, patch.after));
  assert.equal(results[15].source, source);
  assert.deepEqual(results.filter(r => r.state).map(r => r.state.observe),
    [[0, 0], [262143, 1], [262143, 1], [262143, 5], [0, 0], [262143, 5], [262143, 1], [262143, 2]]);
  assert.deepEqual(results.at(-1), { closed: true });
});
