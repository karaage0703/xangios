import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { request, Server } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import { preview } from '../tools/host/shell/server/stream.mjs';
import { searchMode } from '../tools/host/shell/server/settings.mjs';
import { complete, searchedAnswer, serve } from '../tools/host/shell/server/device.mjs';
import { claude } from '../tools/host/shell/server/claude.mjs';
import { museCloud } from '../tools/host/shell/server/muse-cloud.mjs';
import { chat, editor } from '../tools/host/shell/server/structured.mjs';
import { suggest } from '../tools/host/shell/server/completion.mjs';

const viewer = fileURLToPath(new URL('../tools/host/external/pixels.html', import.meta.url));
const local = '127.0.0.1';
const image = Buffer.from([137, 80, 78, 71]);
const response = {
  image,
  token: 'abc',
  revision: 'factory',
  pending: true,
  rect: [1, 2, 300, 400],
};

async function open(t, frame, host = local) {
  const server = await serve({ host, port: 0, viewer, frame });
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const { port } = server.address();
  const authority = host + ':' + port;
  return (method, path, data = '', extra = {}) =>
    new Promise((resolve, reject) => {
      const headers = {
        host: authority,
        origin: 'http://' + authority,
        'content-type': 'application/json; charset=utf-8',
        ...extra,
      };
      const req = request({ host: local, port, method, path, headers, agent: false }, (res) => {
        const chunks = [];
        res.on('data', (chunk) => chunks.push(chunk));
        res.on('error', reject);
        res.on('end', () =>
          resolve({
            status: res.statusCode,
            headers: res.headers,
            body: Buffer.concat(chunks),
          })
        );
      });
      req.on('error', reject);
      req.end(data);
    });
}

test('held Enter, F3 and F4 act only once and leave IME composition alone', async () => {
  const html = await readFile(viewer, 'utf8');
  const script = html.slice(html.indexOf('const keys ='), html.indexOf('function literal('));
  const events = [];
  const document = {};
  const list = { hidden: false };
  runInNewContext(script, { document, list, composing: false, send: (...args) => events.push(args) });
  document.onkeydown({ key: 'Enter', keyCode: 13, preventDefault: () => assert.fail() });
  assert.deepEqual(events, []);
  list.hidden = true;
  for (const repeat of [false, true, true]) {
    let prevented = false;
    document.onkeydown({
      key: 'Enter', keyCode: 13, shiftKey: false, repeat, preventDefault() { prevented = true; },
    });
    assert.ok(prevented);
  }
  for (const keyCode of [9, 114, 115]) {
    document.onkeydown({ keyCode, isComposing: true, preventDefault: () => assert.fail() });
  }
  for (const repeat of [false, true]) {
    for (const keyCode of [114, 115])
      document.onkeydown({ keyCode, shiftKey: false, repeat, preventDefault() {} });
  }
  assert.deepEqual(events, [['key', 13, '', false], ['key', 114, '', false], ['key', 115, '', false]]);
});

test('two taps on one frame cannot accept two successive suggestions', async () => {
  const html = await readFile(viewer, 'utf8');
  const script = html.slice(html.indexOf('function send('), html.indexOf('function point('));
  const events = [];
  const context = {
    desktop: { matches: false }, screenPort: { width: 400 },
    queue: Promise.resolve(), generation: 1, token: 'tab', revision: 'factory',
    fetch: async (_, request) => {
      events.push(JSON.parse(request.body).event);
      return { ok: true, headers: { get: () => null }, blob: () => image };
    },
    URL: { createObjectURL() {}, revokeObjectURL() {} },
    Image: class { naturalWidth = 400; decode() {} },
    graphics: { drawImage() {}, getImageData: () => ({ data: [0, 0, 0, 0] }) },
    document: { body: { style: {} } }, alignInput() {},
  };
  await runInNewContext(script + 'send("tap",134,415); send("tap",134,415); queue', context);
  assert.equal(context.generation, 2);
  assert.deepEqual(events, [['tap', 134, 415]]);
});

test('animation waits for visible idle frames and never replays a stale timer', async () => {
  const html = await readFile(viewer, 'utf8');
  const script = html.slice(html.indexOf('function send('), html.indexOf('function point('));
  const events = [], timers = [];
  const context = {
    desktop: { matches: true }, screenPort: { width: 960 }, pointer: null,
    queue: Promise.resolve(), generation: 0, token: 'tab', revision: 'factory',
    setTimeout: fn => timers.push(fn), clearTimeout() {},
    fetch: async (_, request) => {
      events.push(JSON.parse(request.body).event[0]);
      const headers = { 'X-App-Tick': events.length <= 2 ? '1' : '0', 'X-Terminal': 'tab' };
      return { ok: true, headers: { get: key => headers[key] }, blob: () => image };
    },
    URL: { createObjectURL() {}, revokeObjectURL() {} },
    Image: class { naturalWidth = 960; decode() {} },
    graphics: { drawImage() {}, getImageData: () => ({ data: [0, 0, 0, 0] }) },
    document: { body: { style: {} }, hidden: true }, alignInput() {},
  };
  await runInNewContext(script + 'send("draw"); queue', context);
  timers.shift()();
  await context.queue;
  assert.deepEqual(events, ['draw']);
  context.document.hidden = false;
  timers.shift()();
  context.send('tap', 551, 89);
  await context.queue;
  assert.deepEqual(events, ['draw', 'tick', 'tap']);
  timers.shift()();
  await context.queue;
  assert.equal(events.length, 3);
  assert.equal(timers.length, 0);
});

