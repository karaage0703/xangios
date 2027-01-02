import assert from 'node:assert/strict';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import test from 'node:test';
import { loadBundle } from '../tools/host/shell/portable/bundle.mjs';

const base = { version: 1, entry: 'main.xang' };

function fixture(t) {
  const temp = fs.mkdtempSync(join(tmpdir(), 'app-bundle-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const lab = join(temp, 'lab');
  const file = name => join(temp, 'project', name);
  fs.mkdirSync(lab);
  fs.mkdirSync(file(''));
  const put = (name, content) => fs.writeFileSync(file(name), content);
  put(base.entry, 'ok\n');
  const load = () => loadBundle(file('project.xapp'), relative(process.cwd(), lab));
  const run = fields => {
    put('project.xapp', JSON.stringify({ ...base, ...fields }));
    return load();
  };
  return { lab, file, put, run, load };
}

test('defaults, unique absolute snapshots and exact JSON/source limits', t => {
  const { put, lab, run, load } = fixture(t);
  const { app, bundle } = run({});
  assert.deepEqual(app, Buffer.from('ok\n'));
  assert.deepEqual(bundle, { directory: bundle.directory, modules: [base.entry], pages: 0, dataBytes: 0 });
  assert.equal(join(lab, fs.readdirSync(lab)[0]), bundle.directory);
  assert.deepEqual(fs.readdirSync(bundle.directory), []);
  put(base.entry, Buffer.alloc(16384, 65));
  put('project.xapp', JSON.stringify(base).padEnd(131072));
  const next = load();
  assert.notEqual(next.bundle.directory, bundle.directory);
  assert.equal(next.app.length, 16384);
  put('project.xapp', JSON.stringify(base).padEnd(131073));
  assert.throws(load);
});

test('ordered private copies and unpadded multi-chunk Int32LE data', t => {
  const { file, put, run } = fixture(t);
  const modules = ['z_1.xang', 'A-2.xang'];
  const bytes = Buffer.alloc(1024 * 1024 + 4, 255);
  bytes.writeInt32LE(-12345, bytes.length - 4);
  put('world.xdata', bytes);
  modules.forEach(name => put(name, name));
  const original = fs.readdirSync(file(''));
  const { bundle } = run({ modules, pages: 262144, data: 'world.xdata' });
  assert.deepEqual(fs.readdirSync(file('')), [...original, 'project.xapp'].sort());
  assert.deepEqual(bundle.modules, [base.entry, ...modules]);
  assert.equal(bundle.pages, 262144);
  assert.equal(bundle.dataBytes, bytes.length);
  assert.deepEqual(fs.readdirSync(bundle.directory), ['1.xang', '2.xang', 'data.bin']);
  modules.forEach((name, i) => {
    assert.equal(fs.readFileSync(file(name), 'ascii'), name);
    put(name, 'changed');
    assert.equal(fs.readFileSync(join(bundle.directory, i + 1 + '.xang'), 'ascii'), name);
  });
  put('world.xdata', '');
  assert.deepEqual(fs.readFileSync(join(bundle.directory, 'data.bin')), bytes);
});

test('reject malformed manifests, invalid fields and unsafe member names', t => {
  const { put, run, load } = fixture(t);
  for (const text of ['{', 'null', '[]', '{}', '{"entry":"main.xang"}',
    '{"version":2,"version":1,"entry":"main.xang"}']) {
    put('project.xapp', text);
    assert.throws(load);
  }
  for (const value of [null, true, -1, 1.5, '1', 262145]) assert.throws(() => run({ pages: value }));
  for (const fields of [{ version: '1' }, { version: 2 }, { extra: 1 }, { entry: undefined },
    { modules: null }, { modules: 'a.xang' }, { modules: [1] }, { data: null },
    { data: '../world.xdata' }, { data: 'a.XDATA' }, { data: base.entry }])
    assert.throws(() => run(fields));
  for (const entry of ['../main.xang', './main.xang', '/main.xang', 'sub/a.xang', 'a\\b.xang',
    '.a.xang', 'a.XANG', 'a.xdata', 'あ.xang', 'a b.xang', 'C:a.xang', 'NUL.xang', 'a\0.xang'])
    assert.throws(() => run({ entry }), /safe local/);
  for (const modules of [['MAIN.xang'], ['a.xang', 'A.xang'], ['a.xang', 'a.xang']])
    assert.throws(() => run({ modules }), /Duplicate/);
});

test('1024 sources including entry', t => {
  const { put, run } = fixture(t);
  const modules = Array.from({ length: 1023 }, (_, i) => i + '.xang');
  modules.forEach(name => put(name, 'ok'));
  assert.equal(run({ modules }).bundle.modules.length, 1024);
  assert.throws(() => run({ modules: [...modules, 'extra.xang'] }), /module list/);
});

test('invalid sources and missing files leave no partial snapshot', t => {
  const { put, lab, run } = fixture(t);
  put('ok.xang', 'ok');
  for (const bytes of ['', 'a\0b', 'é', Buffer.alloc(16385, 65)]) {
    put('bad.xang', bytes);
    assert.throws(() => run({ entry: 'bad.xang' }));
    assert.throws(() => run({ modules: ['ok.xang', 'bad.xang'] }));
  }
  assert.throws(() => run({ modules: ['missing.xang'] }));
  assert.deepEqual(fs.readdirSync(lab), []);
});

test('reject directories, symlinks and hard links', t => {
  const { file, run, put } = fixture(t);
  fs.mkdirSync(file('dir.xang'));
  put('../outside', 'abcd');
  fs.linkSync(file('../outside'), file('hard.xang'));
  fs.symlinkSync(file('../outside'), file('link.xang'));
  fs.symlinkSync(file('../outside'), file('link.xdata'));
  for (const entry of ['dir.xang', 'hard.xang', 'link.xang']) assert.throws(() => run({ entry }));
  assert.throws(() => run({ pages: 1, data: 'link.xdata' }));
});

test('word alignment and page capacity including zero pages', t => {
  const { put, run } = fixture(t);
  const data = 'map.xdata';
  for (const size of [0, 4, 5, 4096, 4100]) {
    put(data, Buffer.alloc(size));
    if (size) assert.throws(() => run({ data }));
    if (size % 4 || size > 4096) assert.throws(() => run({ data, pages: 1 }));
    else assert.equal(run({ data, pages: size ? 1 : 0 }).bundle.dataBytes, size);
  }
});

for (const change of ['grow', 'shrink', 'short read']) {
  test('bounded data reads during ' + change, t => {
    const { put, file, lab, run } = fixture(t);
    const data = 'map.xdata';
    const bytes = Buffer.alloc(2 * 1024 * 1024, 42);
    put(data, bytes);
    const read = fs.readSync;
    let changed = false;
    t.mock.method(fs, 'readSync', (fd, buffer, offset, length) => {
      assert.ok(length <= 1024 * 1024);
      if (!changed && length === 1024 * 1024) {
        changed = true;
        if (change === 'grow') fs.appendFileSync(file(data), 'more');
        if (change === 'shrink') fs.truncateSync(file(data), 4);
        length = 3;
      }
      return read(fd, buffer, offset, length);
    });
    const load = () => run({ data, pages: 512 });
    if (change === 'short read') {
      const { directory } = load().bundle;
      t.mock.restoreAll();
      assert.deepEqual(fs.readFileSync(join(directory, 'data.bin')), bytes);
    } else {
      assert.throws(load, /grew|ended early/);
      assert.deepEqual(fs.readdirSync(lab), []);
    }
    assert.ok(changed);
  });
}
