// node tests/native_editor.mjs [built-tree] — no broker or external model.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { checkConflicts, original, readPage } from '../tools/host/shell/guest/source.mjs';
import { answer, compose, readLimit } from '../tools/host/shell/guest/editor_wire.mjs';

const root = fs.mkdtempSync(join(tmpdir(), 'native-editor-'));
const page = (...args) => readPage(root, ...args);
try {
  fs.mkdirSync(join(root, '.git'));
  fs.mkdirSync(join(root, 'd'));
  fs.writeFileSync(join(root, 'a b'), 'a😀あ');
  assert.deepEqual(page('.').entries, ['a b', 'd']);
  assert.deepEqual(page('a b', 1, 1), { path: 'a b', offset: 1, total: 3, text: '😀' });
  assert.equal(page('a b', 4).text, '');
  assert.equal(page('a b', 0, 0).text, '');
  assert.throws(() => page('a b', -1), /offset/);
  assert.throws(() => page('a b', 0, 0.5), /offset/);
  assert.throws(() => original(root, '.'), /相対パス/);
  assert.throws(() => original(root, 'd'), /ディレクトリ/);
  const longest = 'a'.repeat(200) + '/' + 'b'.repeat(55);
  assert.equal(page(longest).missing, true);
  assert.equal(original(root, '😀'.repeat(50)), null);
  for (const name of [
    '',
    '/path',
    'd/',
    '../x',
    'd/./x',
    'd//x',
    '.git',
    'x/.git/y',
    'x\\y',
    'a:b',
    'a\n',
    'a\u200b',
    'a\u3000',
    longest + 'b',
    '😀'.repeat(50) + 'x',
  ]) {
    assert.throws(() => page(name), /相対パス/);
    assert.throws(() => original(root, name), /相対パス/);
  }
  fs.symlinkSync('d', join(root, 'link'));
  fs.linkSync(join(root, 'a b'), join(root, 'hard'));
  for (const name of ['link', 'link/missing', 'hard', 'a b/child']) {
    assert.throws(() => page(name), /リンク/);
    assert.throws(() => original(root, name), /リンク/);
  }
  assert.throws(
    () =>
      checkConflicts(
        new Map([
          ['a/b/c', 1],
          ['a', 2],
        ])
      ),
    /競合/
  );
  checkConflicts(
    new Map([
      ['a', 1],
      ['ab/c', 2],
    ])
  );
  for (const bytes of [Buffer.from([255]), Buffer.from('a\0b')]) {
    fs.writeFileSync(join(root, 'bin'), bytes);
    assert.equal(page('bin').base64, bytes.toString('base64'));
  }
  fs.writeFileSync(join(root, 'large'), 'あ'.repeat(24000));
  assert.equal(page('large', 0, 24000).text.length, 6000);
  for (let i = 0; i < 101; i++) fs.writeFileSync(join(root, 'd', String(i)), '');
  assert.equal(page('d').entries.length, 100);
  assert.equal(page('d', 100).total, 101);
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}

assert.match(compose('g', '変更', '', 6, '', [])[0], /"remaining": 6/);
const prompt = (sources) => compose('guide', '変更', '', 5, '', sources);
assert.equal(
  prompt([{ path: 'a', missing: true }])[0],
  'guide\n{"goal": "変更", "feedback": "", "remaining": 5, "error": "", "sources": [{"path": "a", "missing": true}]}'
);
assert.equal(prompt(Array(24).fill('a'))[1].length, 16);
assert.equal(prompt(['a', 'z'.repeat(55991)])[1].length, 2);
assert.equal(prompt(['a', 'z'.repeat(55992)])[1].length, 1);
assert.throws(() => prompt(Array(25)), /sources/);
const feedback = '\n"😀\\'.repeat(500);
const error = '\u0001'.repeat(240);
const goal = '😀'.repeat(65536);
const [wire] = compose('g', goal, feedback + 'x', 1, error + 'x', []);
assert.deepEqual(JSON.parse(wire.slice(2)), { goal, feedback, remaining: 1, error, sources: [] });
for (const bad of [' ', goal + 'x'])
  assert.throws(() => compose('g', bad, '', 1, '', []), /編集依頼/);

const { schema } = JSON.parse(
  fs.readFileSync(new URL('../tools/host/shell/guest/codex.json', import.meta.url))
).editor;
const write = { path: 'new', op: 'write', before: '', after: 'a' };
const edit = { action: 'edit', reads: [], edits: [write], summary: '追加' };
const read = { action: 'read', reads: [{ path: '.', offset: 0 }], edits: [], summary: '' };
const reject = { ...read, action: 'reject', reads: [] };
const code = (reply) => answer(reply, schema)[3];
assert.deepEqual(
  [1, 2, 3, 4, 5, 6, 7, 8].map(readLimit),
  [24000, 12000, 8000, 6000, 4800, 4000, 3428, 3000]
);
assert.equal(code({ ...read, reads: Array(8).fill(read.reads[0]) }), 0);
assert.equal(code({ ...read, reads: Array(9).fill(read.reads[0]) }), 3);
assert.equal(code({ ...edit, edits: Array(64).fill(write) }), 0);
assert.equal(code({ ...edit, edits: Array(65).fill(write) }), 5);
const max = '日' + '😀'.repeat(159);
assert.equal(code({ ...edit, summary: ' ' + max + ' ' }), 0);
for (const summary of [max + 'a', 'abc', 'あ\nい', 'あ\u200b', 'ゔ', 'ヴ', '龦'])
  assert.equal(code({ ...edit, summary }), 4);