test('a switch blocks keys until paint, restores on failure and replaces expired terminals', async () => {
  const html = await readFile(viewer, 'utf8');
  const script = html.slice(html.indexOf('function send('), html.indexOf('function point('));
  for (const status of [404, 502]) {
    const sent = [];
    let release, started;
    const waiting = new Promise(resolve => { started = resolve; });
    const context = {
      desktop: { matches: false }, screenPort: { width: 400 },
      queue: Promise.resolve(), generation: 1, token: 'local', revision: 'factory', provider: 'muse-cloud',
      providers: ['codex', 'muse', 'claude', 'muse-cloud'], searchOff: true,
      sessions: new Map([['codex', { token: 'old', revision: 'factory' }]]),
      device: {}, history: { replaceState() {} }, setTimeout: fn => fn(),
      fetch: async (_, request) => {
        sent.push(JSON.parse(request.body));
        if (sent.length === 2) {
          started();
          await new Promise(resolve => { release = resolve; });
          return { ok: false, status };
        }
        const headers = { 'X-Switch': sent.length === 1 ? '1' : '0',
          'X-Terminal': status === 404 ? 'fresh' : 'local' };
        return { ok: true, headers: { get: key => headers[key] }, blob: () => image };
      },
      URL: { createObjectURL() {}, revokeObjectURL() {} },
      Image: class { naturalWidth = 400; decode() {} },
      graphics: { drawImage() {}, getImageData: () => ({ data: [0, 0, 0, 0] }) },
      document: { body: { style: {} } }, alignInput() {},
    };
    const work = runInNewContext(script + 'send("key",115,"",false); send("key",-5,"A",false); queue', context);
    await waiting;
    assert.equal(context.device.readOnly, true);
    context.send('key', -5, 'B', false);
    context.send('key', 13, '', false);
    release();
    await work;
    await context.queue;
    assert.equal(context.device.readOnly, false);
    assert.deepEqual(sent.map(r => r.event[0]), ['key', 'poll', status === 404 ? 'draw' : 'poll']);
    assert.equal(sent[1].token, 'old');
    if (status === 404) assert.equal(sent[2].search, 'off');
    assert.equal(sent[2].token, status === 404 ? '' : 'local');
    assert.equal(context.provider, status === 404 ? 'codex' : 'muse-cloud');
    assert.equal(context.token, status === 404 ? 'fresh' : 'local');
  }
});

test('on a missing frame the viewer polls instead of submitting Enter again', async () => {
  const html = await readFile(viewer, 'utf8');
  const script = html.slice(html.indexOf('function send('), html.indexOf('async function paint('));
  const events = [];
  const context = {
    token: 'tab', queue: Promise.resolve(), generation: 0,
    setTimeout: (fn) => fn(),
    paint: async (event) => {
      events.push(event[0]);
      if (events.length === 2) throw Error('dropped');
      return events.length === 1;
    },
  };
  await runInNewContext(script + 'send("key", 13, "", false); queue', context);
  assert.deepEqual(events, ['key', 'poll', 'poll']);
  assert.equal(context.send.interrupted, false);
});

test('viewer routes, HEAD and frame transport', async (t) => {
  const events = [];
  const send = await open(t, (body) => {
    events.push(body);
    return response;
  });
  const html = await readFile(viewer);
  for (const path of ['/', '/?factory=1', '/?model=codex', '/?model=muse', '/?model=claude',
    '/?model=muse-cloud', '/?model=muse-cloud&search=off', '/?model=claude&search=off',
    '/?search=off', '/?model=codex&search=off', '/?model=muse&search=off', '/?factory=1&search=off',
    '/?model=muse&search=off&factory=1', '/?factory=1&model=claude', '/?model=none&factory=1']) {
    for (const method of ['GET', 'HEAD']) {
      const { status, headers, body } = await send(method, path);
      assert.equal(status, 200);
      assert.equal(headers['content-length'], String(html.length));
      assert.equal(headers['content-type'], 'text/html; charset=utf-8');
      assert.equal(headers['content-security-policy'], "frame-ancestors 'none'");
      assert.equal(headers['cache-control'], 'no-store');
      assert.equal(headers['referrer-policy'], 'no-referrer');
      assert.equal(headers['x-content-type-options'], 'nosniff');
      assert.deepEqual(body, method === 'GET' ? html : Buffer.alloc(0));
    }
  }
  const event = { event: ['入力', '😀'] };
  const data = JSON.stringify(event);
  const result = await send('POST', '/frame', data + ' '.repeat(65536 - Buffer.byteLength(data)));
  assert.deepEqual(events, [event]);
  assert.equal(result.status, 200);
  assert.deepEqual(result.body, image);
  assert.equal(result.headers['content-type'], 'image/png');
  assert.equal(result.headers['x-terminal'], 'abc');
  assert.equal(result.headers['x-revision'], 'factory');
  assert.equal(result.headers['x-pending'], '1');
  assert.equal(result.headers['x-input-rect'], '1,2,300,400');
});

