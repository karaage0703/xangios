// Separate HTTP clients, a real guest and no credentials or model calls.
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const [tree, rom, image, mode] = process.argv.slice(2);
assert(mode === undefined || mode === '--samples');
process.env.XOS_ROM = resolve(rom);
const lib = pathToFileURL(resolve(tree, 'tools/host/shell/server') + '/');
const { MachineRoom } = await import(new URL('main.mjs', lib));
const { serve } = await import(new URL('device.mjs', lib));
const versions = mkdtempSync(join(tmpdir(), 'live-'));
let calls = 0;
const room = new MachineRoom({
  versions,
  image,
  device: resolve(tree, '../device'),
  model: async () => ++calls,
});
const server = await serve({
  host: '127.0.0.1',
  port: 0,
  viewer: resolve(tree, 'tools/host/external/pixels.html'),
  frame: room.frame.bind(room),
  live: room,
});
const origin = 'http://127.0.0.1:' + server.address().port;
async function post(
  route,
  body,
  status = 200,
  source = origin,
  signal = AbortSignal.timeout(15000)
) {
  const response = await fetch(origin + route, {
    method: 'POST',
    headers: { Origin: source, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  assert.equal(response.status, status, route);
  if (status !== 200) return;
  if (route === '/control') return response.json();
  assert.equal(response.headers.get('content-type'), 'image/png');
  if (route === '/watch') assert(!response.headers.has('x-terminal'));
  const data = Buffer.from(await response.arrayBuffer());
  assert.equal(data.readUInt32BE(16), 400);
  assert.equal(data.readUInt32BE(20), 740);
  return { data, sequence: Number(response.headers.get('x-sequence')) };
}
async function until(condition) {
  for (let i = 0; i < 200 && !condition(); i++) await delay(10);
  assert(condition());
}

try {
  assert.match(await (await fetch(origin + '/watch')).text(), /fetch\("\/watch"/);
  for (const path of ['/watch', '/control']) await post(path, {}, 403, 'http://example.org');
  const { token, view, sequence, state } = await post('/control', { action: 'start' });
  assert.equal(sequence, 1);
  assert.equal(state.app, 'home');
  assert.match(view, /^[0-9a-f]{64}$/);
  assert.notEqual(view, token);
  const screen = room.sessions.get(token).screen;
  const read = () => post('/control', { token, action: 'state' });
  const watch = (after) => post('/watch', { view, after });
  const home = await watch(0);
  assert.equal(home.sequence, 1);
  await post('/control', { token: view, action: 'open', app: 'lines', sequence }, 404);
  await post('/watch', { view: token, after: 0 }, 404);
  for (const key of [token, view]) await post('/frame', { token: key, event: ['draw'] }, 404);
  await post('/frame', { token: '', event: ['control', '/lines'] }, 400);
  for (const bad of [
    { action: 'rewrite' },
    { action: 'open', app: 'source' },
    { action: 'open', app: 'tasks' },
    { action: 'move', position: 0 },
    { action: 'move', position: '5' },
    { action: 'calculate', expression: '-1' },
    { action: 'calculate', expression: '1+2\n/home' },
    { action: 'home', extra: 1 },
  ])
    await post('/control', { token, sequence, ...bad }, 400);
  assert.deepEqual(await read(), { sequence, state });

  let current = sequence;
  async function send(action, args = {}) {
    const result = await post('/control', { token, sequence: current, action, ...args });
    assert.equal(result.sequence, ++current);
    assert.deepEqual(await read(), result);
    return result.state;
  }
  if (mode !== '--samples') {
    // The standard disk has no apps. SUBLEQ rejects the operation locally.
    const unavailable = await send('open', { app: 'lines' });
    assert.equal(unavailable.app, 'home');
    assert.equal(unavailable.status, 8);
    assert.equal((await watch(1)).sequence, current);
  } else {
    const waiting = Promise.all([watch(1), watch(1)]);
    await until(() => screen.waiters.size === 2);
    assert.equal((await send('open', { app: 'lines' })).turn, 1);
    const [one, two] = await waiting;
    assert.deepEqual(one, two);
    assert.equal(one.sequence, 2);
    assert(!one.data.equals(home.data));
    await post('/control', { token, sequence, action: 'move', position: 5 }, 409);
    let prior = one;
    for (const [index, position] of [5, 1, 2, 3, 8].entries()) {
      const next = watch(current);
      const result = await send('move', { position });
      assert.equal(result.board[position - 1], (index % 2) + 1);
      assert.equal(result.moves, index + 1);
      assert.equal(result.outcome, index === 4 ? 1 : 0);
      const image = await next;
      assert.equal(image.sequence, current);
      assert(!prior.data.equals(image.data));
      prior = image;
      console.log(current, result.result);
    }
    assert.deepEqual(await watch(0), prior);

    // A new terminal must not inherit the board or pick up the first display.
    const other = await post('/control', { action: 'start' });
    assert.notEqual(view, other.view);
    assert.deepEqual(await post('/watch', { view: other.view, after: 0 }), home);
    const idle = room.sessions.get(other.token);
    idle.used = 0;
    await post('/control', { token: other.token, action: 'state' });
    await post('/watch', { view: other.view, after: 0 });
    room.expire();
    await post('/watch', { view: other.view, after: 0 }, 404);
    assert.deepEqual(await watch(0), prior);

    const invalid = await send('move', { position: 6 });
    assert.equal(invalid.status, 3);
    assert.deepEqual(invalid.board, [2, 1, 2, 0, 1, 0, 0, 1, 0]);
    assert.equal((await send('reset')).moves, 0);
    assert.equal((await send('calculate', { expression: '120+45-8' })).value, 157);
    assert.equal((await send('calculate', { expression: '999+1' })).status, 4);
    assert.equal((await send('home')).app, 'home');
  }
  assert.equal(calls, 0);
  const full = Array.from({ length: 8 }, () => post('/watch', { view, after: current }, 200));
  await until(() => screen.waiters.size === 8);
  await post('/watch', { view, after: current }, 429);
  const lights = await send('open', { app: 'lights' });
  assert.equal(lights.app, mode === '--samples' ? 'lights' : 'home');
  assert.equal(calls, 0);
  for (const frame of await Promise.all(full)) assert.equal(frame.sequence, current);

  const cancel = new AbortController();
  const pending = post('/watch', { view, after: current }, 200, origin, cancel.signal);
  await until(() => screen.waiters.size === 1);
  cancel.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  await until(() => screen.waiters.size === 0);
  const last = post('/watch', { view, after: current }, 204);
  await until(() => screen.waiters.size === 1);
  await post('/control', { token, action: 'close', sequence: current });
  await last;
  await post('/watch', { view, after: 0 }, 404);
  await post('/control', { token, action: 'state' }, 404);
  console.log('Direct operations, live frames, permissions, abort and close OK');
} finally {
  server.close();
  await room.close();
  rmSync(versions, { recursive: true, force: true });
}
