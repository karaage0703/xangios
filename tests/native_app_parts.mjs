// sh tools/host/shell/build.sh "$lab" && node tests/native_app_parts.mjs "$lab/tree"
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const tree = path.resolve(process.argv[2]);
process.env.XOS_DEVICE = path.resolve(tree, '../device');
const shell = pathToFileURL(path.join(tree, 'tools/host/shell/'));
const { appPort, appSlots } = await import(new URL('runtime/io.mjs', shell));
const { App } = await import(new URL('guest/app.mjs', shell));
const app = new App('ok\n');
const { ram } = app;
const [rect, clock, overlap, move, cycle, unknown] = [1, 2, 3, 4, 5, 6].map(id => {
  const step = appPort(`call ${id}\nok\n`);
  return () => step(ram);
});

ram.set([10, 20, 4, 6, 7], 40);
for (const [kind, x, y, hit] of [
  [1, 10, 20, 1], [1, 13, 25, 1], [1, 9, 20, 0], [1, 14, 20, 0],
  [1, 10, 19, 0], [1, 10, 26, 0], [2, 10, 20, 0],
]) {
  ram.set([kind, x, y], 24);
  rect();
  assert.equal(ram[45], hit, `event ${kind} at ${x},${y}`);
}
ram[31] = 0;
ram.set([-2, -1, 3, 2, 7], 40);
rect();
ram.set([319, 319, 3, 2, 9], 40);
rect();
const pixels = new Int32Array(322 * 322).fill(-1);
app.draw(pixels, 322, 1, 1);
const expected = new Int32Array(pixels.length).fill(-1);
for (let y = 1; y <= 320; y++) expected.fill(0, y * 322 + 1, y * 322 + 321);
expected[323] = 7;
expected[320 * 322 + 320] = 9;
assert.equal(pixels.findIndex((p, i) => p !== expected[i]), -1, 'first incorrect pixel');
for (let i = 2; i < 64; i++) rect();
assert.equal(ram[31], 64);
assert.deepEqual(ram.slice(571, 576), ram.slice(40, 45));
assert.throws(rect, /アプリの実行を停止/);
assert.equal(ram[31], 64);

ram[46] = 10;
ram[24] = ram[30] = 1;
clock();
assert.deepEqual([...ram.slice(47, 50)], [0, 0, 0]);
for (let tick = 1; tick <= 20; tick++) {
  ram[30] = 1;
  ram[24] = 2;
  clock();
  assert.deepEqual([...ram.slice(47, 50)], [tick % 10, Math.floor(tick / 10), +(tick % 10 === 0)]);
  if (tick === 10 || tick === 14) {
    ram[30] = 0;
    clock();
    assert.deepEqual([...ram.slice(47, 50)], [tick % 10, 1, 0]);
  }
}

ram[31] = 0;
assert.throws(overlap, /アプリの実行を停止/);
const a = [10, 20, 4, 6];
for (const [b, hit] of [[[13, 25, 2, 3], 1], [[14, 25, 2, 3], 0], [[13, 26, 2, 3], 0]]) {
  for (const [first, second] of [[a, b], [b, a]]) {
    ram[51] = ram[31];
    ram.set(first, 40);
    rect();
    ram.set(second, 40);
    rect();
    ram.fill(0, 40, 45); // only the drawing list controls collision
    overlap();
    assert.equal(ram[45], hit, `${first} vs ${second}`);
    assert.equal(ram[50], hit);
    overlap();
    assert.equal(ram[45], 0, 'contact should only start once');
    assert.equal(ram[50], hit);
    if (hit) {
      const x = 256 + 5 * (ram[31] - 1);
      ram[x] += 100;
      overlap();
      assert.equal(ram[50], 0);
      ram[x] -= 100;
      overlap();
      assert.equal(ram[45], 1, 'contact after separation');
    }
  }
}

// Targets can overlap each other without touching the original object.
ram[31] = ram[51] = 0;
for (const x of [10, 60, 60, 10]) {
  ram.set([x, 10, 10, 10], 40);
  rect();
  if (ram[31] === 1) continue;
  overlap();
  assert.equal(ram[50], +(x === 10));
}
ram[51] = ram[31] - 1;
assert.throws(overlap, /アプリの実行を停止/);