test('reject invalid envelopes before frame and return device errors without details', async (t) => {
  let calls = 0;
  const send = await open(t, (body) => {
    calls++;
    throw Object.assign(new Error('private'), body);
  });
  for (const path of ['/?factory=0', '/?factory=1&factory=1', '/?model=other', '/?model=claude&model=muse', '/?model=muse-cloud&search=on'])
    assert.equal((await send('GET', path)).status, 404);
  assert.equal((await send('GET', '/', '', { host: 'wrong' })).status, 404);
  assert.equal((await send('POST', '/frame?', '{}')).status, 403);
  for (const headers of [
    { host: 'wrong' },
    { origin: 'null' },
    { origin: [] },
    { origin: ['x', 'y'] },
    { 'content-type': 'text/plain' },
    { 'content-type': ['application/json', 'application/json'] },
  ]) {
    assert.equal((await send('POST', '/frame', '{}', headers)).status, 403);
  }
  for (const body of ['', '{', Buffer.from([34, 255, 34]), '{}'.padEnd(65537)]) {
    assert.equal((await send('POST', '/frame', body)).status, 400);
  }
  assert.equal(
    (await send('POST', '/frame', '{}', { 'transfer-encoding': 'chunked' })).status,
    400
  );
  assert.equal(calls, 0);
  for (const status of [410, 429, undefined]) {
    const result = await send('POST', '/frame', JSON.stringify({ status }));
    assert.equal(result.status, status ?? 400);
    assert.equal(result.body.length, 0);
    assert.equal(result.headers['cache-control'], 'no-store');
  }
  assert.equal(calls, 3);
});

// Replace PATH completely so no real CLI can be reached, even on mock failure.
async function mockCli(t, name, script) {
  const dir = await mkdtemp(join(tmpdir(), 'device-test-'));
  const path = process.env.PATH;
  t.after(async () => {
    process.env.PATH = path;
    await rm(dir, { recursive: true, force: true });
  });
  await writeFile(join(dir, name), '#!' + process.execPath + '\n' + script, { mode: 0o700 });
  process.env.PATH = dir;
  return dir;
}

test('Tailscale owner checks keep adjacent 64-bit UIDs distinct', async (t) => {
  const dir = await mockCli(
    t,
    'tailscale',
    `
    const [cmd, flag, ip] = process.argv.slice(2);
    if (cmd !== 'whois' || flag !== '--json') process.exit(1);
    process.stdout.write(require('node:fs').readFileSync(__dirname + '/' + ip));
  `
  );
  const listen = Server.prototype.listen;
  t.mock.method(Server.prototype, 'listen', function (port) {
    return listen.call(this, port, local);
  });
  for (const host of ['0.0.0.0', 'localhost', '100.63.255.255', '100.128.0.1']) {
    await assert.rejects(serve({ host, port: 0 }), /loopback/);
  }
  const host = '100.64.0.1';
  const id = '9007199254740992';
  const other = '9007199254740993';
  const record = (ip, user, node = user, tags = []) =>
    writeFile(
      join(dir, ip),
      '{"UserProfile":{"ID":' +
        user +
        '},"Node":{"User":' +
        node +
        ',"Tags":' +
        JSON.stringify(tags) +
        '}}'
    );
  await record(host, id, other);
  await assert.rejects(serve({ host, port: 0 }), /owner/);
  await record(host, id);
  const send = await open(t, () => response, host);
  assert.equal((await send('GET', '/')).status, 403);
  for (const args of [[other], [id, other], [id, id, ['tag:server']], ['0']]) {
    await record(local, ...args);
    assert.equal((await send('GET', '/')).status, 403);
  }
  await record(local, id);
  assert.equal((await send('GET', '/')).status, 200);
});

