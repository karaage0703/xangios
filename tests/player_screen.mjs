import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { crc32, deflateSync, inflateSync } from 'node:zlib';
import { catalog } from '../tools/host/shell/portable/catalog.mjs';
import { prepare } from '../tools/host/shell/portable/prepare.mjs';
import { loadPlayer } from '../tools/host/player/preview.mjs';

const hex = bytes => crc32(bytes).toString(16).padStart(8, '0');
const scene = [1, 0x335577, 1, 40, 63, 12, 20, 0xff0000, 0, 0];
function packet(crc, count = 1, turn = 1) {
  const bytes = Buffer.alloc(65536);
  bytes.writeInt32LE(98434131, 50 * 4);
  bytes.writeInt32LE(count, 27 * 4);
  bytes.writeInt32LE(scene[1], 28 * 4);
  scene.slice(2).forEach((x, i) => bytes.writeInt32LE(x, (8192 + i) * 4));
  const data = deflateSync(bytes);
  return ['@XOS1', crc, 4, turn, 3, hex(data), data.toString('hex')].join(' ');
}

test('Apps selection checks the CRC before allowing screen-only AI on a plain app', async t => {
  const root = mkdtempSync(join(tmpdir(), 'screen-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const dir = join(root, 'apps'), lab = join(root, 'lab');
  mkdirSync(lab);
  mkdirSync(join(dir, 'assets/art'), { recursive: true });
  const write = (name, text) => writeFileSync(join(dir, name), text);
  write('assets/art/index.json', '{}');
  write('assets/ja.json', '{}');
  write('test.xapp', '{"version":1,"entry":"test.xang"}');
  write('player.json', '{"bundle":"test.xapp","title":"Touch","width":720,"height":1280}');
  write('test.xang', '# Test\n# @memory 16384\nstore 27 0\nok\n');
  const path = join(dir, 'Touch.bin');
  execFileSync(process.execPath, ['tools/host/player/build.mjs', dir, path]);
  const crc = hex(readFileSync(path));
  const wrong = crc === '00000000' ? '11111111' : '00000000';
  const { MachineRoom, options } = await prepare(lab, { quiet: true });
  const calls = [];
  const model = async (...args) => { calls.push(args); return 'tap 45 67'; };
  const room = new MachineRoom({ ...options, player: catalog(dir, loadPlayer), model, localModel: model });
  t.after(() => room.close());
  const open = async provider => (await room.frame({ token: '', event: ['draw'], provider })).token;
  const token = await open('codex');
  const bind = (name, id) => room.frame({ token, event: ['bind', name, id] });
  const signal = new AbortController().signal, lines = [];
  const usb = line => room.play({ token, line }, signal, l => lines.push(l));
  await assert.rejects(bind('../Touch', crc));
  await assert.rejects(bind('Touch command', crc));
  assert.equal((await bind('Other', crc)).launch, undefined);
  assert.equal((await bind('Touch', wrong)).launch, undefined);
  await assert.rejects(usb(packet(crc)));
  assert.equal((await bind('Touch', crc)).launch, crc);
  await usb(packet(wrong));
  await usb(packet(crc, 513));
  assert.deepEqual(lines.splice(0), Array(2).fill('@ACT1 4 1 0 0 0 0 0\n'));
  assert.equal(calls.length, 0);
  await usb(packet(crc));
  assert.deepEqual(lines.splice(0), ['@ACT1 4 1 8 0 0 0 0\n', '@ACT1 4 1 1 45 67 0 0\n']);
  assert.match(calls[0][0], /rect 40 63 12x20 #ff0000/);
  assert.doesNotMatch(calls[0][0], /98434131/);
  const png = calls[0][5];
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 720);
  assert.equal(png.readUInt32BE(20), 1280);
  const rgb = inflateSync(png.subarray(41, 41 + png.readUInt32BE(33)));
  assert.equal(rgb.readUIntBE(1, 3), 0x335577);
  assert.equal(rgb.readUIntBE(67 * (1 + 720 * 3) + 1 + 45 * 3, 3), 0xff0000);
  await usb('@END1 4');
  const browser = (token, scene) => room.play({ token, scene, prompt: 'tap red', state: '' }, signal);
  for (const bad of [[], [1, 0], [0, 1.5], [0, 2 ** 31], [1, 0, 2, 0, 0, 999999, 100, 0, 0, 0]])
    await assert.rejects(browser(token, bad), JSON.stringify(bad));
  assert.equal(calls.length, 1);
  assert.equal(await browser(token, scene), 'tap 45 67');
  assert.deepEqual(calls[1][5], png);
  for (const provider of ['muse', 'none']) {
    const other = await open(provider);
    assert.equal((await room.frame({ token: other, event: ['bind', 'Touch', crc] })).launch, crc);
    if (provider === 'none') await assert.rejects(browser(other, scene));
    else assert.equal(await browser(other, scene), 'tap 45 67');
  }
  assert.equal(calls.length, 3);
  assert.match(calls[2][0], /rect 40 63/);
  assert.equal(calls[2][5], undefined);
  // A host instruction spans turns in one USB session, never the next game.
  await assert.rejects(room.play({ token, line: packet(crc), goal: 23 }, signal, () => {}));
  await room.play({ token, line: packet(crc), goal: '赤いボタンを押す' }, signal, () => {});
  await usb(packet(crc, 1, 2));
  await usb('@END1 4');
  await usb(packet(crc));
  assert.match(calls[3][0], /赤いボタンを押す/);
  assert.match(calls[4][0], /赤いボタンを押す/);
  assert.doesNotMatch(calls[5][0], /赤いボタンを押す/);
  assert.equal((await bind('Touch', wrong)).launch, undefined);
  await assert.rejects(usb(packet(crc)));
});
