import assert from 'node:assert/strict';
import { EventEmitter, getEventListeners } from 'node:events';
import { readFileSync } from 'node:fs';
import http from 'node:http';
import { PassThrough } from 'node:stream';
import test from 'node:test';
import { suggest } from '../tools/host/shell/server/completion.mjs';
import { muse } from '../tools/host/shell/server/muse.mjs';

const { chat, editor } = JSON.parse(
  readFileSync(new URL('../tools/host/shell/guest/codex.json', import.meta.url))
);
const model = 'muse-glimmer-1.5-30b';
const answer = { action: 'chat', text: '虹🌈', next: ['なぜ？'] };
const event = (content, extra = {}) =>
  'data: ' + JSON.stringify({ index: 0, content, stop: false, ...extra }) + '\r\n\r\n';
const end = (extra) => event('', { stop: true, model, stop_type: 'eos', ...extra });
const turn = (result) => event(JSON.stringify(result)) + end();

function mockServer(t, send) {
  const calls = [];
  t.mock.method(http, 'request', (options, respond) => {
    const request = new EventEmitter();
    const response = new PassThrough();
    response.statusCode = 200;
    response.headers = { 'content-type': 'text/event-stream' };
    request.destroy = () => { request.destroyed = true; };
    request.end = (body) => {
      calls.push({ options, body, request, response });
      options.signal.addEventListener('abort', () => {
        request.emit('error', Error('aborted'));
        response.destroy();
      });
      send(response, respond);
    };
    return request;
  });
  return calls;
}

test('fixed local completion streams cumulative chat text across UTF-8 and JSON splits', async (t) => {
  const calls = mockServer(t, (response, respond) => {
    respond(response);
    const bytes = Buffer.from(event('{"action":"chat","text":"虹') +
      event('\\ud83c') + event('\\udf08","next":["なぜ？"]}') + end({ prompt: 'private' }));
    const at = bytes.indexOf('虹') + 1;
    response.write(bytes.subarray(0, at));
    setImmediate(() => response.end(bytes.subarray(at)));
  });
  const parts = [];
  const result = await muse(Buffer.from('例<|eot|>'), structuredClone(chat), (s) => parts.push(s));
  assert.deepEqual(result, answer);
  assert.deepEqual(parts, ['虹', '虹🌈']);
  const [{ options, body, request }] = calls;
  assert.equal(options.hostname, '127.0.0.1');
  assert.equal(options.port, 8001);
  assert.equal(options.path, '/completion');
  assert.equal(options.method, 'POST');
  assert.equal(options.agent, false);
  assert.equal(options.headers['Content-Length'], Buffer.byteLength(body));
  const data = JSON.parse(body);
  assert.equal(data.model, model);
  assert.equal(data.stream, true);
  assert.deepEqual(data.json_schema, chat);
  assert.equal(data.prompt, '<|start|>user<|message|>例\\u003c|eot|><|eot|><|start|>assistant to=user<|message|>');
  assert.ok(request.destroyed);
});

test('whole xang is never previewed or returned before a final stop', async t => {
  const source = 'store 24 6\nok\n';
  const turns = [event(source) + end(), event('ok'), event('ok') + end({ stop_type: 'limit' })];
  const calls = mockServer(t, (response, respond) => {
    respond(response);
    response.end(turns.shift());
  });
  assert.equal(await muse('編集', 'text'), source);
  assert.ok(!Object.hasOwn(JSON.parse(calls[0].body), 'json_schema'));
  await assert.rejects(muse('編集', 'text', () => {}), /Invalid schema/);
  for (let i = 0; i < 2; i++) await assert.rejects(muse('編集', 'text'), /Incomplete/);
});

test('editor returns structured edits without a chat preview', async (t) => {
  const edit = { action: 'edit', summary: '変更', reads: [],
    edits: [{ path: 'demo', op: 'replace', before: 'a', after: 'b' }] };
  const calls = mockServer(t, (response, respond) => {
    respond(response);
    response.end(turn(edit));
  });
  assert.deepEqual(await muse('編集', editor.schema), edit);
  // A mixed reply (action=edit and reads=[...]) used to exhaust every retry.
  const { json_schema: grammar } = JSON.parse(calls[0].body);
  const { reads, edits, summary } = editor.schema.properties;
  const branches = grammar.oneOf;
  assert.ok(Array.isArray(branches), 'Muse must choose a single editor action');
  assert.equal(branches.length, 3);
  for (const [action, expectedReads, expectedEdits] of [
    ['read', { ...reads, minItems: 1, maxItems: 8 }, { const: [] }],
    ['edit', { const: [] }, { ...edits, minItems: 1, maxItems: 64 }],
    ['reject', { const: [] }, { const: [] }],
  ]) {
    const branch = branches.find((s) => s.properties.action.const === action);
    assert.deepEqual(branch, {
      ...editor.schema,
      properties: { action: { const: action }, summary, reads: expectedReads, edits: expectedEdits },
    });
  }
});