test('only chat text is visible across split JSON escapes and surrogate pairs', () => {
  const lead = '{"action":"chat","text":"';
  const answer = '行1\n"あ"\\続き😀';
  const json = JSON.stringify({ action: 'chat', text: answer, next: ['非表示'] })
    .replace('😀', '\\ud83d\\ude00');
  let last = '';
  for (let end = 0; end <= json.length; end++) {
    const part = preview(json.slice(0, end));
    assert.ok(part.isWellFormed());
    assert.ok(answer.startsWith(part) && part.startsWith(last));
    last = part;
  }
  assert.equal(last, answer);
  assert.equal(preview('{"action":"rewrite","text":"実行目的'), '');
  assert.equal(preview(lead + '危険\\u0000'), '');
  assert.equal(preview(lead + 'a'.repeat(1201)), '');
});

test('search is disabled by default and invalid settings stop startup', () => {
  assert.equal(searchMode(), 'disabled');
  assert.equal(searchMode('live'), 'live');
  assert.equal(searchMode('disabled'), 'disabled');
  assert.throws(() => searchMode('disable'), /XOS_WEB_SEARCH/);
  assert.throws(() => searchMode(''), /XOS_WEB_SEARCH/);
});

test('only an explicit server opt-in allows live search, and a tab can still opt out', () => {
  const settings = new URL('../tools/host/shell/server/settings.mjs', import.meta.url);
  const schema = new URL('../tools/host/shell/guest/codex.json', import.meta.url);
  for (const [env, expected] of [
    [{}, 'disabled'],
    [{ XOS_WEB_SEARCH: 'disabled' }, 'disabled'],
    [{ XOS_WEB_SEARCH: 'live' }, 'live'],
  ]) {
    const child = spawnSync(process.execPath, ['--input-type=module', '-e', `
      import { codexTurn } from '${settings}';
      import { readFileSync } from 'node:fs';
      const {chat, editor} = JSON.parse(readFileSync(new URL('${schema}')));
      console.log(codexTurn('question', chat, true).search,
        codexTurn('question', chat, false).search, codexTurn('edit', editor.schema, true).search);
    `], { env, encoding: 'utf8' });
    assert.equal(child.status, 0, child.stderr);
    assert.equal(child.stdout.trim(), expected + ' disabled disabled');
  }
});

test('search events cannot trigger an operation or expose intermediate messages', () => {
  const event = (item) => JSON.stringify({type: 'item.completed', item}) + '\n';
  const done = JSON.stringify({type: 'turn.completed'});
  const reply = (action) => event({type: 'agent_message', phase: 'final_answer',
    text: JSON.stringify({action, text: '本文', next: []})});
  const results = event({type: 'agent_message', phase: 'commentary', text: '途中'}) +
    event({type: 'web_search', results: 'raw'});
  const source = event({type: 'agent_message', phase: 'final_answer', text: 'ok'});
  assert.equal(searchedAnswer(source + done, true), 'ok');
  assert.throws(() => searchedAnswer(source, true), /Incomplete/);
  assert.throws(() => searchedAnswer(results + source + done, true), /Invalid source/);
  assert.equal(searchedAnswer(results + reply('chat') + done).text, '本文');
  assert.throws(() => searchedAnswer(results + reply('chat')), /Incomplete/);
  assert.throws(() => searchedAnswer(results + done), /Incomplete/);
  for (const action of ['undo', 'factory', 'rewrite', 'operate']) {
    assert.throws(() => searchedAnswer(results + reply(action) + done), /search action/);
    assert.equal(searchedAnswer(reply(action) + done).action, action);
  }
});

function isolateHome(t, dir) {
  const home = process.env.HOME;
  const config = process.env.CODEX_HOME;
  delete process.env.CODEX_HOME;
  process.env.HOME = dir;
  t.after(() => {
    if (config === undefined) delete process.env.CODEX_HOME;
    else process.env.CODEX_HOME = config;
    if (home === undefined) delete process.env.HOME;
    else process.env.HOME = home;
  });
}

async function checkSearch(t, dir, command) {
  const config = new URL('../tools/host/shell/guest/codex.json', import.meta.url);
  const { chat, editor } = JSON.parse(await readFile(config, 'utf8'));
  const reordered = Object.fromEntries(Object.entries(chat).reverse());
  const notify = command === 'app-server' ? () => {} : undefined;
  const signal = new AbortController().signal;
  const path = join(dir, 'args');
  for (const [name, mode, run] of [
    ['chat', process.env.XOS_WEB_SEARCH ?? 'disabled', () => complete('completed', reordered, notify, signal)],
    ['chat opted out', 'disabled', () => complete('completed', chat, notify, signal, false)],
    ['editor', 'disabled', () => complete('completed', editor.schema, notify, signal)],
    ['completion', 'disabled', () => suggest('codex', { base: 'あ', initial: '' }, signal)],
    ['unknown', 'disabled', () => complete('completed', { ...chat, required: ['text'] }, notify, signal)],
  ]) {
    await t.test(command + ' search: ' + name, async () => {
      await rm(path, { force: true });
      await run();
      const args = JSON.parse(await readFile(path, 'utf8'));
      assert.equal(args[0], command);
      const flags = args.filter((arg) => arg.startsWith('web_search='));
      assert.deepEqual(flags, [`web_search="${mode}"`]);
      assert.equal(args[args.indexOf(flags[0]) - 1], '-c');
      assert.ok(args.includes('features.multi_agent=false'));
      assert.ok(args.includes('memories.use_memories=false'));
      assert.ok(args.includes('memories.generate_memories=false'));
    });
  }
}

