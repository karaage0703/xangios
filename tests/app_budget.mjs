// Run with the native shell tree, or XOS_PORTABLE=1 and a portable staged tree.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';

const tree = resolve(process.argv[2]);
const portable = process.env.XOS_PORTABLE === '1';
const device = resolve(portable ? 'tools/host/shell/portable' : tree + '/../device');
process.env.XOS_DEVICE = device;
const { appPort, assemble, assembleTable } = await import(pathToFileURL(tree + '/tools/host/shell/runtime/io.mjs'));
const execute = portable ? (await import(pathToFileURL(device + '/port.mjs'))).default
  : createRequire(import.meta.url)(device + '/port.node');

function stopped(step, ram, reason) {
  const phase = ram[24] === 0 ? '起動' : '通常';
  assert.throws(() => step(ram), error => {
    assert.equal(error.message, 'アプリの実行を停止（' + phase + '・' + reason + '）');
    assert.ok(error.message.length <= 60);
    return true;
  });
}

assert.throws(() => appPort('invalid /private/path\n'), /^Error: アプリの実行を停止（起動・命令表の準備失敗・行\d+）$/);
stopped(appPort('ok\n'), new Int32Array(32), 'メモリ不正');

const helpers = JSON.parse(readFileSync(tree + '/os/programs.json')).app?.stages ?? [];
const cost = Math.max(0, ...helpers.map(([id, , , fuel]) =>
  fuel * readFileSync(tree + '/os/' + id + '.bin').readUInt32LE()));
function limit(source, scale) {
  const size = assemble(Buffer.from(source)).readUInt32LE();
  return Math.floor(Math.min(20000, scale * 5000000 / size, scale * 50000000 / (size + cost)));
}

for (const words of [2048, 65536]) {
  const ram = new Int32Array(words);
  ram[24] = 2;
  // 632 transfers, just above the old 65536-word cap of 625.
  appPort('set r0 210\n:loop\nstore 32 r0\nset r0 -1+r0\nle 1 r0 loop\nok\n', null, words)(ram);
  assert.equal(ram[32], 1);
  const spin = ':loop\ngoto loop\n';
  stopped(appPort(spin, null, words), ram, '転送上限' + limit(spin, 1) + '回');
  stopped(appPort('fail\n', null, words), ram, '拒否');
  stopped(appPort('store ' + words + ' 0\nok\n', null, words), ram, '範囲外');
}

// Overwriting the event word must neither promote nor demote this invocation.
const loop = 'load r0 24\nstore 24 1-r0\n' + 'set r1 123\n'.repeat(80) + ':loop\ngoto loop\n';
const step = appPort(loop);
const ram = new Int32Array(2048);
for (const scale of [16, 1]) {
  stopped(step, ram, '転送上限' + limit(loop, scale) + '回');
  assert.equal(ram[24], +(scale === 16));
}

// 625 * 65535 + 625 = 40960000. Reject even one more word before writing.
const big = new Int32Array(65536);
const copies = 'set r0 625\n:loop\ncopy 1 0 65535\nset r0 -1+r0\nle 1 r0 loop\ncopy 1 0 625\n';
appPort(copies + 'ok\n', null, big.length)(big);
big[65535] = 7;
stopped(appPort(copies + 'copy 65535 0 1\nok\n', null, big.length), big, 'コピー語数上限40960000語');
assert.equal(big[0], 0);

// A child shares the remaining allowance. Legacy calls are unrestricted by it.
const table = source => assembleTable(Buffer.from(source));
const root = table('copy 1 0 3\ncall 1\nok\n');
const stages = [table('copy 1 0 2\nok\n')];
const args = [root, ram, 10, stages, new Uint32Array([0, ram.length, 10])];
assert.equal(execute(...args), 0);
assert.equal(execute(...args, 4), 8);
assert.equal(execute(...args, 5), 0);
args[4][2] = 1;
assert.equal(execute(...args), 7);
assert.equal(execute(...args, 5), -1);
console.log(portable ? 'WASM' : 'native', 'app budgets and diagnostics OK');