test('untrusted parameters and pre-aborted calls never connect', async (t) => {
  const calls = mockServer(t, () => { throw Error('unexpected connection'); });
  for (const prompt of [{}, Buffer.from([255]), '虹'.repeat(100001)])
    await assert.rejects(muse(prompt, chat));
  for (const schema of [{}, editor, { ...chat, $ref: 'file:///example' }, { ...chat, required: [] }])
    await assert.rejects(muse('test', schema));
  await assert.rejects(muse('test', editor.schema, () => {}));
  await assert.rejects(muse('test', chat, undefined, AbortSignal.abort()));
  assert.equal(calls.length, 0);
});

test('redirects, broken events, incomplete turns and wrong schemas fail closed', async (t) => {
  let body;
  const calls = mockServer(t, (response, respond) => {
    if (body === null) {
      response.statusCode = 307;
      response.headers.location = 'https://example.invalid/';
    }
    respond(response);
    response.end(body);
  });
  const data = event(JSON.stringify(answer));
  const cases = [null, Buffer.from([255]), 'data: {\n', data, data + end({ model: 'other' }),
    data + end({ stop_type: 'limit' }), data + end({ truncated: true }), data + end() + end(),
    event('', { error: 'failed' }) + data + end(), turn([]), turn({ ...answer, extra: true }),
    turn({ ...answer, next: ['a', 'b', 'c', 'd'] }), turn({ ...answer, next: ['x'.repeat(11)] }),
    turn({ ...answer, action: 'edit' }), turn({ ...answer, text: 'x'.repeat(1201) })];
  for (body of cases) await assert.rejects(muse('test', chat));
  assert.equal(calls.length, cases.length);
  assert.ok(calls.every(({ request, response }) => request.destroyed && response.destroyed));
});

test('bounds raw event bytes and decoded JSON bytes independently', async (t) => {
  let body;
  mockServer(t, (response, respond) => {
    respond(response);
    response.end(body);
  });
  const json = JSON.stringify(answer);
  const limit = json + ' '.repeat(49152 - Buffer.byteLength(json));
  body = event(limit) + end();
  assert.deepEqual(await muse('test', chat), answer);
  body = event(limit + ' ') + end();
  await assert.rejects(muse('test', chat), /answer limit/);
  body = Buffer.alloc(2097153);
  await assert.rejects(muse('test', chat), /event limit/);
});

test('abort during preview stops buffered updates and cleans up', async (t) => {
  const controller = new AbortController();
  const calls = mockServer(t, (response, respond) => {
    respond(response);
    response.write(event('{"action":"chat","text":"a') + event('b","next":[]}') + end());
  });
  const parts = [];
  await assert.rejects(muse('test', chat, (part) => {
    parts.push(part);
    controller.abort();
  }, controller.signal));
  assert.deepEqual(parts, ['a']);
  assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
  assert.ok(calls[0].request.destroyed && calls[0].response.destroyed);
});

test('deadline covers connection and stalled body', async (t) => {
  let expire, connected = false;
  t.mock.method(globalThis, 'setTimeout', (fn, ms) => {
    assert.equal(ms, 75000);
    expire = fn;
  });
  const calls = mockServer(t, (response, respond) => {
    if (connected) respond(response);
  });
  for (connected of [false, true]) {
    const pending = assert.rejects(muse('test', chat));
    await Promise.resolve();
    expire();
    await pending;
    assert.ok(calls.at(-1).request.destroyed);
  }
});

test('Muse draft stays on loopback and only accepts a complete response from Muse', async (t) => {
  const result = { content: 'こんにちは\nばんは\nにちは', model, stop: true, stop_type: 'eos' };
  const calls = mockServer(t, (response, respond) => {
    respond(response);
    response.end(JSON.stringify(result));
  });
  const input = { base: 'こん', initial: '' };
  assert.deepEqual(await suggest('muse', input), ['にちは', 'ばんは']);
  assert.equal(calls[0].options.hostname, '127.0.0.1');
  assert.equal(JSON.parse(calls[0].body).model, model);
  result.model = 'other';
  await assert.rejects(suggest('muse', input), /Invalid Muse/);
  result.model = model;
  result.stop_type = 'limit';
  await assert.rejects(suggest('muse', input), /Invalid Muse/);
  await assert.rejects(suggest('unknown', input), /unknown model/);
  assert.equal(calls.length, 3);
});
