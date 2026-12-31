// No Docker, compiler, model, network service or platform shell required.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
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

async function launch(t, provider) {
  const cwd = mkdtempSync(join(tmpdir(), 'xangiOS 日本語 '));
  const entry = fileURLToPath(new URL('../start.mjs', import.meta.url));
  const args = provider === 'none' ? [] : [provider === 'muse-cloud' ? 'muse.ai' : provider];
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
  async function frame(event, model, suggest = false) {
    const response = await fetch(new URL('/frame', url), {
      method: 'POST', headers: { Origin: url.origin, 'Content-Type': 'application/json' },
      body: JSON.stringify({ token, event, provider: model }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('X-Pending'), '0');
    assert.equal(response.headers.get('X-Suggest'), suggest ? 'wait' : '');
    assert.equal(response.headers.get('X-Revision'), 'factory');
    token = response.headers.get('X-Terminal');
    return Buffer.from(await response.arrayBuffer());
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
