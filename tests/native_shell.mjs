// Run against an unmodified build with the real interpreter, ROM and Docker.
// The scripted device provides no credentials and cannot contact Codex.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [tree, rom, image, option] = process.argv.slice(2);
assert(option === undefined || option === '--samples');
const samples = option === '--samples';
const device = path.resolve(tree, '../device');
process.env.XOS_DEVICE = device;
process.env.XOS_ROM = path.resolve(rom);
const lib = pathToFileURL(path.resolve(tree, 'tools/host/shell') + '/');
const { MachineRoom } = await import(new URL('server/main.mjs', lib));
const { Guest } = await import(new URL('guest/guest.mjs', lib));
const { assemble, getText, meta, run } = await import(new URL('runtime/io.mjs', lib));
const read = (name) => fs.readFileSync(path.join(tree, 'os', name));
const programs = Object.keys(JSON.parse(read('programs.json')));
assert(!fs.readdirSync(tree, { recursive: true }).some((s) => /\.py[co]?$/.test(s)));
assert.equal(programs.includes('t_dispatch'), samples);
assert.equal(fs.existsSync(path.join(tree, 'adapters/boards/tab5/panel_art.bin')), samples);
assert.deepEqual(
  fs.readdirSync(path.join(tree, 'apps')).sort(),
  samples
    ? [
        'calc.bin',
        'calc_input.bin',
        'calc_view.bin',
        'inference',
        'lights.bin',
        'lines.bin',
        'lines_io.bin',
        'panel_input.bin',
        'panel_view.bin',
        'rise.bin',
        'xang',
      ]
    : ['inference', 'xang']
);
for (const name of programs) {
  assert(assemble(read(name + '.xang')).equals(read(name + '.bin')), name);
}
console.log('Bit-exact self-assembly:', programs.length);

// Structured providers get the same assistant identity and textual screen state.
for (const provider of ['codex', 'muse', 'claude', 'muse-cloud']) {
  const prompts = [];
  const viewer = new Guest(async ({ prompt }) => {
    prompts.push(prompt);
    return { answer: { action: 'chat', text: 'xangiです。', next: [] } };
  });
  viewer.session.provider = provider;
  const ask = async (question) => {
    viewer.t.key(-2, question);
    viewer.t.submit();
    await viewer.resolve();
    const prompt = prompts.at(-1);
    assert.match(prompt, /^あなたは xangiOS/);
    assert.match(prompt, /名前は「xangi」/);
    assert.doesNotMatch(prompt, /codex|muse|claude/i);
    return JSON.parse(prompt.split('\n').at(-1));
  };
  assert.deepEqual(await ask('名前は？'), { 今回: '名前は？', 画面: 'ホーム', 履歴: [] });
  if (samples) {
    viewer.t.key(-2, '/calc 80-12+3');
    viewer.t.submit();
  }
  const next = await ask('今の画面は？');
  assert.equal(next.今回, '今の画面は？');
  assert.equal(next.画面, samples ? '電卓 · 71' : 'ホーム');
  assert.deepEqual(next.履歴[0], ['名前は？', 'xangiです。']);
}

// A transport failure must not execute a proposal or clear the draft.
const requests = [];
const agent = new Guest(async ({ prompt, schema }) => {
  assert.equal(schema.properties.action.enum.includes('operate'), samples);
  assert.equal(prompt.includes('/calc'), samples);
  assert.doesNotMatch(prompt, /\/(tasks|complete|create)\b/);
  requests.push(JSON.parse(prompt.trimEnd().split('\n').at(-1)));
  if (requests.length === 1) return {};
  return {
    answer: samples
      ? { action: 'operate', text: '/calc 80-12+3' }
      : { action: 'chat', text: '式を入力してください。' },
  };
});
const terminal = agent.t;
terminal.key(-2, '一😀二');
terminal.key(1);
assert.equal(terminal.selected, true);
assert.deepEqual(terminal.span, [0, 3]);
terminal.key(-5, '計算して');
assert.equal(terminal.selected, false);
assert.equal(terminal.draft, '計算して');
for (const [status, kind] of [
  [429, 1],
  [502, 2],
  [504, 3],
  [-1, 3],
  [-2, 4],
  [503, 0],
]) {
  terminal.submit();
  terminal.failure(status);
  assert.equal(terminal.pending, null);
  assert.equal(terminal.draft, '計算して');
  assert.equal(terminal.error, meta.t.errors[kind]);
}
terminal.submit();
await agent.resolve();
assert.equal(terminal.error, meta.t.errors[4]);
assert.equal(terminal.pending, null);
assert.equal(terminal.state[197], 0);
terminal.submit();
await agent.resolve();
if (samples) assert.equal(terminal.state[197], 71);
else assert.deepEqual(terminal._turns().at(-1), ['計算して', '式を入力してください。']);
assert.equal(requests[0].今回, '計算して');
assert.deepEqual(requests[0], requests[1]);
const choose = (op, attempts, full, parent) => {
  const ram = new Int32Array(4096);
  ram.set([op, attempts, 10, 0, full, parent], 24);
  return run('switch', ram)[30];
};
assert.equal(choose(2, 0, 0, 0), 3);
assert.equal(choose(2, 0, 0, 1), 2);
assert.equal(choose(1, 1, 1, 0), 0);
assert.equal(choose(1, 1, 0, 0), 1);
console.log('Selection, transport failures, retry, AI operation and recovery decisions OK');

