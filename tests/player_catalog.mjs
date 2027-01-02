import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { copyFileSync, linkSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { catalog } from '../tools/host/shell/portable/catalog.mjs';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';
import { loadPlayer } from '../tools/host/player/preview.mjs';

function temp(t) {
  const dir = mkdtempSync(join(realpathSync(tmpdir()), 'catalog-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('catalog checks names and links on every selection without booting the directory', async t => {
  const dir = temp(t);
  const file = name => join(dir, name);
  const calls = [];
  const apps = catalog(dir, (_path, image) => calls.push(image.toString()));
  assert.deepEqual(apps.list(), []);
  const max = 'a'.repeat(32);
  for (const name of ['One', 'one', '-x', 'a.b', 'bad name', max, max + 'a', '9_a-B', 'hard'])
    writeFileSync(file(name + '.bin'), name);
  mkdirSync(file('sub.bin'));
  writeFileSync(file('sub.bin/nested.bin'), '');
  linkSync(file('hard.bin'), file('copy.bin'));
  if (process.platform !== 'win32') {
    symlinkSync(file('9_a-B.bin'), file('alias.bin'));
    symlinkSync(dir, file('link'));
    assert.throws(() => catalog(file('link'), loadPlayer).list());
  }
  const collision = readdirSync(dir).includes('one.bin') && readdirSync(dir).includes('One.bin');
  assert.deepEqual(apps.list(), ['9_a-B', ...collision ? [] : ['One'], max]);
  for (const cmd of ['/apps', '/app', '/app ../hard', '/app alias', '/app hard', '/app 9_a-B.bin'])
    assert.equal((await apps.select(cmd)).player, undefined);
  if (collision) await apps.select('/app One');
  assert.deepEqual(calls, []);
  await apps.select('/app 9_a-b');
  assert.deepEqual(calls, ['9_a-B']);
  for (let i = 0; i < 21; i++) writeFileSync(file('x' + i + '.bin'), '');
  assert.match((await apps.select('/apps')).message, /\/apps 2/);
  assert.match((await apps.select('/apps 2')).message, /\/app x9/);
  const cli = (...args) => execFileSync(process.execPath, ['start.mjs', '--check', '--apps', dir, ...args], { stdio: 'pipe' });
  cli();
  for (const args of [['--app', 'a.bin'], ['--apps', dir], ['--agent'], ['--allow-edit']])
    assert.throws(() => cli(...args));
});

test('two AI terminals keep independent snapshots through updates, errors and switching', async t => {
  const dir = temp(t), lab = temp(t);
  const write = (name, text) => writeFileSync(join(dir, name), text);
  mkdirSync(join(dir, 'assets/art'), { recursive: true });
  write('assets/art/index.json', '{}');
  write('assets/ja.json', '{}');
  write('test.xapp', '{"version":1,"entry":"test.xang"}');
  for (const [name, color] of [['Red', 16711680], ['Blue', 255]]) {
    write('player.json', JSON.stringify({ bundle: 'test.xapp', title: name, width: 1280, height: 720 }));
    write('test.xang', `# Test
# @memory 16384
store 27 1
store 8192 1
store 8195 2
store 8196 2
store 8197 ${color}
ok
`);
    execFileSync(process.execPath, ['tools/host/player/build.mjs', dir, join(dir, name + '.bin')]);
  }
  write('bad.bin', 'broken');
  const { MachineRoom, options } = await prepare(lab, { quiet: true });
  const calls = [];
  const room = new MachineRoom({ ...options, player: catalog(dir, loadPlayer),
    model: async prompt => { calls.push(prompt); return 'tap 1 2'; } });
  t.after(() => room.close());
  const event = (token, ...event) => room.frame({ token, event });
  const command = async (token, line) => {
    await event(token, 'key', -2, line, false);
    return event(token, 'key', 13, '', false);
  };
  const a = (await event('', 'draw')).token, b = (await event('', 'draw')).token;
  assert.equal((await event(a, 'play')).launch, undefined);
  for (const cmd of ['/apps', '/app', '/app ../Red', '/app bad']) {
    const result = await command(a, cmd);
    assert.equal(result.launch, undefined, cmd);
    assert.equal(result.pending, false);
  }
  const first = await command(a, '/app Red Go');
  assert.equal(first.goal, 'Go');
  assert.ok(first.launch && first.pageId);
  const original = room.appPage(first.pageId, true);
  copyFileSync(join(dir, 'Blue.bin'), join(dir, 'Red.bin'));
  const next = await command(b, '/app Red');
  assert.notEqual(next.launch, first.launch);
  assert.notDeepEqual(room.appPage(next.pageId, true), original);
  assert.equal(room.appPage(first.pageId, true), original);
  assert.equal(calls.length, 0);
  const play = token => room.play({ token, prompt: 'Goal', state: 'State' }, new AbortController().signal);
  assert.equal(await play(a), 'tap 1 2');
  await event(a, 'poll');
  await assert.rejects(play(a));
  assert.equal(room.appPage(first.pageId, true), undefined);
  assert.equal((await command(a, '/app Blue')).launch, next.launch);
  assert.equal((await command(b, '/app Red')).pageId, next.pageId);
  assert.equal((await command(a, '/app bad')).launch, undefined);
  assert.equal(await play(b), 'tap 1 2');
});
