// No Docker, compiler, model, network service or platform shell required.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';
import { overlay, appFile, commandsFile, skinFile } from '../tools/host/shell/runtime/edits.mjs';

function temp(t, close) {
  const dir = mkdtempSync(join(tmpdir(), 'xangiOS 日本語 '));
  t.after(async () => {
    // Windows locks the working directory for as long as any guest runs.
    await close?.();
    rmSync(dir, { recursive: true, force: true, maxRetries: 5 });
  });
  return dir;
}

async function launch(t, provider, app) {
  const cwd = mkdtempSync(join(tmpdir(), 'xangiOS 日本語 '));
  const entry = fileURLToPath(new URL('../start.mjs', import.meta.url));
  const args = provider === 'none' ? [] : [provider === 'muse-cloud' ? 'muse.ai' : provider];
  const path = join(cwd, 'my app.xang');
  if (app) {
    writeFileSync(path, app);
    args.push('--app', 'my app.xang');
  }
  const server = spawn(process.execPath, [entry, ...args, '--no-open'], {
    cwd, env: { TMPDIR: cwd, TEMP: cwd, TMP: cwd, PATH: '' },
    stdio: ['ignore', 'pipe', 'inherit', 'ipc'], windowsHide: true, timeout: 80000,
  });
  const done = once(server, 'exit');
  t.after(async () => {
    if (server.connected) server.disconnect();
    try {
      assert.deepEqual(await done, [0, null]);
      assert.deepEqual(readdirSync(cwd).filter(name => name.startsWith('xangios-')), []);
    } finally {
      rmSync(cwd, { recursive: true, force: true, maxRetries: 5 });
    }
  });
  const lines = createInterface({ input: server.stdout, crlfDelay: Infinity });
  let url;
  for await (const line of lines) {
    if (line.startsWith('Open ')) {
      url = new URL(line.slice(5));
      break;
    }
  }
  assert.ok(url);
  assert.equal(url.hostname, '127.0.0.1');
  assert.equal(url.search, '?model=' + provider);
  assert.match(await (await fetch(url)).text(), /<canvas/);
  let token = '';
  async function frame(event, model, suggest = false, tick) {
    const response = await fetch(new URL('/frame', url), {
      method: 'POST', headers: { Origin: url.origin, 'Content-Type': 'application/json' },
      body: JSON.stringify({ token, event, provider: model, app: app && 'missing.xang' }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('X-Pending'), '0');
    assert.equal(response.headers.get('X-Suggest'), suggest ? 'wait' : '');
    assert.equal(response.headers.get('X-Revision'), 'factory');
    if (tick !== undefined) assert.equal(response.headers.get('X-App-Tick'), tick);
    token = response.headers.get('X-Terminal');
    return Buffer.from(await response.arrayBuffer());
  }
  if (app) {
    assert.deepEqual(readFileSync(path), app);
    rmSync(path); // The server must have captured the source before listening.
    const first = await frame(['draw', true], 'codex', false, '1');
    const firstToken = token;
    await frame(['tap', 550, 92], undefined, false, '0');
    token = '';
    await frame(['draw', true], 'claude', false, '1');
    assert.notEqual(token, firstToken);
    token = firstToken;
    await frame(['key', -2, '/app', false], undefined, false, '0');
    await frame(['key', 13, '', false], undefined, false, '1');
    assert.equal(first.readUInt32BE(16), 960);
    return;
  }
  // muse.ai skips empty prompts even when AI conversion is active.
  const png = await frame(['draw', true], provider, provider === 'codex' || provider === 'claude');
  assert.equal(png.readUInt32BE(16), 960);
  assert.equal(png.readUInt32BE(20), 740);
  if (provider === 'none') {
    // Use a fresh tab with an explicit model to check the server-side lock.
    token = '';
    await frame(['draw', true], 'codex');
    await frame(['key', -2, 'こんにちは', false]);
    await frame(['key', 13, '', false]);
  } else {
    // The viewer would request suggestions after a pause. Check the signal
    // without calling a CLI, then switch to IME and back with F3.
    await frame(['key', -5, 'こん', false], undefined, true);
    await frame(['key', 114, '', false]);
    await frame(['key', 114, '', false], undefined, true);
  }
}

for (const provider of ['none', 'codex', 'claude', 'muse-cloud']) {
  test('start.mjs launches the loopback viewer with ' + provider, { timeout: 90000 },
    t => launch(t, provider));
}

test('--app starts a private copy in each tab and /app reopens it', { timeout: 90000 }, t =>
  launch(t, 'none', readFileSync(new URL('../samples/apps/harbor.xang', import.meta.url))));

test('sprite layers, bounds and failed events on the portable device', { timeout: 90000 }, async t => {
  const dir = temp(t);
  const { options } = await prepare(dir);
  const env = process.env;
  t.after(() => { process.env = env; });
  process.env = { ...env, XOS_PORTABLE: '1', XOS_DEVICE: options.device };
  const { App } = await import(pathToFileURL(join(dir, 'tree/tools/host/shell/guest/app.mjs')));
  const art = '# @sprite 1 ff0000 000000\n# |11|\n# |.2|\n';
  const tile = new App(art + [
    'load r0 24', 'eq r0 1 bad', 'store 28 7', 'store 31 1',
    'store 258 3', 'store 259 3', 'store 260 9', 'store 27 3',
    'store 640 -1', 'store 641 -1', 'store 642 1', 'store 643 2',
    'store 644 319', 'store 645 319', 'store 646 1', 'store 647 8',
    'store 648 1', 'store 649 1', 'store 650 1', 'store 651 1', 'ok',
    ':bad', 'store 29 8', 'store 642 2', 'ok', '',
  ].join('\n'));
  const frame = new Int32Array(322 * 322).fill(-1);
  tile.draw(frame, 322, 1, 1);
  const expected = new Int32Array(frame.length).fill(-1);
  for (let y = 1; y <= 320; y++) expected.fill(7, y * 322 + 1, y * 322 + 321);
  const red = 0xff0000;
  expected.set([red, red, red], 323);
  expected.set([9, red, red], 645);
  expected.set([9, 0, 0], 967);
  expected[320 * 322 + 320] = red;
  assert.equal(frame.findIndex((p, i) => p !== expected[i]), -1);
  const saved = tile.ram.slice();
  assert.throws(() => tile.event(1), /スプライト/);
  assert.deepEqual(tile.ram, saved);
  for (const bad of ['# @sprite 0 123456\n# |1|', '# @sprite 1 ffffff\n# |1|',
    '# @sprite 2 zzzzzz\n# |1|', '# @sprite 2 123456\n# |2|',
    '# @sprite 2 123456\n# |1|\n# |11|', '# @sprite 2 123456\n' + '# |1|\n'.repeat(17)])
    assert.throws(() => new App(art + bad + '\nok\n'), /@sprite/);
  for (const bad of ['store 27 -1', 'store 27 257', 'store 643 0', 'store 643 9'])
    assert.throws(() => new App(art + 'store 27 1\nstore 642 1\nstore 643 1\n' + bad + '\nok\n'), /スプライト/);
  // Doubling the four-word list fills all 256 entries, including the last.
  const copies = [4, 8, 16, 32, 64, 128, 256, 512].map(n => 'copy 640 ' + (640 + n) + ' ' + n);
  const full = new App(art + ['store 27 256', 'store 642 1', 'store 643 1',
    ...copies, 'store 1660 99', 'ok', ''].join('\n'));
  full.draw(frame, 320, 0, 0);
  assert.equal(frame[99], red);
  const old = new App('store 27 -1\nstore 640 42\nok\n');
  old.draw(frame, 320, 0, 0);
  assert.equal(old.ram[640], 42);
  const big = new App('# @memory 65536\nstore 65535 42\nok\n');
  assert.equal(big.ram[65535], 42);
  assert.equal(old.ram[65535], undefined);
  assert.throws(() => new App('# @memory 4096\nstore 4096 1\nok\n'), /実行/);
  const harbor = new App(readFileSync(new URL('../samples/apps/harbor.xang', import.meta.url)));
  harbor.check();
  assert.equal(harbor.ram.length, 4096);
  assert.equal(harbor.ram[27], 83);
  for (let i = 0; i < 15; i++) harbor.event(2);
  assert.equal(harbor.score, 1);
  harbor.event(1);
  assert.equal(harbor.ticking, false);

  const island = new App(readFileSync(new URL('../samples/apps/island.xang', import.meta.url)));
  island.check();
  assert.equal(island.ram.slice(2048, 2048 + 289).filter(Boolean).length, 289);
  assert.equal(island.ram[27], 3);
  for (let i = 0; i < 10; i++) island.event(3, 0, 0, [1]);
  assert.equal(island.ram[80], 8);
  assert.equal(island.ram[84], 0);
  island.event(1, 240, 70);
  assert.equal(island.score, 8);
  assert.equal(island.ram[80], 0);

  // Scroll a 63k-cell map by half a tile. Offscreen cells are checked
  // only when visible, before committing the new camera position.
  const map = art + '# @memory 65536\n# @tilemap 2048 256 248 8 80\n';
  const world = new App(map + [
    'load r0 24', 'eq r0 1 reveal', 'store 80 4', 'store 28 7',
    'store 2048 1', 'store 2305 1', 'store 65535 2',
    'store 31 1', 'store 258 2', 'store 259 2', 'store 260 9',
    'store 27 1', 'store 642 1', 'store 643 1', 'ok',
    ':reveal', 'store 80 2040', 'store 81 1976', 'ok', '',
  ].join('\n'));
  const view = new Int32Array(320 * 320);
  world.draw(view, 320, 0, 0);
  assert.deepEqual(Array.from(view.slice(320, 324)), [9, 0, red, red]);
  assert.deepEqual(Array.from(view.slice(12 * 320 + 4, 12 * 320 + 12)), [7, 7, 7, 7, 0, 0, 0, 0]);
  assert.throws(() => world.event(1), /タイル/);
  assert.equal(world.ram[80], 4);
  world.ram[65535] = 1;
  world.event(1);
  world.draw(view, 320, 0, 0);
  assert.equal(view[7], red);
  assert.equal(view[8], 7);
  for (const bad of ['tilemap 1663 1 1 4', 'tilemap 1664 17 17 3', 'tilemap 2048 1 1 8',
    'tilemap 1664 17 17 8 1665', 'tilemap 1664 17 17 8 24', 'observe 31 2',
    'action 84 33', 'action 80 1\n# @observe 79 2', 'action 1664 1\n# @tilemap 1664 1 1 4',
    'observe 1664 4097', 'action 1664 0', 'state 1\n# @state 2'])
    assert.throws(() => new App(art + '# @' + bad + '\nok\n'), /アプリの|@state/);
});

test('--app checks the actual boot before listening', { timeout: 90000 }, t => {
  const cwd = temp(t);
  const entry = fileURLToPath(new URL('../start.mjs', import.meta.url));
  const path = join(cwd, 'test.xang');
  function run(args, status, pattern) {
    const result = spawnSync(process.execPath, [entry, '--no-open', ...args], {
      cwd, env: { TMPDIR: cwd, TEMP: cwd, TMP: cwd, PATH: '' },
      windowsHide: true, timeout: 25000, encoding: 'utf8',
    });
    assert.ifError(result.error);
    assert.equal(result.status, status, result.stdout + result.stderr);
    assert.doesNotMatch(result.stdout, /^Open /m);
    assert.match(status || args.includes('--agent') ? result.stderr : result.stdout, pattern);
  }
  const args = ['--app', 'test.xang'];
  run(['--agent'], 1, /requires --app/);
  run([...args, '--agent', '--allow-edit'], 1, /Unknown option/);
  run(['--app'], 1, /Usage/);
  run([...args, ...args], 1, /one file/);
  for (const provider of ['codex', 'claude', 'muse.ai'])
    run([provider, '--check', ...args], 1, /AI off/);
  run(args, 1, /ENOENT/);
  run(['--app', 'test.txt'], 1, /[.]xang/);
  for (const [source, pattern] of [
    ['', /16 KiB/], [' '.repeat(16385), /16 KiB/], ['# あ', /ASCII/], ['ok\0', /ASCII/],
    ['bad instruction', /起動失敗 .*行\d+/], [':loop\ngoto loop\n', /起動失敗 .*起動・転送上限20000回/],
    ['store 31 65\nok\n', /起動失敗/],
  ]) {
    writeFileSync(path, source);
    run(source.startsWith(':loop') ? ['--check', ...args] : args, 1, pattern);
  }
  const star = readFileSync(new URL('../samples/apps/star.xang', import.meta.url), 'utf8');
  const full = star.padEnd(16384, '\n');
  writeFileSync(path, full);
  run(['--check', ...args], 0, /App boot OK/);
  run(['--check', ...args, '--agent'], 0, /App boot OK/);
  assert.equal(readFileSync(path, 'utf8'), full);
});

test('non-agent control rejects source access and edits', async t => {
  const { MachineRoom, options } = await prepare(temp(t));
  const app = readFileSync(new URL('../samples/apps/island.xang', import.meta.url));
  const room = new MachineRoom({ ...options, ai: false, app });
  t.after(() => room.close());
  const { token, sequence } = await room.control({ action: 'start' });
  await assert.rejects(room.control({ token, action: 'source' }));
  await assert.rejects(room.control({ token, sequence, action: 'edit', before: '# Island', after: '# Test' }));
  await assert.rejects(room.control({ token, sequence, action: 'undo' }));
});

for (const versioned of [false, true]) test('local agent edits and watch viewer, versioned ' + versioned,
  { timeout: 90000 }, async t => {
    const path = join(temp(t), 'island.xang');
    const island = readFileSync(new URL('../samples/apps/island.xang', import.meta.url), 'utf8');
    const original = versioned ? island : island.replace('# @state 1\n', '');
    writeFileSync(path, original);
    const entry = fileURLToPath(new URL('../start.mjs', import.meta.url));
    const child = spawn(process.execPath, [entry, '--app', path, '--no-open', '--agent'], { windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] });
    const done = once(child, 'close');
    t.after(async () => { child.stdin.end(); await done; });
    const reader = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    async function ask(request) {
      if (request) child.stdin.write((typeof request === 'string' ? request : JSON.stringify(request)) + '\n');
      const { value } = await reader.next();
      return JSON.parse(value);
    }
    const first = await ask();
    const { origin, hash } = new URL(first.watch);
    assert.equal(first.token, undefined);
    assert.equal(first.sequence, 1);
    assert.deepEqual(first.state, { app: 'custom', score: 0, observe: [0, 0],
      actionWords: 1, ticking: true, editable: true, undo: false });
    assert.equal((await fetch(first.watch)).status, 200);
    assert.equal((await fetch(origin)).status, 404);
    const post = route => fetch(origin + route, {
      method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json' },
      body: JSON.stringify({ view: hash.slice(1), after: 0 }),
    });
    for (const route of ['/control', '/frame']) assert.equal((await post(route)).status, 403);
    const watch = await post('/watch');
    assert.equal(watch.headers.get('X-Sequence'), '1');
    assert.equal(watch.headers.get('Content-Type'), 'image/png');
    for (const bad of ['{', 'x'.repeat(65537), { action: 'start' }, { action: 'state', token: 'x' },
      { action: 'open', sequence: 1, app: 'calc' }, { action: 'act', sequence: 1, values: [1], path },
      ...[[], [1, 2], [0.5], [2147483648], ['1'], [0]].map(values => ({ action: 'act', sequence: 1, values }))])
      assert.ok((await ask(bad)).error);
    const make = sequence => ask({ action: 'act', sequence, values: [1] });
    assert.deepEqual((await make(1)).state.observe, [1, 0]);
    assert.equal((await make(1)).error, 'stale');
    const patch = { action: 'edit', sequence: 2,
      before: 'set r1 1+r1\nle r1 8 update', after: 'set r1 3+r1\nle r1 8 update' };
    const source = () => ask({ action: 'source' });
    assert.deepEqual(await source(), { source: original, sequence: 2 });
    for (const [before, after] of [
      ['@memory 4096', '@memory 1'], ['store', 'load'], ['missing', 'ok'],
      ['store 27 3\n', 'store 27 257\n'], ['store 28 2195360', ':forever\ngoto forever'],
      ['store 648 4+r1', 'fail'], ['# Island', '# 島']]) {
      assert.ok((await ask({ ...patch, before, after })).error, before);
      assert.deepEqual(await source(), { source: original, sequence: 2 });
    }
    const next = await ask(patch);
    assert.equal(next.state.restarted, false);
    assert.deepEqual(next.state.observe, [1, 0]);
    assert.equal(next.state.undo, true);
    assert.equal(readFileSync(path, 'utf8'), original);
    assert.equal((await source()).source, original.replace(patch.before, patch.after));
    assert.deepEqual((await make(3)).state.observe, [4, 0]);
    assert.deepEqual((await ask({ action: 'act', sequence: 4, values: [2] })).state.observe, [0, 4]);
    assert.equal((await post('/watch')).headers.get('X-Sequence'), '5');
    const restored = await ask({ action: 'undo', sequence: 5 });
    assert.deepEqual(restored.state.observe, [1, 0]);
    assert.equal(restored.state.undo, false);
    assert.equal((await source()).source, original);
    assert.deepEqual((await make(6)).state.observe, [2, 0]);
    assert.equal((await ask({ action: 'tick', sequence: 7 })).sequence, 8);
    let sequence = 8;
    for (const [before, after] of [
      versioned ? ['@state 1', '@state 2'] : ['# Island', '# @state 1\n# Island'],
      ['@memory 4096', '@memory 8192'],
      [original, '# Headless\n# @observe 80 1\nstore 80 42\nok\n'],
    ]) {
      const changed = await ask({ action: 'edit', sequence, before, after });
      assert.equal(changed.state.restarted, true);
      assert.deepEqual(changed.state.observe, before === original ? [42] : [0, 0]);
      const undo = await ask({ action: 'undo', sequence: changed.sequence });
      assert.deepEqual(undo.state.observe, [2, 0]);
      assert.equal((await source()).source, original);
      sequence = undo.sequence;
    }
    assert.deepEqual(await ask({ action: 'close', sequence }), { closed: true });
    assert.deepEqual(await done, [0, null]);
    assert.equal(readFileSync(path, 'utf8'), original);
  });

test('AI off keeps chat, drafts and commands local even with model keys', { timeout: 90000 }, async t => {
  const { MachineRoom, options } = await prepare(temp(t));
  const calls = [];
  const model = async () => { calls.push('chat'); };
  const room = new MachineRoom({ ...options, ai: false, model, claudeModel: model,
    localModel: model, cloudModel: model, predict: async () => { calls.push('draft'); return []; } });
  try {
    let token = '';
    async function frame(event, provider) {
      const f = await room.frame({ token, event, provider });
      assert.equal(f.switchProvider, false);
      assert.equal(f.suggest, false);
      assert.equal(f.pending, false);
      token = f.token;
      return f;
    }
    const first = await frame(['draw', true], 'none');
    for (const x of [68, 370]) await frame(['tap', x, first.rect[1] - 80]);
    for (const key of [114, 115, 262]) await frame(['key', key, '', false]);
    await frame(['preedit', 'こんにちは']);
    await frame(['key', -2, 'こんにちは', false]);
    assert.deepEqual(await room.frame({ token, event: ['suggest'] }), { refresh: false });
    await frame(['key', 13, '', false]);
    await frame(['key', -2, '/calc 80-12+3', false]);
    assert.equal((await frame(['key', 13, '', false])).state.value, 71);
    await frame(['poll', false]);
    await frame(['key', -2, '/rewrite 色を変えて', false]);
    await frame(['key', 13, '', false]);
    assert.deepEqual(calls, []);
  } finally {
    await room.close();
  }
});

test('portable guest runs the real samples after a saved revision expires', { timeout: 90000 }, async t => {
  const { MachineRoom, options } = await prepare(temp(t));
  let calls = 0;
  const model = async (prompt, schema) => {
    calls++;
    assert.deepEqual(schema.properties.action.enum, ['chat', 'rewrite', 'undo', 'factory', 'operate']);
    assert.match(prompt, /電卓/);
    return { action: 'operate', text: '/calc 1+2', next: [] };
  };
  const room = new MachineRoom({ ...options, model, claudeModel: model });
  try {
    let token = '';
    async function frame(event, suggest = false) {
      const f = await room.frame({ token, event, revision: 'a'.repeat(32) });
      assert.equal(f.revision, 'factory');
      assert.equal(f.suggest, suggest);
      token = f.token;
      return f;
    }
    async function send(input) {
      await frame(['key', -2, input, false]);
      const f = await frame(['key', 13, '', false]);
      return f.pending ? frame(['poll']) : f;
    }
    await frame(['draw', true], true);
    await frame(['key', 114, '', false]); // Run the remaining sample checks in IME mode.
    await frame(['tap', 720, 393]);
    const center = await frame(['tap', 720, 390]);
    assert.equal(center.state.app, 'lines');
    assert.equal(center.state.board[4], 1);
    assert.equal((await frame(['poll', false])).image.readUInt32BE(16), 400);
    assert.deepEqual((await frame(['poll', true])).state.board, center.state.board);
    assert.equal((await send('/calc 80-12+3')).state.value, 71);
    await send('/source os/user.xang');
    assert.equal(calls, 0);
    assert.equal((await send('電卓で1+2')).state.value, 3);
    assert.equal(calls, 1);
    assert.deepEqual(readdirSync(options.versions), []);
  } finally {
    await room.close();
  }
});

test('portable host accepts only the three bounded data files', () => {
  const encode = text => Buffer.from(text).toString('base64');
  const source = encode('ok\n');
  for (const key of ['os/user.xang', 'os/../os/app.xang', 'tools/host/shell/guest/guest.mjs',
    'tools/host/external/pixels.html', 'os/ports.json', '__proto__'])
    assert.throws(() => overlay({}, { [key]: source }));
  for (const value of [null, encode('[]'), encode('{"q":"\\u0000"}'), encode('{"q":3}')])
    assert.throws(() => overlay({}, { [commandsFile]: value }));
  for (const value of [encode('x'.repeat(16385)), '////', 'YQ==?', encode('\0'), ''])
    assert.throws(() => overlay({}, { [appFile]: value }));
  const installed = overlay({}, { [appFile]: source, [commandsFile]: encode('{}') });
  assert.deepEqual(overlay(installed, { [appFile]: null }), { [commandsFile]: '{}' });
  assert.equal(installed[appFile], 'ok\n');
});

test('portable self-edit boots and rolls back a private, bounded xang game', { timeout: 90000 }, async t => {
  let room;
  const { MachineRoom, options } = await prepare(temp(t, () => room?.close()));
  const star = readFileSync(new URL('../samples/apps/star.xang', import.meta.url), 'utf8');
  const write = (path, after) => ({ path, op: 'write', before: '', after });
  let edits = [write(appFile, star)];
  const requests = [];
  let chats = 0;
  async function model(prompt, schema) {
    if (!schema.properties.edits) {
      chats++;
      return { action: 'rewrite', text: '星をタップするゲームを作って', next: [] };
    }
    requests.push(JSON.parse(prompt.trimEnd().split('\n').at(-1)));
    return { action: 'edit', summary: '星をタップして得点しよう！', reads: [], edits };
  }
  room = new MachineRoom({ ...options, model, claudeModel: model, cloudModel: model });
  let token = '';
  async function frame(...event) {
    const f = await room.frame({ token, event, provider: 'codex' });
    token = f.token;
    return f;
  }
  async function send(text) {
    await frame('key', -2, text, false);
    let f = await frame('key', 13, '', false);
    while (f.pending) f = await frame('poll');
    return f;
  }
  await frame('draw', true);
  const first = await send('星をタップするゲームを作って');
  assert.notEqual(first.revision, 'factory');
  assert.equal(first.tick, true);
  assert.deepEqual(first.state, { app: 'custom', score: 0 });
  assert.deepEqual(requests[0].sources.map(s => s.path), [skinFile, commandsFile, appFile]);
  assert.equal((await frame('tap', 720, 158)).state.score, 1);
  for (let i = 0; i < 4; ++i) await frame('tick');
  assert.equal((await frame('tap', 827, 158)).state.score, 1);
  assert.equal((await frame('tap', 827, 198)).state.score, 2);
  assert.equal((await frame('tap', 550, 92)).tick, false);
  assert.equal((await send('/app')).state.score, 2);
  assert.equal((await frame('poll', false)).image.readUInt32BE(16), 400);
  assert.equal((await frame('tap', 142, 88)).state.score, 3);
  await frame('poll', true);
  assert.equal((await send('/source os/app.xang')).tick, false);
  assert.equal((await frame('tap', 550, 92)).tick, true);
  assert.equal(requests.length, 1);
  const reload = provider => room.frame({ token: '', event: ['draw', true], provider,
    revision: first.revision });
  assert.equal((await reload('claude')).revision, 'factory');
  assert.deepEqual((await reload('codex')).state, first.state);

  // Ask for a permitted edit and a change to the shell in the same proposal.
  // The editor must reject the entire batch before loading either as code.
  edits = [write(commandsFile, '{"星":"拒否"}'), write('os/user.xang', 'ok\n')];
  assert.equal((await send('/rewrite 対象外の変更')).revision, first.revision);
  assert.match(requests.at(-1).error, /許可されていない/);

  // Bad installs leave even the previous game's running state intact.
  edits = [write(appFile, ':forever\ngoto forever\n')];
  const failed = await send('/rewrite 起動検査');
  assert.equal(failed.revision, first.revision);
  assert.equal(failed.state.score, 3);
  assert.equal(requests.at(-1).sources.find(s => s.path === appFile).text, star);
  assert.equal(requests.at(-1).sources.find(s => s.path === commandsFile).text.trim(), '{}');
  assert.match(requests.at(-1).feedback, /^起動失敗/);
  assert.ok(!requests.at(-1).feedback.includes(tmpdir()));

  edits = [{ path: appFile, op: 'replace', before: 'set r2 10+r2', after: 'set r2 5+r2' }];
  const slower = await send('/rewrite 星が落ちる速度を半分にして');
  assert.notEqual(slower.revision, first.revision);
  for (let i = 0; i < 8; ++i) await frame('tick');
  assert.equal((await frame('tap', 720, 198)).state.score, 1);
  assert.equal((await send('/undo')).revision, first.revision);

  const skin = JSON.parse(requests[0].sources[0].text);
  edits = [write(commandsFile, '{"星":"きらきら"}'),
    write(skinFile, JSON.stringify({ ...skin, background: '#112233' })),
    write(appFile, 'load r0 24\neq r0 1 loop\nok\n:loop\ngoto loop\n')];
  const next = await send('/rewrite 色とコマンドとアプリを変更');
  assert.notEqual(next.revision, first.revision);
  assert.equal(next.state.app, 'custom');
  assert.notEqual((await frame('tap', 720, 158)).state.app, 'custom');
  await send('星');
  assert.equal(chats, 1);
  assert.equal((await send('/undo')).revision, first.revision);
  assert.equal((await send('/factory')).revision, 'factory');
  assert.deepEqual(readdirSync(options.versions), []);
});