const guest = new Guest();
{
  const hint = 'codex login で ChatGPT にログインしてください。';
  const disconnected = new Guest(async () => ({ hint }));
  disconnected.t.key(-2, 'こんにちは');
  disconnected.t.submit();
  await disconnected.resolve();
  assert.equal(disconnected.t.pending, null);
  assert.equal(disconnected.t.error, hint);
  assert.equal(disconnected.t.draft, 'こんにちは');
  for (const hint of ['Codex CLI が時間内に応答しませんでした。', 'codex login を確認してください。']) {
    let calls = 0;
    const editor = new Guest(async () => { calls++; return { hint }; });
    editor.t.key(-2, '/rewrite 画面を黒にして');
    editor.t.submit();
    await editor.resolve();
    assert.equal(editor.t.pending, null);
    assert.equal(editor.t.error, hint);
    assert.equal(calls, 1);
  }
}
const records = [['factory', { paths: [], summary: '標準版', parent: null }]];
// The desktop home is a preview. It must not open a source file, change the
// prompt, or add a synthetic /panel or /apps command to the chat.
{
  const desktop = new Guest();
  await desktop.boot({ command: 0, state: null, records, wide: true, provider: 'muse' });
  const { session: s, t, display } = desktop;
  assert(!s.source, 'source should only open on request');
  assert.equal(t._field('active'), 'ホーム');
  assert.deepEqual(t._turns(), []);
  if (samples) assert.ok(s.menu);
  else assert.equal(getText(display.ram, meta.d.hint), 'アプリ');
  await desktop.frame(['key', -2, '/source os/user.xang', false]);
  await desktop.frame(['key', 13, '', false]);
  assert.equal(s.source.name, 'os/user.xang');
  assert.match(s.source.text, /^# user/);
  await desktop.frame(['tap', 552, 92]);
  assert(!s.source);
  assert.equal(t._turns().length, 1);
  if (samples) assert.ok(s.menu);
  else assert.equal(getText(display.ram, meta.d.hint), 'アプリ');
}
const boot = await guest.boot({ command: 0, state: null, records });
const t = guest.t;
t.key(-2, '/source os/a_control.xang');
t.key(13);
assert.match(t._turns().at(-1)[1], /^# a_control/);

// /factory on an older disk can start from the task screen or an open sample.
// Keep the conversation and return home when that page is no longer available.
for (const page of [5, 4]) {
  const next = new Guest();
  const ram = Array.from(t.state);
  ram[128] = page;
  ram[197] = 71;
  const state = { ram, history: Array.from(t.history), jp: 1, question: '/factory' };
  await next.boot({ command: 3, state, records });
  assert.equal(next.t._field('active'), samples && page === 4 ? '電卓 · 71' : 'ホーム');
  assert.deepEqual(next.t._turns()[0], t._turns()[0]);
}

function local(input, status, page) {
  t.key(-2, input);
  t.key(13);
  assert.equal(t.pending, null, input);
  assert.equal(t._field('status'), status, input);
  assert.equal(t._field('page'), page, input);
}
for (const input of ['/tasks', '/create 2', '/complete 2']) {
  local(input, 'ERROR', 'home');
  assert.equal(t.state[129], 0);
}
if (samples) {
  local('/calc 80-12+3', 'OK', 'panel');
  assert.equal(t.state[197], 71);
  local('/monitor', 'OK', 'panel');
  assert.equal(t.state[136], 1);
  for (const [input, id] of [
    ['/lights', 1],
    ['/lines', 2],
    ['/move 3', 2],
    ['/rise', 3],
    ['/panel', 6],
  ]) {
    local(input, 'OK', 'panel');
    assert.equal(t.state[128], id);
    guest.display.render(guest.session);
  }
  local('/home', 'OK', 'home');
} else {
  for (const input of ['/calc 80-12+3', '/lights', '/lines', '/rise', '/monitor', '/panel']) {
    local(input, 'ERROR', 'home');
    assert.equal(t.state[197], 0);
  }
}
console.log(samples ? 'Calculator and games OK' : 'Development shell without sample apps OK');

// Deterministic model replies, fed through the same input port as the host.
// No production examples, test credentials or external requests are needed.
{
  const ui = new Guest(() => assert.fail('a completion cannot call the chat path'));
  const draft = ui.t;
  const key = (code, text = '', shift = false) => draft.key(code, text, shift);
  const choices = ['にちは', 'ばんは', 'な時は'];
  const offer = (tails = choices) => {
    const input = draft.request();
    assert.ok(input);
    draft.offer(input, tails);
  };
  const replace = (text, tails = choices) => {
    key(-2, text);
    if (tails) offer(tails);
  };
  const screen = ui.display.ram;
  const slots = meta.d.suggestions;
  const labels = () => Array.from({ length: screen[40] }, (_, i) => {
    const at = 2048 + 8 * i;
    return [screen[at + 1], getText(screen, screen[at]), screen[at + 6] === 4];
  });
  const modeTabs = () => labels().filter(([, label]) => label === 'AI変換' || label === 'IME')
    .sort(([x], [y]) => x - y).map(([, label, active]) => [label, active]);
  assert.equal(draft.ai, true);
  assert.deepEqual(draft.suggestions, []);
  assert.deepEqual(ui.paint().prediction, { base: '', initial: '' });
  offer(['こんにちは', '予定を確認', '説明して']);
  assert.equal(draft.suggestions.length, 3);
  const first = await ui.frame(['preedit', 'こ']);
  const latest = await ui.frame(['preedit', 'こん']);
  await ui.frame(['suggest', first.prediction, ['れは']]);
  assert.equal(screen[slots], 0);
  await ui.frame(['suggest', latest.prediction, choices]);
  assert.deepEqual(labels().slice(-4).map(([, text]) => text),
    [meta.d.preeditHint, 'こんにちは', 'こんばんは', 'こんな時は']);
  assert.deepEqual(choices.map((_, i) => getText(screen, slots + 2 + 11 * i)), choices);
  assert.deepEqual(ui.session.ime_keys, [0, 0, 0, 0, 0]);
  for (const event of [['wheel', -30], ['tap', 134, ui.session.input_rect[1] - 30]]) {
    await ui.frame(event);
    assert.equal(screen[slots], 3);
    assert.equal(getText(screen, meta.d.draft), 'こん');
    assert.equal(draft.draft, '');
    assert.equal(draft.pending, null);
    assert.deepEqual(draft.suggestions, []);
  }
  const y = ui.session.input_rect[1] - 80;
  assert.deepEqual(modeTabs(), [['AI変換', true], ['IME', false]]);
  assert.equal((await ui.frame(['tap', 208, y])).prediction, null);
  assert.equal(draft.ai, false);
  assert.deepEqual(modeTabs(), [['AI変換', false], ['IME', true]]);
  assert.equal(screen[slots], 0);
  assert.equal(getText(screen, meta.d.draft), 'こん');
  await ui.frame(['tap', 68, y]);
  assert.equal(screen[slots], 3);
  assert.deepEqual(draft.suggestions, []);
  await ui.frame(['key', -5, 'こん', false]);
  assert.deepEqual(draft.suggestions, choices);
  assert.equal(ui.session.ime_keys[1], 258);
  key(9);
  await ui.frame(['tap', 210, y]);
  assert.equal(draft.draft, 'こん');
  assert.deepEqual(draft.suggestions, []);
  assert.equal(draft.suggestion, 0);
  await ui.frame(['tap', 70, y]);
  assert.deepEqual(draft.suggestions, choices);
  for (const expected of [1, 2, 3, 1]) {
    key(9);
    assert.equal(draft.suggestion, expected);
    assert.equal(draft.draft, 'こん');
  }
  key(9, '', true);
  assert.equal(draft.suggestion, 3);
  key(27);
  assert.equal(draft.draft, 'こん');
  assert.deepEqual(draft.suggestions, []);
  assert.equal(ui.paint().prediction, null);
  replace('こん');
  key(9);
  key(13);
  assert.equal(draft.draft, 'こんにちは');
  assert.deepEqual(draft.span, [5, 5]);
  assert.equal(draft.pending, null);
  assert.deepEqual(draft.suggestions, []);
  offer(['、質問です', '。元気？', '！']);
  key(9);
  key(13);
  assert.equal(draft.draft, 'こんにちは、質問です');
  replace('こん');
  key(9);
  key(-5, 'ば');
  assert.equal(draft.suggestion, 0);
  key(13, '', true);
  assert.equal(draft.draft, 'こんば\n');
  for (const code of [1, 37]) {
    replace('こん');
    key(9);
    key(code);
    assert.deepEqual(draft.suggestions, []);
    assert.equal(draft.request(), null);
  }
  key(39);
  offer();
  key(8);
  assert.equal(draft.draft, 'こ');
  assert.deepEqual(draft.suggestions, []);
  for (const text of ['/こん', '  /こん', '　/こん', '／こん', '😀'.repeat(638) + 'こん']) {
    replace(text, null);
    assert.equal(draft.request(), null);
  }
  replace('前後', null);
  key(37);
  assert.equal(draft.request('こん'), null);
  replace('前', null);
  assert.equal(draft.request('😀'.repeat(638) + 'こん'), null);
  assert.equal(draft.request('/こん')?.base, '前/こん');
  replace('', null);
  assert.equal(draft.request('/こん'), null);
  offer([' /undo', '前の版に戻して', '今日の予定', '今日の予定', '改\n行']);
  assert.deepEqual(draft.suggestions, ['今日の予定']);
  replace('😀'.repeat(637) + 'こん', ['にちは', '！', '？']);
  assert.deepEqual(draft.suggestions, ['！', '？']);
  key(9);
  key(13);
  assert.equal([...draft.draft].length, 640);
  assert.equal(draft.request(), null);
  replace('😀'.repeat(635) + 'こん');
  key(9);
  key(13);
  assert.deepEqual(draft.span, [640, 640]);
  replace('前\nこん');
  key(9, '', true);
  draft.submit();
  assert.equal(draft.draft, '前\nこんな時は');
  assert.equal(draft.pending, null);
  replace('こん');
  key(-5, '文'.repeat(640));
  assert.ok(draft.error);
  key(114);
  key(114);
  assert.equal(draft.request(), null);
  key(9);
  assert.equal(draft.suggestion, 0);
  assert.equal(draft.draft, 'こん');

  // Only matching kana consume a pending consonant.
  key(-2);
  key(-1, 'p');
  assert.equal(draft.request().initial, 'p');
  offer(['について']);
  key(9);
  key(13);
  assert.equal(draft.draft, 'pについて');
  for (const raw of ['kon', 'konn', 'konnich']) {
    key(-2);
    for (const ch of raw) key(-1, ch);
    assert.equal(draft._edit.phase, 1);
    offer(raw === 'konnich' ? ['ちは'] : choices);
    key(9);
    key(13);
    assert.equal(draft.draft, 'こんにちは');
    assert.equal(draft._edit.phase, 0);
    assert.equal(draft.pending, null);
  }
  key(-2);
  for (const ch of 'konn') key(-1, ch);
  offer();
  key(9);
  key(114);
  assert.equal(draft._edit.phase, 1);
  assert.equal(draft.suggestion, 0);
  assert.equal(draft.request(), null);
  key(114);
  key(13);
  assert.deepEqual(draft.suggestions, choices);
  await ui.frame(['preedit', '仮']);
  assert.deepEqual(draft.suggestions, []);
  await ui.frame(['preedit', '']);
  assert.deepEqual(draft.suggestions, choices);
  for (const [i, x] of [134, 236, 337].entries()) {
    replace('こん');
    await ui.frame(['draw']);
    const y = ui.session.input_rect[1] - 30;
    await ui.frame(['tap', 184, y]);
    assert.equal(draft.draft, 'こん');
    await ui.frame(['tap', x, y]);
    assert.equal(draft.draft, 'こん' + choices[i]);
    assert.equal(draft.pending, null);
  }
  // An early Tab queues a choice. Neither a slow nor a failed reply may
  // turn the Enter intended to accept it into a submit.
  draft._session(1, draft.state, '朝', 'おはよう');
  replace('散歩', null);
  key(9);
  key(13);
  assert.equal(draft.pending, null);
  offer([]);
  key(13);
  assert.equal(draft.pending, null);
  key(9);
  offer(['日和', 'しよう']);
  assert.equal(draft.suggestion, 1);
  key(13);
  assert.equal(draft.draft, '散歩日和');
  assert.equal(draft.pending, null);
  const obsolete = draft.request();
  key(114);
  draft.offer(obsolete, ['です']);
  assert.deepEqual(draft.suggestions, []);
  key(114);
  key(27);
  draft.offer(obsolete, ['です']);
  assert.deepEqual(draft.suggestions, []);
  draft.event(5);
  assert.equal(draft.prediction, null);
}
console.log('LLM suggestions, Tab, cancel, literal insertion, touch and stale results OK');

// Render a pending turn on a disposable copy, including a full six-turn
// history. Only the final answer enters the next request.
{
  const followups = ['二重虹の仕組み', '家で作れる？', '何色に見える？'];
  const reply = { action: 'chat', text: '雨粒の中で光が曲がります。', next: followups };
  const query = 'なぜ虹が出るの？';
  let updates, frames, calls = 0;
  const ui = new Guest(async (packet) => {
    if (packet.op === 'infer') {
      calls++;
      assert.equal(packet.stream, true);
      assert.equal(JSON.parse(packet.prompt.trimEnd().split('\n').at(-1)).今回, query);
    } else {
      assert.equal(packet.op, 'frame');
      assert.ok(packet.pending);
      assert.deepEqual(ui.t._turns(), original);
      assert.equal(ui.t.draft, query);
      assert.equal(ui.t.pending.今回, query);
      frames.push(packet.image);
    }
    return updates.shift();
  });
  const draft = ui.t;
  for (let i = 0; i < 6; i++) draft._session(1, draft.state, '質問' + i, '返答' + i);
  const original = draft._turns();
  draft.key(-2, query);
  const runTurn = async (last) => {
    frames = [];
    updates = [{ partial: '雨粒' }, { partial: '雨粒の中で光が' }, last];
    draft.submit();
    const f = await ui.frame(['poll']);
    assert.equal(f.pending, false);
    assert.equal(updates.length, 0);
    assert.equal(new Set([...frames, f.image]).size, 3);
  };
  await runTurn({});
  assert.equal(draft.draft, query);
  assert.ok(draft.error);
  assert.deepEqual(draft._turns(), original);
  await runTurn({ answer: reply });
  assert.deepEqual(draft._turns(), [...original.slice(1), [query, reply.text]]);
  assert.equal(draft.draft, '');
  assert.deepEqual(draft.suggestions, followups);
  const ram = ui.display.ram;
  const labels = Array.from({ length: ram[40] }, (_, i) => getText(ram, ram[2048 + 8 * i]));
  assert.deepEqual(labels.slice(-4), [meta.d.followupHint, ...followups]);
  draft.key(114);
  assert.deepEqual(draft.suggestions, []);
  draft.key(114);
  assert.deepEqual(draft.suggestions, followups);
  draft.key(-5, 'こん');
  draft.offer(draft.request(), ['にちは', 'ばんは', 'な時は']);
  assert.deepEqual(draft.suggestions, ['にちは', 'ばんは', 'な時は']);
  draft.key(-2, '');
  assert.deepEqual(draft.suggestions, followups);
  draft.key(9);
  draft.key(13);
  assert.equal(draft.pending, null);
  assert.equal(draft.draft, followups[0]);
  draft.key(-2, '');
  const f = await ui.frame(['draw']);
  await ui.frame(['tap', 236, f.rect[1] - 28]);
  assert.equal(draft.draft, followups[1]);
  assert.equal(draft.pending, null);
  assert.equal(calls, 2);
  draft.submit();
  assert.deepEqual(draft.pending.履歴.at(-1), [query, reply.text]);
  draft.answer({ action: 'chat', text: '回答' }, ['前の版に戻して', '続きは？', ' /undo']);
  assert.equal(draft.suggestions[0], '続きは？');
  assert.deepEqual(draft.suggestions, ['続きは？']);
  assert.ok(!draft.suggestions.some((x) => x.includes('/undo') || x.includes('前の版')));
  draft.event(5);
  assert.equal(draft.followups, null);
}
console.log('Preview rollback, six-turn history and next-question selection OK');

// Positions count code points, including across a supplementary character.
function checkDraft(text, position) {
  assert.equal(t.draft, text);
  assert.deepEqual(t.span, [position, position]);
}

// The host IME previews text at the insertion point without editing the draft.
function checkPreview(expected) {
  const before = t.draft;
  guest.display.render(guest.session, '仮');
  assert.equal(getText(guest.display.ram, meta.d.draft), expected);
  assert.equal(t.draft, before);
}
t.key(-2, '一😀二');
t.key(37);
checkDraft('一😀二', 2);
checkPreview('一😀仮二');
t.key(37);
checkDraft('一😀二', 1);
t.key(39);
checkDraft('一😀二', 2);
t.key(-5, '中');
checkDraft('一😀中二', 3);
t.key(8);
checkDraft('一😀二', 2);
checkPreview('一😀仮二');
t.key(37);
t.key(46);
checkDraft('一二', 1);
t.key(13, '', true);
checkDraft('一\n二', 2);

// Collapse a full selection to either end, then stop at the boundary.
t.key(1);
t.key(37);
checkDraft('一\n二', 0);
t.key(37);
checkDraft('一\n二', 0);
t.key(1);
t.key(39);
checkDraft('一\n二', 3);
t.key(39);
checkDraft('一\n二', 3);

// A full line wraps before the next glyph. A newline starts a new row.
t.key(-2, 'a'.repeat(33) + 'x');
t.key(37);
guest.display.render(guest.session);
assert.deepEqual([...guest.display.ram.slice(108, 110)], [0, 24]);
t.key(-2, 'a\nb');
t.key(37);
guest.display.render(guest.session);
assert.deepEqual([...guest.display.ram.slice(108, 110)], [0, 24]);

const prefix = 'あ'.repeat(638);
t.key(-2, prefix + '末');
t.key(37);
t.key(-5, '😀');
checkDraft(prefix + '😀末', 639);
t.key(-5, '超');
checkDraft(prefix + '😀末', 639);

// A cheaper split into に and ホン used to limit candidate cycling to に.
for (const raw of ['nihon', 'nihonn']) {
  t.key(-2, '前後');
  t.key(37);
  for (const ch of raw) t.key(-1, ch);
  const tapIme = async (x) => {
    const { rect } = await guest.frame(['draw']);
    await guest.frame(['tap', x, rect[1] - 30]);
  };
  await tapIme(132); // 変換
  assert.equal(t.draft, '前日本後');
  assert.deepEqual(t.span, [1, 3]);
  await tapIme(39); // 短く
  checkReading(0, 2, 3);
  await tapIme(39);
  checkReading(0, 1, 3);
  await tapIme(39); // disabled
  await tapIme(65); // gap
  checkReading(0, 1, 3);
  await tapIme(218); // 文節
  assert.equal(t._edit.focus, 1);
  t.key(37);
  await tapIme(91); // 長く
  await tapIme(91);
  checkReading(0, 3, 3);
  checkClause('前日本後', 1, 3);
  await tapIme(151); // 次候補
  await tapIme(91); // disabled at the end, keep the chosen candidate
  checkClause('前にほん後', 1, 4);
  await tapIme(151);
  await tapIme(284); // 確定
  assert.equal(t.pending, null);
  checkDraft('前日本後', 3);
}

// Shift+arrows work before Space, including a pending final n. Check
// the reading itself because the two candidates can be equally wide.
for (const raw of ['nihon', 'nihonn']) {
  t.key(-2, '前後');
  t.key(37);
  for (const ch of raw) t.key(-1, ch);
  t.key(37, '', true);
  checkReading(0, 2, 3);
  guest.display.render(guest.session);
  assert.equal(getText(guest.display.ram, 672), '【にほ】ん');
  t.key(39, '', true);
  checkClause('前日本後', 1, 3);
  guest.display.render(guest.session);
  assert.equal(getText(guest.display.ram, 672), '【にほん】');
  t.key(13);
  assert.equal(t.pending, null);
  checkDraft('前日本後', 3);
}
t.key(-2, '');
for (const ch of 'dentakudentaku') t.key(-1, ch);
t.key(39, '', true);
checkReading(0, 5, 8);
t.key(27);
assert.equal(t.draft, 'でんたくでんたく');

// A host IME commit or paste stays literal until an immediate shortcut.
t.key(-2, '前後');
t.key(37);
t.key(-5, 'にほん');
checkDraft('前にほん後', 4);
t.key(37, '', true);
checkReading(0, 2, 3);
t.key(27);
checkDraft('前にほん後', 4);
assert.equal(t._edit.phase, 0);
for (const [base, text] of [['', '日本'], ['', 'かなA'], ['/test ', 'にほん']]) {
  t.key(-2, base);
  t.key(-5, text);
  t.key(37, '', true);
  checkDraft(base + text, base.length + text.length - 1);
}
t.key(-2, '');
t.key(-5, 'にほん');
t.key(37);
t.key(37, '', true);
checkDraft('にほん', 1);

// During conversion the arrows move between clauses within the draft.
t.key(-2, '前後');
t.key(37);
for (const ch of 'dentakudentaku') t.key(-1, ch);
assert.equal(t.draft, '前でんたくでんたく後');
t.key(32);
assert.equal(t.draft, '前電卓電卓後');
assert.deepEqual(t.span, [1, 3]);
checkPreview('前電卓電卓仮後');
function checkClause(text, start, end) {
  assert.equal(t.error, '');
  assert.equal(t.draft, text);
  assert.deepEqual(t.span, [start, end]);
}
function checkReading(start, end, length) {
  assert.equal(t.error, '');
  assert.deepEqual([...t._edit.boundaries.slice(0, 3)], [start, end, length]);
}

// Resizing the first clause also converts the remaining reading afresh.
t.key(39);
assert.deepEqual(t.span, [3, 5]);
t.key(32);
checkClause('前電卓でんたく後', 3, 7);
t.key(37);
assert.deepEqual(t.span, [1, 3]);
t.key(37, '', true);
// IPADIC can have entries for でんた and く. Check the reading independently
// of their spellings, and that the old second choice has been reset.
checkReading(0, 3, 8);
assert.ok(t.draft.endsWith('電卓後'));
t.key(39);
checkReading(3, 4, 8);
t.key(37, '', true); // く is already one kana.
checkReading(3, 4, 8);
t.key(9, '', true); // Shift+Tab
checkReading(0, 3, 8);
t.key(39, '', true);
checkClause('前電卓電卓後', 1, 3);

// Keep the first clause's alternate candidate while resizing the last.
t.key(32);
t.key(39);
checkClause('前でんたく電卓後', 5, 7);
t.key(39, '', true); // The suffix 後 is outside the reading.
checkClause('前でんたく電卓後', 5, 7);
t.key(37, '', true);
checkReading(4, 7, 8);
assert.ok(t.draft.startsWith('前でんたく'));
t.key(39, '', true);
checkClause('前でんたく電卓後', 5, 7);
t.key(27);
assert.equal(t.draft, '前でんたくでんたく後');
t.key(32);
checkClause('前電卓電卓後', 1, 3);
t.key(13);
assert.equal(t.pending, null);
checkDraft('前電卓電卓後', 5);
t.key(13);
assert.equal(t.pending.今回, '前電卓電卓後');

const turns = [], requestsForEdit = [];
const code = name => read(name + '.xang').toString('ascii');
const customCommand = [
  'load r0 32', 'eq r0 4 match', 'ok', ':match',
  ...Array.from('自己診断', (c, i) =>
    'load r0 ' + (33 + i) + '\neq r0 ' + c.codePointAt(0) + ' next' + i + '\nok\n:next' + i),
  'store 25 4', 'ok', '',
].join('\n');
const edits = [
  'os/a_control.xang', code('a_control').replace('set r1 5', 'set r1 4'),
  'os/user.xang', customCommand,
  'os/boot.xang', 'invalid instruction\n', 'fail\n', ':loop\ngoto loop\n',
];
const model = async (prompt, mode) => {
  if (mode !== 'text') return { action: 'rewrite', text: '試行上限を更新', next: [] };
  requestsForEdit.push(prompt);
  assert.doesNotMatch(prompt, /codex|muse|claude/i);
  const remaining = /残り試行回数 (\d+)/.exec(prompt);
  if (remaining) turns.push(Number(remaining[1]));
  if (!edits.length) throw Error('unexpected inference');
  return edits.shift();
};
const versions = fs.mkdtempSync(path.resolve(tree, '../versions-'));
const room = new MachineRoom({ versions, device, image, model });
let token = '';
async function frame(event, revision) {
  const f = await room.frame({ token, event, revision });
  token = f.token;
  assert(f.image.length > 1024);
  return f;
}
async function command(query, pending) {
  await frame(['key', -2, query, false]);
  let result = await frame(['key', 13, '', false]);
  assert.equal(result.pending, pending, query);
  if (pending) result = await frame(['poll']);
  assert.equal(result.pending, false);
  return result.revision;
}
try {
  // The desktop has one terminal. A resize only changes its display ports.
  const wide = await frame(['draw', true]);
  assert.equal(wide.image.readUInt32BE(16), 960);
  assert.equal(wide.rect[0], 56);
  assert.equal((await frame(['tap', 410, wide.rect[1] - 80])).switchProvider, true);
  assert.equal((await frame(['tap', 480, 328])).switchProvider, false);
  if (samples) {
    await frame(['tap', 720, 393]); // launcher -> LINES
    await frame(['tap', 720, 390]); // center
    await command('/source os/d_scene.xang', false);
    const code = await frame(['poll']);
    const scrolled = await frame(['wheel', -240, 'right']);
    assert(!code.image.equals(scrolled.image));
    await frame(['tap', 552, 92]); // close source without leaving the game
  }
  const narrow = await frame(['poll', false]);
  assert.equal(narrow.image.readUInt32BE(16), 400);
  assert.equal(narrow.rect[0], 16);
  await assert.rejects(frame(['tap', 720, 390]), /input/);
  const restored = await frame(['poll', true]);
  assert.equal(restored.image.readUInt32BE(16), 960);
  if (samples) {
    const result = await frame(['tap', 635, 310]); // top left
    assert.equal(result.state.app, 'lines');
    assert.deepEqual(result.state.board, [2, 0, 0, 0, 1, 0, 0, 0, 0]);
  }
  await room.discard(token);
  token = '';
  console.log('Desktop model selector, source, game and resize OK');

  const f = await frame(['draw']);
  assert.equal(f.image.toString('base64'), boot.image);
  assert.equal(await command(samples ? '/calc 80-12+3' : '/version', false), 'factory');
  // Installing or undoing an edit must not enable draft inference in IME mode.
  assert.equal((await frame(['key', 114, '', false])).suggest, false);
  const first = await command('/rewrite 編集試行の上限を4回に', true);
  assert.notEqual(first, 'factory');
  assert.equal((await frame(['draw'])).suggest, false);
  assert.equal((await frame(['key', 114, '', false])).suggest, true);
  const second = await command('/rewrite 自己診断を追加', true);
  assert.notEqual(second, first);
  assert.notEqual(second, 'factory');
  assert.equal((await frame(['draw'])).suggest, true);
  assert.deepEqual(turns, [5, 4]);
  token = '';
  assert.equal((await frame(['draw'], second)).revision, second);
  assert.equal(await command('自己診断', false), second);
  const running = room.sessions.get(token).guest;
  assert.equal(await command('/rewrite 起動失敗を検査', true), second);
  assert.equal(room.sessions.get(token).guest, running);
  assert.equal(await command('自己診断', false), second);
  assert.deepEqual(turns, [5, 4, 4, 3, 2, 1]);
  const failures = requestsForEdit.slice(-4);
  assert.match(failures[1], /前回のエラー xang line/);
  assert.match(failures[2], /前回のエラー 起動失敗/);
  for (const prompt of failures) assert.ok(prompt.endsWith('現在のソース\n' + code('boot')));
  assert.deepEqual(fs.readdirSync(versions).sort(), [first, second].sort());
  assert.equal((await frame(['key', 114, '', false])).suggest, false);
  assert.equal(await command('/undo', true), first);
  assert.equal((await frame(['draw'])).suggest, false);
  assert.equal(await command('/factory', true), 'factory');
  assert.equal((await frame(['draw'])).suggest, false);
  assert.equal((await frame(['key', 114, '', false])).suggest, true);
  assert.equal(await command('/undo', true), 'factory');
  assert.equal(edits.length, 0);
  console.log('Editor rewrite, reboot, custom command, failed boots, undo and factory OK');

  // Exercise every attempt after reboot, including the former host-side ceiling.
  const at = rev => fs.readFileSync(path.join(room.store.image(rev).tree, 'os/a_control.xang'), 'ascii');
  for (const limit of [4, 6]) {
    const updated = code('a_control').replace('set r1 5', 'set r1 ' + limit);
    edits.push('os/a_control.xang', updated);
    const revision = await command('自己編集を' + limit + '回までに変更', true);
    assert.equal(at(revision), updated);
    token = '';
    assert.equal((await frame(['draw'], revision)).revision, revision);
    turns.length = 0;
    edits.push('os/user.xang', ...Array(limit - 1).fill('wrong\n'), customCommand);
    const changed = await command('/rewrite コマンド追加', true);
    assert.notEqual(changed, revision);
    assert.equal(await command('自己診断', false), changed);
    assert.equal(await command('/undo', true), revision);
    assert.equal(at(revision), updated);
    assert.deepEqual(turns, Array.from({length: limit}, (_, i) => limit - i));
    assert.equal(await command('/undo', true), 'factory');
    assert.equal(at('factory'), code('a_control'));
  }
  // A user program runs before built-in commands. Reject it before it
  // can strand the session, even after several failed boots.
  const beforeFailure = room.sessions.get(token).guest;
  edits.push('os/user.xang', ...Array(5).fill('fail\n'));
  assert.equal(await command('/rewrite 入力を変更', true), 'factory');
  assert.equal(room.sessions.get(token).guest, beforeFailure);
  assert.equal(await command('/version', false), 'factory');
  assert.equal(await command('/undo', true), 'factory');
  assert.equal(edits.length, 0);
  // Simulate incomplete model delivery and a hostile filename selection.
  for (const bad of [['os/user.xang'], ['../os/user.xang'], ['os/a_control.xang', null]]) {
    edits.push(...bad);
    assert.equal(await command('/rewrite 変更', true), 'factory');
    assert.equal(await command('/version', false), 'factory');
  }
  assert.equal(edits.length, 0);
  // A good boot can still leave normal typing broken. The viewer must be
  // able to open factory directly, without sending a key to the broken OS.
  const broken = code('t_edit').replace('eq r0 -5 literal', 'eq r0 -5 disabled') +
    '\n:disabled\nok\n';
  edits.push('os/t_edit.xang', broken);
  const disabled = await command('/rewrite 文字入力の変更', true);
  assert.notEqual(disabled, 'factory');
  await frame(['key', -5, 'hello', false]);
  assert.equal((await frame(['key', 13, '', false])).pending, false);
  token = '';
  assert.equal((await frame(['draw'])).revision, 'factory');
  edits.push('os/a_control.xang', code('a_control').replace('set r1 5', 'set r1 6'));
  assert.notEqual(await command('/rewrite 試行回数変更', true), 'factory');
  assert.equal(await command('/factory', true), 'factory');
  console.log('Four/six attempts, incomplete generation and recovery without keyboard OK');

  // Standard and sample shells both have dormant app slots. A failed boot
  // cannot replace it, or reset the running app's private state.
  const app = 'os/app.xang';
  const game = [
    'load r0 24', 'eq r0 1 tap', 'eq r0 2 tick',
    'store 28 1052704', 'store 30 1', 'store 31 1',
    'store 256 80', 'store 257 80', 'store 258 30', 'store 259 30', 'store 260 6485454', 'ok',
    ':tap', 'load r1 29', 'store 29 1+r1', 'ok',
    ':tick', 'load r1 257', 'store 257 10+r1', 'ok', '',
  ].join('\n');
  await assert.rejects(frame(['tick']), /input/);
  edits.push(app, game);
  const playing = await command('タップで遊べるゲームを作って', true);
  assert.notEqual(playing, 'factory');
  assert.ok(requestsForEdit.at(-2).split('\n').includes(app));
  assert.match(requestsForEdit.at(-1), /320×320/);
  assert.ok(requestsForEdit.at(-1).endsWith(code('app')));
  const initial = await frame(['draw']);
  assert.deepEqual(initial.state, { app: 'custom', score: 0 });
  assert.equal(initial.tick, true);
  assert.notDeepEqual((await frame(['tick'])).image, initial.image);
  assert.equal((await frame(['tap', 140, 160])).state.score, 1);
  await frame(['poll', true]);
  assert.equal((await frame(['tap', 720, 158])).state.score, 2);
  assert.equal((await frame(['tap', 550, 92])).tick, false);
  assert.equal(await command('/app', false), playing);
  assert.equal((await frame(['draw', true])).state.score, 2);
  assert.equal(await command('/source os/app.xang', false), playing);
  assert.equal((await frame(['draw', true])).tick, false);
  assert.equal((await frame(['tap', 550, 92])).tick, true);
  edits.push(app, ...Array(5).fill(':loop\ngoto loop\n'));
  assert.equal(await command('/rewrite 動きを変えて', true), playing);
  assert.equal((await frame(['draw'])).state.score, 2);
  edits.push(app, game.replace('store 29 1+r1', 'store 29 2+r1'));
  const faster = await command('/rewrite 1回で2点にして', true);
  assert.notEqual(faster, playing);
  assert.match(requestsForEdit.at(-2), /現在の画面は自作アプリ os\/app\.xang/);
  assert.ok(requestsForEdit.at(-1).endsWith(game));
  await room.discard(token);
  token = '';
  assert.equal((await frame(['draw'], faster)).revision, faster);
  assert.equal((await frame(['tap', 140, 160])).state.score, 2);
  const buttons = [
    '# Two buttons', 'store 31 0', 'store 40 20', 'store 41 80', 'store 42 120',
    'store 43 160', 'store 44 3381759', 'call 1', 'load r0 45',
    'store 40 180', 'store 44 16749312', 'call 1', 'load r1 45',
    'load r2 29', 'store 29 r2+r0-r1', 'ok', '',
  ].join('\n');
  const app2 = 'os/app2.xang';
  // Reject invisible controls, an unknown device and a tap-only failure.
  edits.push(app2, buttons.replace(/store 44 \d+/g, 'store 44 0'),
    'call 99\nok\n', 'load r0 24\neq r0 1 check\n' + buttons.replace('41 80', '41 10').replace('43 160', '43 80') +
      ':check\nload r0 26\neq r0 50 broken\nok\n:broken\nfail\n', buttons);
  const both = await command('別のアプリを作って', true);
  assert.notEqual(both, faster);
  assert.notEqual(both, 'factory');
  const activeGuest = room.sessions.get(token).guest;
  const fileIn = name => fs.readFileSync(path.join(room.store.image(both).tree, name), 'ascii');
  assert.equal(fileIn(app), game.replace('store 29 1+r1', 'store 29 2+r1'));
  assert.equal(fileIn(app2), buttons);
  assert.equal((await frame(['tap', 120, 224])).state.score, 1);
  assert.equal((await frame(['tap', 280, 224])).state.score, 0);
  assert.equal((await frame(['tap', 280, 224])).state.score, -1);
  assert.equal(await command('/apps', false), both);
  assert.equal(await command('/app 1', false), both);
  assert.equal((await frame(['tap', 140, 160])).state.score, 2);
  await command('/app 2', false);
  assert.equal((await frame(['draw'])).state.score, -1);
  await command('/app 1', false);
  assert.equal((await frame(['draw'])).state.score, 2);
  assert.equal(room.sessions.get(token).guest, activeGuest);
  // A hidden app and a non-adjacent empty slot cannot be chosen for a write.
  for (const invalid of [app2, 'os/app4.xang']) {
    edits.push(invalid);
    assert.equal(await command('/rewrite このアプリを変更', true), both);
  }
  assert.equal((await frame(['draw'])).state.score, 2);
  await room.discard(token);
  token = '';
  assert.equal((await frame(['draw'], both)).tick, false);
  assert.equal((await frame(['tap', 120, 224])).state.score, 1);
  assert.equal(await command('/undo', true), faster);
  assert.equal((await frame(['draw'])).tick, true);
  assert.equal(await command('/undo', true), playing);
  assert.equal((await frame(['tap', 140, 160])).state.score, 1);
  assert.equal(await command('/factory', true), 'factory');
  assert.equal((await frame(['draw'])).tick, false);
  assert.equal(edits.length, 0);
  console.log('App selection, timer, taps, failed boot, re-edit, reload and undo OK');

  // One model call can yield several polls. Gate completion on the browser
  // receiving a partial so this test never depends on machine speed.
  let finish, streams = 0;
  room.model = async (_prompt, _schema, update) => {
    streams++;
    update(' ');
    update('桜の');
    return new Promise((resolve) => { finish = resolve; });
  };
  await frame(['key', -2, '桜の色は？', false]);
  assert.ok((await frame(['key', 13, '', false])).pending);
  const partial = await frame(['poll']);
  assert.ok(partial.pending);
  await assert.rejects(frame(['key', -5, '追記', false]), /invalid event/);
  assert.equal(room.active.has('codex'), true);
  const localStart = await room.frame({ token: '', provider: 'muse', event: ['draw'] });
  assert.equal(localStart.suggest, true);
  const local = localStart.token;
  const museFrame = (...event) => room.frame({ token: local, event });
  await assert.rejects(room.frame({ token: local, provider: 'codex', event: ['poll'] }), /provider/);
  const calls = [];
  room.suggest = async (provider, input, signal, conversation) => {
    calls.push({ provider, input, signal, conversation });
    if (input.base === 'こ') return new Promise(resolve => {
      signal.addEventListener('abort', () => resolve(['れは']), { once: true });
    });
    if (input.base === 'こん') return ['にちは', 'ばんは'];
    throw Error('model unavailable');
  };
  await museFrame('key', -5, 'こ', false);
  assert.equal(calls.length, 0);
  assert.ok((await museFrame('suggest')).refresh);
  assert.ok((await museFrame('suggest')).refresh);
  assert.equal(calls.length, 1);
  await museFrame('key', -5, 'ん', false);
  assert.ok(calls[0].signal.aborted);
  assert.ok((await museFrame('suggest')).refresh);
  await Promise.all(room.jobs);
  const choices = await museFrame('suggest');
  assert.ok(choices.image);
  assert.equal(choices.suggest, false);
  await museFrame('key', 9, '', false);
  assert.equal((await museFrame('key', 13, '', false)).pending, false);
  assert.ok((await museFrame('suggest')).refresh);
  await Promise.all(room.jobs);
  assert.equal((await museFrame('suggest')).suggest, false);
  assert.deepEqual(calls.map(c => [c.provider, c.input.base]),
    [['muse', 'こ'], ['muse', 'こん'], ['muse', 'こんにちは']]);
  let replies = 0;
  room.localModel = async (prompt) => {
    replies++;
    assert.match(prompt, /こんにちは/);
    return { action: 'chat', text: 'こんにちは！', next: ['何ができる？'] };
  };
  assert.ok((await museFrame('key', 13, '', false)).pending);
  assert.equal((await museFrame('poll')).pending, false);
  assert.equal(replies, 1);
  assert.equal(room.active.has('codex'), true);
  assert.equal(room.active.has('muse'), false);
  room.localModel = async () => { throw Error('offline'); };
  assert.deepEqual(await room.infer({ prompt: 'test', schema: {} }, undefined, 'muse'), {});
  finish({ action: 'chat', text: '桜の花は淡い桃色です。', next: ['白い品種は？'] });
  const final = await frame(['poll']);
  assert.equal(final.pending, false);
  assert.notDeepEqual(partial.image, final.image);
  assert.equal(room.active.has('codex'), false);
  assert.equal(streams, 1);
  console.log('Partial frame, input exclusion and single model call OK');

  await frame(['key', -5, '猫', false]);
  assert.ok((await room.frame({ token, event: ['suggest'] })).refresh);
  await Promise.all(room.jobs);
  assert.equal((await frame(['suggest'])).suggest, false);
  assert.equal(calls.length, 4);
  assert.equal(calls[3].provider, 'codex');
  room.model = async () => { throw Error('offline'); };
  room.localModel = async () => { replies++; };
  assert.deepEqual(await room.infer({ prompt: 'test', schema: {} }, undefined, 'codex'), {});
  assert.equal(replies, 1);
  console.log('Independent providers, stale completion cancellation and failure isolation OK');

  await assert.rejects(room.frame({ token: '', provider: 'other', event: ['draw'] }), /provider/);
  await assert.rejects(room.frame({ token: '', provider: 'muse-cloud', revision: 'bad', event: ['draw'] }), /revision/);
  const { chat } = await import(new URL('server/structured.mjs', lib));
  const theme = 'os/d_theme.xang';
  const background = token => Number(fs.readFileSync(
    path.join(room.sessions.get(token).disk.tree, theme), 'ascii'
  ).match(/^store 88 (\d+)$/m)[1]);
  const routes = [], unexpected = [];
  room.localModel = room.model = async () => { unexpected.push('local Muse or Codex'); };
  room.claudeModel = async (prompt, schema, notify, signal, search) => {
    routes.push(['claude', JSON.parse(prompt.split('\n').at(-1)).今回, search]);
    return { action: 'chat', text: 'はい', next: ['もう一度？'] };
  };
  room.cloudModel = async (prompt, schema, notify, signal, conversation) => {
    routes.push({ prompt, schema, notify, signal, conversation });
    if (schema === 'text') return prompt.includes('現在のソース')
      ? code('d_theme').replace('store 88 1052704', 'store 88 0') : theme;
    const input = JSON.parse(prompt.split('\n').at(-1));
    return input.今回 === '画面クロにして'
      ? { action: 'rewrite', text: '画面の背景を黒にする', next: [] }
      : { action: 'chat', text: 'こんにちは', next: [] };
  };
  // Check outside the mocks since inference failures are caught by the host.
  function checkCloud(conversation, question, history = []) {
    const call = routes.shift();
    assert.equal(call.conversation, conversation);
    assert.ok(call.signal instanceof AbortSignal);
    if (question === undefined) {
      assert.equal(call.schema, 'text');
      assert.equal(call.notify, undefined);
      return;
    }
    assert.deepEqual(call.schema, chat);
    assert.equal(typeof call.notify, 'function');
    assert.match(call.prompt, /^あなたは xangiOS/);
    assert.deepEqual(JSON.parse(call.prompt.split('\n').at(-1)),
      { 履歴: history, 画面: 'ホーム', 今回: question });
  }
  let previous;
  const count = calls.length;
  for (const provider of ['claude', 'muse-cloud', 'muse-cloud']) {
    const start = await room.frame({ token: '', provider, event: ['draw'] });
    const send = (...event) => room.frame({ token: start.token, event });
    const bot = provider === 'muse-cloud';
    const { conversation } = room.sessions.get(start.token);
    assert.equal(start.suggest, !bot);
    if (bot) {
      assert.ok(conversation && typeof conversation === 'object');
      assert.notEqual(conversation, previous);
      previous = conversation;
      assert.equal((await send('suggest')).refresh, false);
      assert.equal((await send('key', -5, 'こん', false)).suggest, true);
      assert.equal((await send('key', 114, '', false)).suggest, false);
      assert.equal((await send('suggest')).refresh, false);
      assert.equal((await send('key', 114, '', false)).suggest, true);
      const before = calls.length;
      assert.ok((await send('suggest')).refresh);
      await Promise.all(room.jobs);
      assert.equal(calls.length, before + 1);
      const call = calls[before];
      assert.equal(call.provider, 'muse-cloud');
      assert.equal(call.input.base, 'こん');
      assert.ok(call.signal instanceof AbortSignal);
      assert.equal(call.conversation, conversation);
      assert.equal((await send('suggest')).suggest, false);
      await send('key', 9, '', false);
      assert.equal((await send('key', 13, '', false)).pending, false);
      assert.deepEqual(routes, []);
    }
    const history = [];
    for (const prompt of ['こんにちは', '続きは？']) {
      if (!bot || history.length) await send('key', -2, prompt, false);
      assert.ok((await send('key', 13, '', false)).pending);
      assert.equal((await send('poll')).pending, false);
      if (bot) checkCloud(conversation, prompt, history);
      else assert.deepEqual(routes.shift(), ['claude', prompt, false]);
      assert.deepEqual(routes, []);
      history.push([prompt, bot ? 'こんにちは' : 'はい']);
    }
    if (bot) {
      await send('tap', 330, 22);
      assert.notEqual(room.sessions.get(start.token).conversation, conversation);
    }
    await room.discard(start.token);
  }
  assert.equal(calls.length, count + 2);
  // Both natural language and explicit edits use the tab's cloud model.
  const openCloud = revision => room.frame({ token: '', provider: 'muse-cloud', revision, event: ['draw'] });
  await assert.rejects(openCloud(second), /revision/);
  for (const query of ['画面クロにして', '/rewrite 画面を黒にして']) {
    const start = await openCloud('factory');
    const submit = async (token, text) => {
      await room.frame({ token, event: ['key', -2, text, false] });
      assert.ok((await room.frame({ token, event: ['key', 13, '', false] })).pending);
      const result = await room.frame({ token, event: ['poll'] });
      assert.equal(result.pending, false);
      return result.revision;
    };
    assert.equal(background(start.token), 1052704);
    const { conversation } = room.sessions.get(start.token);
    assert.ok(conversation);
    const revision = await submit(start.token, query);
    assert.notEqual(revision, 'factory');
    assert.equal(background(start.token), 0);
    if (!query.startsWith('/')) checkCloud(conversation, query);
    checkCloud(conversation); // selection
    checkCloud(conversation); // complete source
    assert.deepEqual(routes, []);
    await room.discard(start.token);
    const restored = await openCloud(revision);
    assert.equal(restored.revision, revision);
    // A theme is now executable code. A restored disk needs fresh consent.
    assert.equal(restored.confirmDisk, true);
    await room.frame({ token: restored.token, event: ['confirm', revision, true] });
    assert.equal(background(restored.token), 0);
    const message = '今何時？';
    assert.equal(await submit(restored.token, message), revision);
    const restoredChat = room.sessions.get(restored.token).conversation;
    assert.ok(restoredChat);
    assert.notEqual(restoredChat, conversation);
    checkCloud(restoredChat, message);
    assert.deepEqual(routes, []);
    assert.equal(await submit(restored.token, '/undo'), 'factory');
    assert.equal(background(restored.token), 1052704);
    assert.deepEqual(routes, []);
    await room.discard(restored.token);
  }
  // A modified program may construct messages of its own. Consent belongs
  // to the host tab and revision, and must not survive reopening a disk.
  const custom = room.store.stage(room.store.image('factory'), {
    'os/user.xang': Buffer.from(customCommand).toString('base64'),
  }, '自己診断', 'muse-cloud');
  fs.writeFileSync(path.join(custom.dir, 'ready'), '');
  for (const allow of [true, false]) {
    const opened = await openCloud(custom.name);
    const send = (...event) => room.frame({ token: opened.token, event });
    assert.equal(opened.confirmDisk, true);
    assert.equal(opened.suggest, false);
    await assert.rejects(send('confirm', 'wrong', true), /invalid event/);
    await send('confirm', custom.name, allow);
    await assert.rejects(send('confirm', custom.name, !allow), /invalid event/);
    assert.equal((await send('key', -2, 'こんにちは', false)).suggest, allow);
    // Switching to IME and back cannot override the disk consent decision.
    assert.equal((await send('key', 114, '', false)).suggest, false);
    assert.equal((await send('key', 114, '', false)).suggest, allow);
    assert.ok((await send('key', 13, '', false)).pending);
    assert.equal((await send('poll')).pending, false);
    if (allow) checkCloud(room.sessions.get(opened.token).conversation, 'こんにちは');
    assert.deepEqual(routes, []);
    await room.discard(opened.token);
  }
  assert.deepEqual(unexpected, []);
  console.log('Claude and muse.ai routing, tab isolation, palette restore and undo OK');

  // A boot-time opt-out survives polling. It cannot be overridden by
  // guest data or affect the default terminal.
  await assert.rejects(room.frame({ token: '', search: 'on', event: ['draw'] }), /search/);
  const quiet = (await room.frame({ token: '', search: 'off', event: ['draw'] })).token;
  await assert.rejects(room.frame({ token: quiet, search: 'on', event: ['poll'] }), /search/);
  const modes = [];
  room.model = async (_prompt, _schema, _update, _signal, allowSearch) => {
    modes.push(allowSearch);
    return { action: 'chat', text: '確認しました', next: [] };
  };
  for (const id of [quiet, token]) {
    const send = (...event) => room.frame({ token: id, event });
    await send('key', -2, '天気は？', false);
    assert.ok((await send('key', 13, '', false)).pending);
    assert.equal((await send('poll')).pending, false);
  }
  assert.deepEqual(modes, [false, true]);
  console.log('Web search opt-out is isolated per terminal OK');

  // Host budgets apply even if an edited guest ignores its own retry policy.
  const tab = room.sessions.get(token);
  const machine = tab.guest;
  try {
    let calls = 0,
      attempts = 0;
    room.model = async () => ++calls;
    tab.guest = {
      exchange: async (input) =>
        Array.isArray(input) || Object.hasOwn(input, 'answer')
          ? { op: 'infer', prompt: 'test', schema: {} }
          : boot,
    };
    await assert.rejects(tab.event(['poll']), /invalid event/);
    assert.equal(calls, 0);
    tab.pending = true;
    await tab.event(['poll']);
    assert.equal(calls, 11);
    tab.guest.exchange = async (input) => {
      if (!Array.isArray(input)) {
        if (input.rejected === '変更回数の上限です。') return boot;
        attempts++;
      }
      return { op: 'install', files: {}, summary: '' };
    };
    await tab.event(['poll']);
    assert.equal(attempts, 2);
    const encoded = Buffer.from('ok').toString('base64');
    for (const files of [
      { 'os/user.xang': Buffer.from('fail').toString('base64') },
      { 'os/boot.xang': encoded },
      { 'os/user.xang': encoded, 'os/boot.xang': encoded },
    ]) {
      const responses = ['os/user.xang', 'ok'];
      room.model = async () => responses.shift();
      tab.guest.exchange = async () => responses.length
        ? { op: 'infer', schema: 'text', prompt: 'source' }
        : { op: 'install', summary: '変更', files };
      await assert.rejects(tab.event(['poll']), /invalid source proposal/);
    }
    assert.equal(tab.disk.name, 'factory');
  } finally {
    tab.guest = machine;
  }
  console.log('Host polling and per-request budgets OK');
} finally {
  await room.close();
  fs.rmSync(versions, { recursive: true, force: true });
}