test('Codex uses an ephemeral chat turn and ignores commentary and foreign events', async (t) => {
  const dir = await mockCli(t, 'codex', String.raw`
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    if (process.argv[2] === 'login') {
      console.error('WARNING: test startup');
      console.log('Logged in using ChatGPT');
    } else {
      assert.equal(process.argv[2], 'app-server');
      assert(!process.argv.includes('--stdio'));
      assert(!process.argv.includes('--forced-login-method'));
      assert(process.argv.includes('forced_login_method="chatgpt"'));
      fs.writeFileSync(__dirname + '/args', JSON.stringify(process.argv.slice(2)));
      const home = process.env.CODEX_HOME;
      assert.deepEqual(fs.readdirSync(home), ['auth.json']);
      assert.equal(fs.readlinkSync(home + '/auth.json'), __dirname + '/custom/auth.json');
      fs.writeFileSync(__dirname + '/work', home);
      const send = (data) => console.log(JSON.stringify(data));
      const params = { threadId: 'thread', turnId: 'turn', itemId: 'answer' };
      const event = (method, more) => send({method, params: {...params, ...more}});
      const delta = (delta, more = {}) => event('item/agentMessage/delta', {delta, ...more});
      require('node:readline').createInterface({input: process.stdin}).on('line', line => {
        const {id, method, params:p} = JSON.parse(line);
        if (method === 'initialize') return send({id, result:{}});
        if (method === 'thread/start') {
          assert.equal(p.ephemeral, true);
          assert.equal(p.approvalPolicy, 'never');
          assert.equal(p.sandbox, 'read-only');
          return send({id, result:{thread:{id:'thread'}, sandbox:{type:'readOnly'},approvalPolicy:'never'}});
        }
        if (method !== 'turn/start') return;
        assert.equal(p.outputSchema.type, 'object');
        send({id, result:{turn:{id:'turn'}}});
        const item = {type:'agentMessage', id:'answer', phase:'final_answer'};
        if (p.input[0].text.endsWith('unsafe')) {
          event('item/started', {item:{type:'webSearch', id:'search'}});
          event('item/completed', {item:{...item, text:JSON.stringify({action:'undo',text:'',next:[]})}});
          return event('turn/completed', {turn:{id:'turn',status:'completed'}});
        }
        event('item/started', {item:{...item, phase:'commentary'}});
        delta('{"action":"chat","text":"非表示');
        event('item/started', {item});
        delta('別のスレッド', {threadId:'other'});
        delta('別の項目', {itemId:'other'});
        const text = JSON.stringify({action:'chat',text:'青い空',next:['夕方は？']});
        const split = text.indexOf('い');
        delta(text.slice(0,split));
        if (p.input[0].text === 'stop') return;
        delta(text.slice(split));
        event('item/completed', {item:{...item, text}});
        const status = p.input[0].text === 'failed' ? 'failed' : 'completed';
        event('turn/completed', {turn:{id:'turn',status}});
      });
    }
  `);
  isolateHome(t, dir);
  process.env.CODEX_HOME = join(dir, 'custom');
  await mkdir(process.env.CODEX_HOME);
  await writeFile(join(process.env.CODEX_HOME, 'auth.json'), '{}');
  const parts = [];
  const result = await complete('completed', { type: 'object' }, (text) => parts.push(text));
  assert.deepEqual(parts, ['青', '青い空']);
  assert.deepEqual(result, { action: 'chat', text: '青い空', next: ['夕方は？'] });
  await assert.rejects(complete('failed', { type: 'object' }, () => {}));
  const stop = new AbortController();
  await assert.rejects(complete('stop', { type: 'object' }, () => stop.abort(), stop.signal));
  assert.equal(stop.signal.aborted, true);
  assert.equal(existsSync(await readFile(join(dir, 'work'), 'utf8')), false);
  await checkSearch(t, dir, 'app-server');
  const { chat } = JSON.parse(await readFile(new URL('../tools/host/shell/guest/codex.json', import.meta.url)));
  await assert.rejects(complete('unsafe', chat, () => {}), /search action/);
});

