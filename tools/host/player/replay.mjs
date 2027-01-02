import assert from 'node:assert/strict';
import {readFileSync, writeFileSync} from 'node:fs';
import {crc32} from 'node:zlib';
import {openPackage, screenCRC} from '../../player/wasm/runtime.mjs';

const [app, input, ...args] = process.argv.slice(2);
const usage = 'node replay.mjs APP.bin INPUT.txt [--summary] [--verify SERIAL.log FW.bin] [--raw OUT.rgba] [--strip OUT.txt]';
assert.ok(app && input, usage);
const options = new Map();
while (args.length) {
  const key = args.shift();
  if (key === '--summary') {
    assert.ok(!options.has(key), usage);
    options.set(key, true);
    continue;
  }
  const count = key === '--verify' ? 2 : 1;
  const paths = args.splice(0, count);
  assert.ok(['--verify', '--raw', '--strip'].includes(key) && !options.has(key) &&
    paths.length === count && paths.every(p => p && !p.startsWith('--')), usage);
  options.set(key, paths);
}

const bin = readFileSync(app);
const wasm = readFileSync(new URL('../shell/portable/port.wasm', import.meta.url));
const vm = await openPackage(bin, wasm);
const {width, height, ram} = vm;
const pixels = new Uint32Array(width * height);
const rgba = Buffer.from(pixels.buffer);
const hex = n => (n >>> 0).toString(16).padStart(8, '0');

function hash() {
  let n = 2166136261;
  for (const b of new Uint8Array(ram.buffer, ram.byteOffset, ram.byteLength))
    n = Math.imul(n ^ b, 16777619);
  return hex(n);
}

const source = readFileSync(input, 'utf8');
assert.ok(source.endsWith('\n'), 'INPUT must end with LF');
const events = [];
let previous;
for (const [i, line] of source.split('\n').entries()) {
  const where = input + ':' + (i + 1);
  if (line.startsWith('# ticks ')) {
    assert.match(line, /^# ticks [1-9]\d{0,3}$/, where);
    const count = Number(line.slice(8));
    for (let j = 0; j < count; j++)
      events.push(previous = {line:'2 0 0', fields:[2,0,0]});
    continue;
  }
  if (line.startsWith('# expect ')) {
    assert.ok(previous && /^# expect (0|[1-9]\d*) (0|-?[1-9]\d*)$/.test(line), where);
    const [, , address, value] = line.split(' ').map(Number);
    assert.ok(address < ram.length && value >= -2147483648 && value <= 2147483647, where);
    previous.expect = {address, value, where};
    previous = undefined;
    continue;
  }
  previous = undefined;
  if (!line) continue;
  assert.match(line, /^(?:[15] \d+ \d+|2 0 0|4 \d+ \d+ \d+ \d+)$/, where);
  const fields = line.split(' ').map(Number);
  assert.equal(fields.join(' '), line, where);
  const [, x, y, sx = 0, sy = 0] = fields;
  assert.ok(x < width && y < height && sx < width && sy < height, where);
  previous = {line, fields};
  events.push(previous);
}
assert.ok(events.length, 'No inputs');
const stripped = events.map(e => e.line + '\n').join('');

let timers = 0;
const records = [`image bytes=${bin.length} crc32=${hex(crc32(bin))}`];
function step(number, [kind, x, y, sx = 0, sy = 0]) {
  vm.event(kind, x, y, sx, sy);
  vm.draw(pixels);
  if (kind === 2) timers++;
  if (options.has('--summary') && !options.has('--verify')) return;
  if (kind !== 2 || [1, 2, 10].includes(timers)) {
    records.push(`event=${number} kind=${kind} x=${x} y=${y} timer=${timers} ram=${hash()}`);
    const record = `screen event=${number} crc32=${hex(screenCRC(pixels))}`;
    records.push(record);
    if (!options.has('--summary') && (number === 1 || number === events.length + 1)) console.log(record, 'ram=' + hash());
  }
}

step(1, [0, 0, 0]);
for (const [i, {fields, expect}] of events.entries()) {
  step(i + 2, fields);
  if (expect) assert.equal(ram[expect.address], expect.value, expect.where + ' ram[' + expect.address + ']');
}

if (options.has('--verify')) {
  const [serial, firmware] = options.get('--verify');
  const fw = readFileSync(firmware);
  const at = fw.indexOf(bin);
  assert.ok(at > 0 && at % 4 === 0 && fw.lastIndexOf(bin) === at, 'Firmware app mismatch');
  // The embedded replay follows the image directly and ends with a NUL byte.
  assert.equal(fw.indexOf(stripped + '\0', at + bin.length), at + bin.length, 'Firmware input mismatch');
  const log = readFileSync(serial, 'utf8').replace(/\x1b\[[0-9;]*m/g, '');
  records.push(`replay done events=${events.length} ram=${hash()}`);
  const pattern = /\b(?:image bytes=\d+ crc32=|screen event=\d+ crc32=|event=\d+ kind=\d+ x=\d+ y=\d+ timer=\d+ ram=|replay done events=\d+ ram=)\S+/g;
  assert.deepEqual(log.match(pattern), records);
  if (!options.has('--summary')) console.log('verified', {at, checked: (records.length - 2) / 2, timers});
}
if (options.has('--strip')) writeFileSync(options.get('--strip')[0], stripped);
if (options.has('--raw')) writeFileSync(options.get('--raw')[0], rgba);
if (options.has('--summary'))
  console.log(`events=${events.length} ram=${hash()} rgb565=${hex(screenCRC(pixels))}`);