for (const bad of [
  { extra: 1 },
  { summary: '\ud800' },
  { summary: '\0' },
  { action: 'other' },
  { reads: [{ path: '.', offset: -1 }] },
])
  assert.throws(() => code({ ...read, ...bad }));
const full = 'a'.repeat(49152 - Buffer.byteLength(JSON.stringify(read)));
assert.equal(code({ ...read, summary: full }), 0);
assert.equal(code({ ...read, summary: full + 'x' }), 1);
console.log('Editor source and wire OK');

if (process.argv[2]) {
  const disk = resolve(process.argv[2]);
  process.env.XOS_DEVICE = resolve(disk, '../device');
  const { selectSource } = await import(pathToFileURL(join(disk, 'tools/host/shell/guest/xang.mjs')));
  for (const invalid of ['対象なし', 'os/unknown.xang', 'os/../os/user.xang', 'os/user.xang\nos/boot.xang',
    'os/commands.json', 'os/a_edit.xang', 'tools/host/shell/guest/guest.mjs', edit]) {
    await assert.rejects(selectSource('変更', () => invalid), /特定/);
  }
  const name = 'os/user.xang', base = fs.readFileSync(join(disk, name), 'ascii');
  const proposals = [name, 'bogus\n', base, 'ok\n', 'fail\n'];
  const prompts = [];
  const propose = await selectSource('「合言葉」に「SUBLEQ」と返して', (prompt, mode) => {
    assert.equal(mode, 'text');
    prompts.push(prompt);
    return proposals.shift();
  });
  const first = await propose(), second = await propose('起動失敗');
  assert.deepEqual(first.files, { [name]: Buffer.from('ok\n').toString('base64') });
  assert.deepEqual(second.files, { [name]: Buffer.from('fail\n').toString('base64') });
  assert.match(prompts[1], /21512 35328 33865/);
  assert.match(prompts[2], /xang line [\s\S]*bogus/);
  assert.match(prompts[3], /変更がありません/);
  assert.match(prompts[4], /起動失敗/);
  for (const [i, prompt] of prompts.slice(1).entries()) {
    assert.ok(prompt.includes('対象 ' + name + '\n残り試行回数 ' + (5 - i)));
    assert.ok(prompt.endsWith('現在のソース\n' + base));
  }
  assert.equal(fs.readFileSync(join(disk, name), 'ascii'), base);
  console.log('Whole-source selection, diagnostics, retry and disk isolation OK');

  // The patch protocol is retained only for portable volumes.
  const lab = fs.mkdtempSync(join(tmpdir(), 'portable-editor-'));
  process.on('exit', () => fs.rmSync(lab, { recursive: true, force: true }));
  const { options } = await prepare(lab);
  const tree = resolve(lab, 'tree');
  process.env.XOS_DEVICE = options.device;
  process.env.XOS_PORTABLE = '1';
  const { rewrite } = await import(pathToFileURL(join(tree, 'tools/host/shell/guest/author.mjs')));
  const requests = [];
  const replies = [
    { ...edit, summary: 'abc' },
    { ...read, reads: [{ path: '/path', offset: 0 }] },
    { ...edit, reads: read.reads },
    read,
    edit,
  ];
  const result = await rewrite('追加', (s) => {
    requests.push(JSON.parse(s.slice(s.lastIndexOf('\n') + 1)));
    return replies.shift();
  });
  assert.deepEqual(result, { summary: '追加', files: { new: 'YQ==' } });
  assert.deepEqual(
    requests.map((r) => r.remaining),
    [5, 4, 3, 2, 1]
  );
  assert.deepEqual(
    requests.map((r) => r.error),
    ['', '要約は日本語160字以内の1行', '不正な相対パス', '操作と配列が不一致', '']
  );
  assert.equal(requests.at(-1).sources.at(-1).path, '.');
  const path = 'os/a_control.xang';
  const before = ':start\nset r6 6';
  const after = ':start\nset r6 5';
  const source = fs.readFileSync(join(tree, path), 'utf8');
  const proposal = await rewrite('試行上限を変更', () => ({
    ...edit,
    edits: [{ path, op: 'replace', before, after }],
  }));
  assert.equal(
    Buffer.from(proposal.files[path], 'base64').toString(),
    source.replace(before, after)
  );
  assert.equal(fs.readFileSync(join(tree, path), 'utf8'), source);
  const binary = { ...write, op: 'base64', after: '/wAB' };
  const send = (...edits) => rewrite('変更', () => ({ ...edit, edits }));
  assert.equal((await send(binary)).files.new, '/wAB');
  await assert.rejects(send({ ...binary, after: '#' }), /不正なbase64/);
  await assert.rejects(send(write, binary), /複数操作/);
  await assert.rejects(send({ ...binary, before: 'x' }), /未使用/);
  const remove = { path, op: 'delete', before: '', after: '' };
  assert.equal((await send(remove)).files[path], null);
  await assert.rejects(send({ ...remove, after: 'x' }), /未使用/);
  let calls = 0;
  await assert.rejects(
    rewrite('拒否', () => {
      calls++;
      return reject;
    }),
    /編集依頼ではありません/
  );
  assert.equal(calls, 1);
  calls = 0;
  await assert.rejects(
    rewrite('失敗', () => {
      calls++;
      return {};
    }),
    /応答の項目/
  );
  assert.equal(calls, 5);
  console.log('Editor xang retries, read, apply and rejection OK');
}