// Landing exactly on a bound keeps the updated velocity. Overshooting stops it.
for (const sign of [-1, 1]) {
  for (const speed of [3, 5, 6]) {
    ram.set([0, sign * speed, -sign, -5, 5], 54);
    move();
    const result = speed > 5 ? [5 * sign, 0] : [speed * sign, (speed - 1) * sign];
    assert.deepEqual([...ram.slice(54, 56)], result);
  }
}
for (const sign of [-1, 1]) {
  ram.set([0, sign * 2, -4, 4, 1], 60);
  ram[24] = 1;
  cycle();
  assert.equal(ram[60], 0);
  assert.equal(ram[64], 0);
  ram[24] = 2;
  for (const pos of [2, 4, -4, -2, 0]) {
    cycle();
    assert.equal(ram[60], pos * sign || 0);
    assert.equal(ram[64], +(pos === -4));
  }
}
assert.throws(unknown, /アプリの実行を停止/);
ram[24] = 2;
ram[30] = 1;
ram[46] = 0;
assert.throws(clock, /アプリの実行を停止/);
ram[57] = 10;
ram[58] = 9;
assert.throws(move, /アプリの実行を停止/);
console.log('XSQT app parts and undefined call rejection OK');

// A larger app may use its last word, but the device windows stay fixed.
assert.equal(ram.length, 2048);
assert.throws(() => new App('store 2048 1\nok\n'), /実行/);
const big = new App('# @memory 65536\nstore 65535 7\nload r0 65535\nstore 29 r0\nok\n');
assert.equal(big.ram.length, 65536);
assert.equal(big.score, 7);
assert.throws(() => big.step(new Int32Array(2048)), /実行/);
const button = new App('# @sprite 1 FFFFFF\n# |1|\nstore 27 1\nstore 640 40\nstore 641 20\n' +
  'store 642 1\nstore 643 8\nload r0 26\neq r0 24 bad\nok\n:bad\nfail\n');
assert.throws(() => button.check(), /実行/);
assert.equal(button.ram[24], 0);
assert.throws(() => new App('# @memory 65536\nstore 65536 1\nok\n'), /実行/);
for (const spec of ['0', '2047', '65537', '4096.5', '4096\n# @memory 8192'])
  assert.throws(() => new App('# @memory ' + spec + '\nok\n'), /@memory/);

// A full disk still permits updating the selected app. It must never
// advertise an existing slot as empty or silently alias the last slot.
const copy = fs.mkdtempSync(path.join(tmpdir(), 'app-slots-'));
try {
  assert.deepEqual(appSlots.map(s => s.index), [1, 2, 3, 4, 5, 6, 7, 8]);
  assert.ok(appSlots.every(s => !s.installed));
  fs.cpSync(tree, copy, { recursive: true });
  const sprite = '# Test 8\n# @memory 8192\n# @sprite 1 ffcc00\n# |.1|\n' +
    'store 8191 8\nload r0 8191\nstore 29 r0\nstore 27 1\nstore 642 1\nstore 643 2\nok\n';
  for (const { index, name } of appSlots) {
    const program = [
      '# Test ' + index, 'store 29 ' + index, 'store 31 0',
      'store 42 20', 'store 43 20', 'store 44 255', 'call 1', 'ok', '',
    ].join('\n');
    fs.writeFileSync(path.join(copy, name), index === 8 ? sprite : program);
  }
  const full = pathToFileURL(path.join(copy, 'tools/host/shell/'));
  const { Apps } = await import(new URL('guest/app.mjs', full));
  const { selectSource } = await import(new URL('guest/xang.mjs', full));
  const apps = new Apps();
  assert.equal(apps.entries.size, appSlots.length);
  assert.match(apps.list(), /\/app 8  Test 8$/);
  const active = apps.latest([['recent', { paths: ['os/app8.xang'] }]]);
  assert.equal(active.score, 8);
  assert.equal(active.ram.length, 8192);
  assert.equal(apps.entries.get(1).ram.length, 2048);
  active.draw(pixels, 322, 1, 1);
  assert.equal(pixels[325], 0xffcc00);
  assert.equal(apps.entries.get(1).score, 1);
  const select = answer => selectSource('変更', prompt => {
    assert.ok(!prompt.split('\n').includes('新規作成用'));
    return answer;
  }, active.slot);
  for (const invalid of ['os/app.xang', 'os/app9.xang', '対象なし'])
    await assert.rejects(select(invalid), /特定/);
  assert.equal(typeof await select('os/app8.xang'), 'function');
  console.log('Stable app numbers, full disk selection and active-only updates OK');
} finally {
  fs.rmSync(copy, { recursive: true, force: true });
}
