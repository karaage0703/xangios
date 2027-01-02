import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync, spawnSync} from 'node:child_process';
import {
  mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, renameSync, rmSync,
  symlinkSync, truncateSync, writeFileSync
} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {maxPackageBytes} from '../tools/player/wasm/runtime.mjs';
import {unpack, repack} from './xaz_fixture.mjs';

const player = join(import.meta.dirname, '../tools/host/player');
function run(...args) {
  const result = spawnSync(process.execPath, [join(player, 'library.mjs'), ...args], {encoding:'utf8'});
  assert.ifError(result.error);
  return result;
}
function ok(...args) {
  const result = run(...args);
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}
function fail(...args) {
  const result = run(...args);
  assert.equal(result.status, 1, args.join(' '));
  assert.ok(result.stderr);
  return result.stderr;
}

test('manage XAZ4 files in a local library', async t => {
  const root = mkdtempSync(join(realpathSync(tmpdir()), 'player-library-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const dir = join(root, 'sd', 'apps');
  const source = join(root, 'Demo.bin');
  const next = join(root, 'new.BIN');
  const target = join(dir, 'Demo.bin');
  mkdirSync(join(root, 'assets/art'), {recursive:true});
  writeFileSync(join(root, 'assets/art/index.json'), '{}');
  writeFileSync(join(root, 'assets/ja.json'), '{"11":"①"}');
  writeFileSync(join(root, 'app.xapp'), '{"version":1,"entry":"app.xang","modules":["step.xang"]}');
  writeFileSync(join(root, 'app.xang'), '# Test\n# @memory 16384\nstore 576 1\nok\n');
  writeFileSync(join(root, 'step.xang'), 'copy 25 100 1\nok\n');
  writeFileSync(join(root, 'player.json'), '{"width":1280,"height":720,"bundle":"app.xapp","title":"First"}');
  execFileSync(process.execPath, [join(player, 'build.mjs'), root, source], {stdio:'pipe'});
  const original = readFileSync(source);
  const raw = unpack(original);
  const offset = raw.indexOf('"First"');
  assert.ok(offset >= 0);
  raw.write('"Other"', offset);
  const updated = repack(original, raw);
  writeFileSync(next, updated);

  await t.test('install creates parents, list sorts direct files, update preserves spelling', () => {
    fail('update', dir, source);
    ok('install', dir, source);
    ok('install', dir, next, '0_a-B');
    fail('install', dir, next, 'DEMO');
    assert.deepEqual(readFileSync(target), original);
    mkdirSync(join(dir, 'nested'));
    writeFileSync(join(dir, 'nested/hidden.bin'), original);
    writeFileSync(join(dir, 'note.txt'), 'keep');
    assert.equal(ok('list', dir), '0_a-B.bin\nDemo.bin');
    ok('update', dir, next, 'demo');
    assert.deepEqual(readFileSync(target), updated);
    ok('remove', dir, '0_A-b');
    fail('remove', dir, '0_A-b');
    assert.equal(ok('list', dir), 'Demo.bin');
    assert.equal(readFileSync(join(dir, 'note.txt'), 'utf8'), 'keep');
  });

  await t.test('USB sync fails before accessing the port on invalid requests', () => {
    const saved = readFileSync(target);
    assert.match(fail('usb', dir, 'unused'), /--replace/);
    assert.match(fail('pack', dir, target), /outside/);
    assert.match(fail('pack', dir, join(dir, 'output.fat')), /outside/);
    const broken = join(dir, 'Broken.bin');
    writeFileSync(broken, saved.subarray(0, -1));
    assert.match(fail('usb', dir, 'unused', '--replace'), /Bad page table/);
    truncateSync(broken, 13 * 1024 * 1024 + 1);
    assert.match(fail('usb', dir, 'unused', '--replace'), /13 MiB/);
    rmSync(broken);
    assert.deepEqual(readFileSync(target), saved);
  });

  await t.test('invalid input leaves the installed bytes and directory unchanged', () => {
    const before = readdirSync(dir);
    const bad = join(root, 'bad.bin');
    writeFileSync(bad, original.subarray(0, -1));
    fail('update', dir, bad, 'Demo');
    truncateSync(bad, 128 * 1024 * 1024 + 1);
    assert.match(fail('update', dir, bad, 'Demo'), /Bad page table/);
    truncateSync(bad, maxPackageBytes + 1);
    assert.match(fail('update', dir, bad, 'Demo'), /XAZ4 package limit/);
    for (const name of ['', '../Demo', '/Demo', 'a\\b', '_bad', 'a'.repeat(33), 'NUL', 'cOn', 'Aux', 'PRN', 'com1', 'LPT9'])
      fail('install', dir, source, name);
    fail('remove', dir, '../Demo');
    fail('remove', dir, 'Demo', 'extra');
    assert.deepEqual(readdirSync(dir), before);
    assert.deepEqual(readFileSync(target), updated);
  });

  await t.test('sync failure cleans the temporary file and preserves the previous version', () => {
    const before = readdirSync(dir);
    const hook = join(root, 'sync-failure.mjs');
    writeFileSync(hook, [
      "import fs from 'node:fs';",
      "import {syncBuiltinESMExports} from 'node:module';",
      "fs.fsyncSync = () => { throw Error('simulated sync failure'); };",
      "syncBuiltinESMExports();"
    ].join('\n'));
    const result = spawnSync(process.execPath, [
      '--import', hook, join(player, 'library.mjs'), 'update', dir, source
    ], {encoding:'utf8'});
    assert.equal(result.status, 1);
    assert.match(result.stderr, /simulated sync failure/);
    assert.deepEqual(readdirSync(dir), before);
    assert.deepEqual(readFileSync(target), updated);
  });

  await t.test('reject links in source, library and destination', () => {
    const linked = join(root, 'link.bin');
    symlinkSync(source, linked);
    fail('update', dir, linked, 'Demo');
    const alias = join(root, 'alias');
    symlinkSync(dir, alias, 'dir');
    fail('install', join(alias, 'sub'), source);
    const link = join(dir, 'other.bin');
    symlinkSync(source, link);
    fail('list', dir);
    fail('update', dir, next, 'other');
    fail('remove', dir, 'other');
    assert.deepEqual(readFileSync(link), original);
    rmSync(link);
  });

  await t.test('refuse ambiguous names and concurrent writers', () => {
    const duplicate = join(dir, 'demo.BIN');
    try { writeFileSync(duplicate, original, {flag:'wx'}); }
    catch (err) { if (err.code !== 'EEXIST') throw err; }
    if (readdirSync(dir).includes('demo.BIN')) {
      fail('list', dir);
      fail('remove', dir, 'demo');
      fail('update', dir, source);
      rmSync(duplicate);
    }
    const lock = join(dir, '.library.lock');
    mkdirSync(lock);
    fail('update', dir, source);
    assert.deepEqual(readFileSync(target), updated);
    rmSync(lock, {recursive:true});
    renameSync(target, join(dir, 'Demo.BIN'));
    fail('install', dir, source);
    ok('remove', dir, 'demo');
    assert.equal(ok('list', dir), '');
  });
});