test('app control passes a private, temporary screen image to Codex', async t => {
  const dir = await mockCli(t, 'codex', `
    const fs = require('node:fs');
    const args = process.argv.slice(2);
    if (args.join(' ') === 'login status') {
      console.error('Logged in using ChatGPT');
      process.exit(0);
    }
    const path = args.at(-2);
    if (args.at(-3) !== '--image' || args.at(-1) !== '-' ||
        !args.includes('web_search="disabled"') || !args.includes('features.shell_tool=false') ||
        fs.readFileSync(0, 'utf8') !== 'tap red' || (fs.statSync(path).mode & 0o077)) process.exit(1);
    fs.writeFileSync(__dirname + '/path', path);
    fs.copyFileSync(path, __dirname + '/seen');
    console.log(JSON.stringify({type:'item.completed',item:{type:'agent_message',text:'tap 10 20'}}));
    console.log(JSON.stringify({type:'turn.completed'}));
  `);
  isolateHome(t, dir);
  assert.equal(await complete('tap red', 'text', undefined, undefined, false, image), 'tap 10 20');
  assert.deepEqual(await readFile(join(dir, 'seen')), image);
  assert.equal(existsSync(await readFile(join(dir, 'path'), 'utf8')), false);
});

test('Codex isolates cwd, environment, flags, prompt and byte limit', async (t) => {
  const dir = await mockCli(
    t,
    'codex',
    `
    const fs = require('node:fs');
    const args = process.argv.slice(2);
    if (args.join(' ') === 'login status') {
      fs.writeFileSync(__dirname + '/cwd', process.cwd());
      console.error(fs.existsSync(__dirname + '/deny') ? 'API key' : 'Logged in using ChatGPT');
    } else {
      const input = fs.readFileSync(0, 'utf8');
      fs.writeFileSync(__dirname + '/args', JSON.stringify(args));
      if (input === 'limit' || input === 'over') {
        process.stdout.write('{}'.padEnd(input === 'limit' ? 49152 : 49153));
      } else if (input === 'exit') process.exit(1);
      else if (input === 'array') console.log('[]');
      else if (input === 'source' && args.includes('--json') && !args.includes('--output-schema')) {
        console.log(JSON.stringify({type:'item.completed',item:{type:'agent_message',
          phase:'final_answer',text:'os/a_control.xang'}}));
        console.log(JSON.stringify({type:'turn.completed'}));
      } else if (args.includes('--json')) {
        console.log(JSON.stringify({type:'item.completed',item:{type:'web_search'}}));
        console.log(JSON.stringify({type:'item.completed',item:{type:'agent_message',
          phase:'final_answer',text:JSON.stringify({action:'chat',text:'晴れ',next:[]})}}));
        console.log(JSON.stringify({type:'turn.completed'}));
      }
      else console.log(JSON.stringify({ args, input, cwd: process.cwd(),
        keys: Object.keys(process.env), schema: JSON.parse(fs.readFileSync('reply.json')) }));
    }
  `
  );
  // Completion passes notify even when the login file is absent.
  isolateHome(t, dir);
  const prompt = '--help\n$(echo hello) 日本語';
  const schema = { type: 'object', description: '入力' };
  const result = await complete(prompt, schema);
  assert.deepEqual(result.schema, schema);
  assert.equal(result.input, prompt);
  assert.equal(existsSync(result.cwd), false);
  assert.ok(result.keys.every((key) => ['LANG', 'PATH', 'HOME'].includes(key)));
  assert.deepEqual(result.args, [
    'exec',
    '--ignore-user-config',
    '--ignore-rules',
    '--skip-git-repo-check',
    '--sandbox',
    'read-only',
    '--ephemeral',
    '--color',
    'never',
    '--output-schema',
    join(result.cwd, 'reply.json'),
    '-c',
    'approval_policy="never"',
    '-c',
    'forced_login_method="chatgpt"',
    '-c',
    'project_doc_max_bytes=0',
    '-c',
    'mcp_servers={}',
    '-c',
    'features.shell_tool=false',
    '-c',
    'features.unified_exec=false',
    '-c',
    'features.apps=false',
    '-c',
    'features.plugins=false',
    '-c',
    'features.hooks=false',
    '-c',
    'features.js_repl=false',
    '-c',
    'features.apply_patch_freeform=false',
    '-c',
    'memories.use_memories=false',
    '-c',
    'memories.generate_memories=false',
    '-c',
    'features.multi_agent=false',
    '-c',
    'features.memories=false',
    '-c',
    'features.code_mode=false',
    '-c',
    'web_search="disabled"',
    '-c',
    'model_reasoning_effort="low"',
    '-',
  ]);
  assert.equal(await complete('source', 'text'), 'os/a_control.xang');
  assert.ok(JSON.parse(await readFile(join(dir, 'args'))).includes('web_search="disabled"'));
  await assert.rejects(complete('search', 'text'), /Invalid source/);
  assert.deepEqual(await complete('limit', schema), {});
  for (const input of ['over', 'exit', 'array']) await assert.rejects(complete(input, schema));
  await checkSearch(t, dir, 'exec');
  await writeFile(join(dir, 'deny'), '');
  await assert.rejects(complete(prompt, schema), /ChatGPT login required/);
  assert.equal(existsSync(await readFile(join(dir, 'cwd'), 'utf8')), false);
});

