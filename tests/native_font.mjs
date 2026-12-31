// Check every encoded tile against the factory ROM, then exercise a second
// palette. Page the unique glyphs through the real painter so aliases share
// exactly one cached tile. No image or font library is required at runtime.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [tree, rom] = process.argv.slice(2);
process.env.XOS_DEVICE = path.resolve(tree, '../device');
process.env.XOS_ROM = path.resolve(rom);
const lib = pathToFileURL(path.resolve(tree, 'tools/host/shell') + '/');
const { Display } = await import(new URL('guest/display.mjs', lib));
const { meta, run } = await import(new URL('runtime/io.mjs', lib));
const { d } = meta;
const { ram } = new Display();
const tiles = new Map();
for (let code = 1; code < d.bmp; code++) {
  if (code !== 10) tiles.set(ram[d.font + code], code);
}
const bytes = fs.readFileSync(path.join(rom, 'font.rom'));
const original = new Int32Array(bytes.buffer, bytes.byteOffset, bytes.length / 4);
const count = (original.length - d.bmp) / d.block;
assert.equal(tiles.size, count);
const codes = [...tiles.values()];
function draw() {
  ram[40] = 1;
  ram.set([d.draft, 0, 0, 400, 0, 740, 0, 0], 2048);
  for (let i = 0; i < codes.length; i += 200) {
    const page = codes.slice(i, i + 200);
    ram[d.draft] = page.length;
    ram.set(page, d.draft + 1);
    run('d_paint', ram, 40000000);
  }
  assert(ram.subarray(ram[96512], ram[96520]).every((v) => v === 1));
}
draw();
assert(bytes.equals(Buffer.from(ram.buffer, d.font * 4, bytes.length)));
ram.fill(0, ram[96512], ram[96520]);
for (let i = 0; i < d.block; i++) ram[d.table + i] = 0xffffff - ram[d.table + i];
draw();
for (let i = d.bmp; i < original.length; i++) assert.equal(ram[d.font + i], 0xffffff - original[i]);
console.log('All six styles for', count, 'glyphs agree for both palettes');
