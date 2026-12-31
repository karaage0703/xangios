// sh tools/host/shell/build.sh "$out" && node tests/native_dos_colors.mjs "$out/tree"
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const tree = path.resolve(process.argv[2]);
process.env.XOS_DEVICE = path.resolve(tree, '../device');
const { assembleTable, run, meta: { d }, getText } = await import(
  pathToFileURL(path.join(tree, 'tools/host/shell/runtime/io.mjs'))
);
const execute = createRequire(import.meta.url)(path.join(process.env.XOS_DEVICE, 'port.node'));
const theme = readFileSync(path.join(tree, 'os/d_theme.xang'), 'ascii');
function boot(source) {
  const ram = new Int32Array(d.font + 2);
  ram[96520] = d.font;
  ram.set(d.ranges, d.printable);
  ram.set(d.literals, d.scenes);

  assert.equal(execute(assembleTable(Buffer.from(source)), ram, 1000000), 0);
  run('d_boot', ram);
  assert.deepEqual(Array.from(ram.slice(94, 97)), [10984191, 1645105, 16764022]);
  if (ram[29] === 116) assert.match(getText(ram, 66750), /^C:>/);
  // Check the actual glyph lookup table, including the reverse-video pair.
  assert.equal(ram[67000], ram[88]);
  assert.equal(ram[67255], ram[91]);
  assert.equal(ram[68024], ram[90]);
  assert.equal(ram[68279], ram[88]);
  return Array.from(ram.slice(88, 94));
}

const standard = [1052704, 2368835, 6485454, 15725567, 11711440, 3750748];
const dos = [0, 0, 0xffffff, 0xcccccc, 0xaaaaaa, 0x777777];
const terminal = source => source.replace(/^store 29 115$/m, 'store 29 116');
assert.deepEqual(boot(theme), standard);
assert.deepEqual(boot(terminal(theme)), dos);
assert.deepEqual(boot(terminal(theme).replace('store 29 116', 'store 29 115')), standard);

for (const [i, rgb] of standard.entries()) {
  const cell = 88 + i;
  const value = i === 0 ? 0 : 0x123456;
  const edited = theme.replace(`store ${cell} ${rgb}`, `store ${cell} ${value}`);
  assert.deepEqual(boot(edited), standard.with(i, value));
  assert.deepEqual(boot(terminal(edited)), dos);

  // Explicit colors survive a style change even when equal to a factory value.
  for (const color of [rgb, 0, 0x123456]) {
    const custom = theme.replace(':overrides', `:overrides\nstore ${cell} ${color}`);
    assert.deepEqual(boot(custom), standard.with(i, color));
    assert.deepEqual(boot(terminal(custom)), dos.with(i, color));
  }
}
assert.throws(() => boot(theme.replace('store 96 16764022', 'store 96 16777216')), /d_boot SUBLEQ status/);
console.log('Standard and DOS defaults, explicit colors, glyphs and style restore OK');