test('Codex timeout kills the isolated process group and removes the schema', async (t) => {
  const dir = await mockCli(
    t,
    'codex',
    `
    if (process.argv[2] === 'login') console.log('Logged in using ChatGPT');
    else {
      const fs = require('node:fs');
      fs.writeFileSync(__dirname + '/pid', JSON.stringify([process.pid, process.cwd()]));
      fs.renameSync(__dirname + '/pid', __dirname + '/ready');
      setInterval(() => {}, 1000);
    }
  `
  );
  const timers = [];
  const schedule = globalThis.setTimeout;
  let expire;
  t.mock.method(globalThis, 'setTimeout', (fn, ms, ...args) => {
    timers.push(ms);
    if (ms === 75000) expire = fn;
    return schedule(fn, Math.min(ms, 5000), ...args);
  });
  const kill = t.mock.method(process, 'kill');
  const done = assert.rejects(complete('test', {}), /Codex did not complete/);
  const ready = join(dir, 'ready');
  for (let i = 0; i < 300 && !existsSync(ready); i++) await delay(10);
  expire?.();
  await done;
  const [pid, cwd] = JSON.parse(await readFile(ready, 'utf8'));
  assert.deepEqual(timers, [12000, 75000]);
  assert.deepEqual(kill.mock.calls[0].arguments, [-pid, 'SIGKILL']);
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
  assert.equal(existsSync(cwd), false);
});

test('Claude Code is tool-free, streams only chat text and checks the final result', async t => {
  const dir = await mockCli(t, 'claude', String.raw`
    const assert = require('node:assert/strict');
    const args = process.argv.slice(2);
    const option = flag => args[args.indexOf(flag) + 1];
    assert.equal(option('--tools'), '');
    assert.equal(option('--setting-sources'), '');
    assert.equal(option('--output-format'), 'stream-json');
    assert.equal(option('--permission-mode'), 'dontAsk');
    for (const flag of ['--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence'])
      assert.ok(args.includes(flag));
    assert.equal(require('node:fs').realpathSync(process.env.HOME), process.cwd());
    assert.equal(process.env.CLAUDE_CONFIG_DIR,
      process.platform === 'darwin' ? undefined : require('node:path').join(process.env.HOME, '.claude'));
    assert.equal(process.env.XOS_MUSE_PYTHON, undefined);
    const input = require('node:fs').readFileSync(0, 'utf8');
    assert.ok(!args.includes(input));
    const emit = msg => console.log(JSON.stringify(msg));
    emit({ type: 'system', subtype: 'init', tools: input === 'tool' ? ['Bash'] : [] });
    let result = { action: 'chat', text: '青空', next: ['なぜ？'] };
    if (input === 'edit') result = { action: 'reject', summary: '不可', reads: [], edits: [] };
    if (input.includes('予測入力')) result = { candidates: ['こんにちは','こんばんは','こんな'] };
    if (input === 'invalid') result.unexpected = true;
    if (input === 'missing') process.exit(0);
    for (const text of ['{"action":"chat","text":"青','空","next":["なぜ？"]}'])
      emit({ type: 'stream_event', event: { type: 'content_block_delta', delta: { type: 'text_delta', text } } });
    emit({ type: 'result', subtype: 'success', is_error: input === 'error',
      stop_reason: input === 'cut' ? 'max_tokens' : 'end_turn', result: input === 'source' ? 'ok' : JSON.stringify(result) });
    if (input === 'exit') process.exitCode = 1;
  `);
  const seen = [];
  assert.deepEqual(await claude('色は？', chat, s => seen.push(s)),
    { action: 'chat', text: '青空', next: ['なぜ？'] });
  assert.deepEqual(seen, ['青', '青空']);
  assert.equal(await claude('source', 'text'), 'ok');
  await assert.rejects(claude('cut', 'text'), /Incomplete/);
  assert.equal((await claude('edit', editor.schema)).action, 'reject');
  assert.deepEqual(await suggest('claude', { base: 'こん', initial: '' }), ['にちは', 'ばんは', 'な']);
  for (const input of ['missing', 'tool', 'cut', 'error', 'exit', 'invalid'])
    await assert.rejects(claude(input, chat));
  await assert.rejects(claude('bad', {}));
  await assert.rejects(claude('cancel', chat, undefined, AbortSignal.abort()));
  await rm(join(dir, 'claude'));
  await assert.rejects(claude('offline', chat));
});

