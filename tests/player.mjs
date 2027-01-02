import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { crc32 } from 'node:zlib';
import { openPackage, parseCommand, screenCRC } from '../tools/player/wasm/runtime.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const wasm = readFileSync(join(root, 'tools/host/shell/portable/port.wasm'));
const node = (...args) => execFileSync(process.execPath, args, { cwd: root, stdio: 'pipe' });

test('the same gesture coordinates work in either orientation', () => {
  assert.deepEqual(parseCommand('drag 1 2 1279 719'), [4,1279,719,1,2]);
  assert.deepEqual(parseCommand('hold 719 1279',720,1280), [5,719,1279]);
  assert.deepEqual(parseCommand('tap 0 0'), [0,0]);
  for (const text of ['tap -1 0','tap 0 720','tap 1280 0','hold 0','drag 1 2','tap 1 2\n','']) {
    assert.equal(parseCommand(text), undefined);
  }
  assert.equal(parseCommand('tap 720 100',720,1280), undefined);
});

function project(t) {
  const dir = mkdtempSync(join(tmpdir(), 'xang-test-'));
  t.after(() => rmSync(dir, { recursive:true, force:true }));
  const write = (name, data) => writeFileSync(join(dir, name), data);
  mkdirSync(join(dir, 'assets/art'), { recursive:true });
  write('assets/art/index.json', '{}');
  write('assets/ja.json', '{"11":"テスト①"}');
  write('test.xapp', '{"version":1,"entry":"test.xang"}');
  return { dir, write };
}

function replay(dir, file, actions) {
  const input = join(dir,'acts.txt'), raw = join(dir,'raw.txt');
  writeFileSync(input, actions);
  const summary = node('tools/host/player/replay.mjs', file, input, '--summary', '--strip', raw).toString();
  if (process.env.XOS_NATIVE_PLAYER) {
    const output = execFileSync(process.env.XOS_NATIVE_PLAYER, [file,raw]);
    assert.equal(output.toString(), summary);
  }
  return summary;
}

test('a portable app can save, restore and render in a fresh process', async t => {
  const {dir, write} = project(t);
  write('test.xang', `# Test
# @memory 16384
load r0 24
eq r0 6 end
eq r0 1 save
eq r0 5 restore
eq r0 4 sound
store 27 1
store 8192 1
store 8195 2
store 8196 2
store 8197 16711680
goto end
:save
store 586 1
goto end
:restore
store 586 2
goto end
:sound
copy 584 100 2
store 588 30
store 594 800
store 595 90
load r0 596
store 596 1+r0
:end
ok
`);
  const standalone = join(dir, 'player.html');
  node('tools/host/player/preview.mjs', '--player', standalone);
  const html = readFileSync(standalone, 'utf8');
  assert.match(html, /type="file"/);
  assert.ok(html.includes("const binary=''") && html.includes(wasm.toString('base64')));
  const data = new Map();
  const storage = { getItem:k=>data.get(k), setItem:(k,v)=>data.set(k,v) };
  for (const [width,height] of [[1280,720],[720,1280]]) {
    write('player.json', JSON.stringify({ bundle:'test.xapp',width,height }));
    const file = join(dir, 'app.bin');
    node('tools/host/player/build.mjs', dir, file);
    node('start.mjs', '--check', '--app', file);
    const bytes = readFileSync(file);
    assert.ok(!html.includes(bytes.toString('base64')));
    const app = await openPackage(bytes, wasm, storage);
    assert.deepEqual([app.width,app.height], [width,height]);
    app.event(0);
    app.event(5);
    assert.equal(app.ram[587], -1);
    assert.deepEqual(app.event(4,width-1,height-1,123,456).sounds, [[800,90,30]]);
    assert.deepEqual(Array.from(app.ram.slice(100,102)), [123,456]);
    app.event(1);
    assert.equal(app.ram[587], 1);
    const next = await openPackage(bytes, wasm, storage);
    next.event(0);
    assert.equal(next.event(5).restored, true);
    assert.equal(next.ram[100], 123);
    assert.equal(next.ram[587], 2);
    const pixels = new Uint32Array(width*height);
    next.draw(pixels);
    const rgb = Buffer.alloc(width*height*2);
    for (const i of [0,1,width,width+1]) rgb.writeUInt16LE(0xf800,i*2);
    assert.equal(screenCRC(pixels), crc32(rgb));
    const key = Array.from(data.keys()).at(-1);
    data.set(key,'invalid');
    next.event(5);
    assert.equal(next.ram[587], -1);
    assert.equal(next.ram[100], 123);
    assert.throws(() => next.event(1, width, 0));
    const bad = Buffer.from(bytes);
    bad.writeUInt32LE(1,8);
    await assert.rejects(openPackage(bad, wasm), /dimensions/);
    await assert.rejects(openPackage(bytes.subarray(0,-10), wasm));
    const summary = replay(dir, file, '4 0 0 77 99\n# ticks 2\n# expect 100 77\n');
    assert.match(summary, /^events=3 ram=[0-9a-f]{8} rgb565=[0-9a-f]{8}\n$/);
    assert.equal(readFileSync(join(dir,'raw.txt'),'utf8'), '4 0 0 77 99\n2 0 0\n2 0 0\n');
  }
  assert.equal(data.size, 2);
});

test('restore clears AI and shell requests before the app receives event 6', async t => {
  const {dir, write} = project(t);
  write('player.json', JSON.stringify({bundle:'test.xapp',width:1280,height:720,handoff:true}));
  // Tap sets the control request, tick saves, hold restores. Record what event 6 sees.
  write('test.xang', `# Handoff
# @memory 16384
load r0 24
eq r0 1 control
eq r0 2 save
eq r0 5 restore
eq r0 6 result
goto end
:control
load r0 25
store 590 -1+r0
goto end
:save
store 586 1
goto end
:restore
store 586 2
goto end
:result
copy 590 100 1
:end
ok
`);
  const file = join(dir,'app.bin');
  node('tools/host/player/build.mjs', dir, file);
  for (const mode of [1,-1,0]) {
    const vm = await openPackage(readFileSync(file), wasm);
    vm.event(0);
    vm.event(1,mode+1,0);
    assert.equal(vm.event(5).restored, false);
    assert.equal(vm.ram[590], mode);
    vm.event(2);
    assert.equal(vm.ram[587], 1);
    assert.equal(vm.ram[590], mode);
    vm.event(1,1,0);
    assert.equal(vm.event(5).restored, true);
    assert.equal(vm.ram[100], 0);
    assert.equal(vm.ram[590], 0);
    replay(dir, file, `1 ${mode+1} 0\n5 0 0\n2 0 0\n1 1 0\n5 0 0\n# expect 100 0\n`);
  }
});