test('muse.ai separates side chats and checks each structured reply against its request', async t => {
  const dir = await mockCli(t, 'bridge', String.raw`
    const assert = require('node:assert/strict');
    assert.deepEqual(process.argv.slice(2), ['-I', '-m', 'muse_cli.bridge']);
    assert.equal(process.env.ANTHROPIC_API_KEY, undefined);
    const emit = msg => console.log(JSON.stringify(msg));
    emit({ event: 'ready', data: {} });
    let sid;
    let sent = false;
    require('node:readline').createInterface({ input: process.stdin }).on('line', line => {
      const { id, method, params } = JSON.parse(line);
      require('node:fs').appendFileSync(__dirname + '/methods', method + '\n');
      if (method === 'open' || method === 'new_chat') {
        sid = method === 'open' ? params.session_id : params.title;
        assert.ok(['xangiOS chat', 'xangiOS completion', 'xangiOS edit'].includes(sid));
        emit({ id, result: { chat: { session_id: sid } } });
      } else if (method === 'send') {
        assert.ok(!sent);
        sent = true;
        const input = params.text.split('\n').at(-1);
        if (input === 'abort') return;
        if (input === 'source') {
          assert.equal(method, 'send');
          assert.equal(sid, 'xangiOS edit');
          assert.ok(!params.text.includes('"request"'));
          emit({ id, result: { sent: true, baseline: 4 } });
          const message = { text: 'fail', role: 'assistant', seq: 5, final: true };
          emit({ event: 'draft', data: { session_id: sid, message } });
          emit({ event: 'message', data: { session_id: 'main', message } });
          emit({ event: 'message', data: { session_id: sid, message: { ...message, seq: 4 } } });
          emit({ event: 'message', data: { session_id: sid, message: { ...message, text: 'ok' } } });
          return;
        }
        const request = /"request":"([a-f0-9]{16})"/.exec(params.text)[1];
        const packet = result => JSON.stringify({ request, result });
        emit({ id, result: { sent: true, baseline: 4 } });
        const send = (text, extra = {}, session_id = sid, event = 'message') =>
          emit({ event, data: { session_id, message: { text, role: 'assistant', seq: 6,
            final: event === 'message', ...extra } } });
        const wrong = packet({ action: 'factory', text: 'old', next: [] });
        send(wrong, {}, 'main');
        send(wrong, { seq: 3 });
        send(wrong, { push: true });
        send(wrong, { role: 'user' });
        send(wrong.replace(request, 'old'));
        if (sid === 'xangiOS completion') {
          assert.equal(JSON.parse(input).入力, 'こん');
          send(packet({ candidates: ['こんにちは', 'こんばんは', 'こんな'] }));
        } else if (sid === 'xangiOS edit') {
          assert.equal(input, 'edit');
          send(packet({ action: 'reject', summary: '不可', reads: [], edits: [] }));
        } else if (input === 'bad') {
          send(packet({ action: 'erase', text: 'invalid', next: [] }));
        } else {
          assert.equal(input, '虹は？');
          send(packet({ action: 'chat', text: '虹' }), {}, sid, 'draft');
          send(packet({ action: 'chat', text: '{"action":"undo"}', next: [] }));
        }
      } else if (method === 'shutdown') emit({ id, result: {} });
      else process.exit(1);
    });
  `);
  const old = process.env.XOS_MUSE_PYTHON;
  const home = process.env.HOME;
  t.after(() => {
    if (home === undefined) delete process.env.HOME;
    else process.env.HOME = home;
    if (old === undefined) delete process.env.XOS_MUSE_PYTHON;
    else process.env.XOS_MUSE_PYTHON = old;
  });
  process.env.XOS_MUSE_PYTHON = join(dir, 'bridge');
  process.env.HOME = dir;
  const session = {};
  for (let i = 0; i < 2; i++) {
    const parts = [];
    const result = await museCloud('虹は？', chat, s => parts.push(s), undefined, session);
    assert.deepEqual(parts, ['虹']);
    assert.deepEqual(result, { action: 'chat', text: '{"action":"undo"}', next: [] });
  }
  await assert.rejects(suggest('muse-cloud', { base: 'draft', initial: '' }));
  assert.equal(await readFile(join(dir, 'methods'), 'utf8'), 'new_chat\nsend\nshutdown\nopen\nsend\nshutdown\n');
  assert.deepEqual(await suggest('muse-cloud', { base: 'こん', initial: '' }, undefined, session),
    ['にちは', 'ばんは', 'な']);
  assert.equal(await museCloud('source', 'text', undefined, undefined, session), 'ok');
  assert.equal(await museCloud('source', 'text', undefined, undefined, session), 'ok');
  assert.ok((await readFile(join(dir, 'methods'), 'utf8')).endsWith('new_chat\nsend\nshutdown\n'.repeat(2)));
  assert.equal((await museCloud('edit', editor.schema, undefined, undefined, session)).action, 'reject');
  assert.equal(new Set(Object.values(session).map(s => s.id)).size, 3);
  await assert.rejects(museCloud('bad', chat, undefined, undefined, session), /Invalid answer/);
  await assert.rejects(museCloud('edit', {}, undefined, undefined, session), /Invalid schema/);
  await assert.rejects(museCloud('abort', chat, undefined, AbortSignal.timeout(200), session));
});
