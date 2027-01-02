// Bootstrap with the checked-in xangiOS assembler, reader and emitter.
import fs from 'node:fs';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const root = resolve(process.argv[2]);
const os = join(root, 'os');
const manifest = join(os, 'programs.json');
const programs = JSON.parse(fs.readFileSync(manifest));
const io = await import(pathToFileURL(join(root, 'tools/host/shell/runtime/io.mjs')));
assert.deepEqual(
  fs
    .readdirSync(os)
    .filter((s) => s.endsWith('.xang'))
    .sort(),
  Object.keys(programs)
    .map((name) => name + '.xang')
    .sort()
);
let instructions = 0;
for (const [name, spec] of Object.entries(programs)) {
  const src = fs.readFileSync(join(os, name + '.xang'));
  try {
    const image = io.assemble(src);
    fs.writeFileSync(join(os, name + '.bin'), image, { flag: 'wx' });
    instructions += image.readUInt32LE();
    spec.source = createHash('sha256').update(src).digest('hex');
  } catch (e) {
    throw Error(name + ': ' + e.message);
  }
}
fs.writeFileSync(manifest, JSON.stringify(programs, null, 2) + '\n');
io.checkImages();
console.log(Object.keys(programs).length, 'SUBLEQ programs,', instructions, 'instructions');

// --check assembles even modules that startup does not reach. Normal
// launches assemble on demand. Module zero uses the normal overlay.
if (io.isPortable && process.argv[4]) {
  const directory = process.argv[4], count = Number(process.argv[5]);
  const { moduleImage } = await import(pathToFileURL(join(root, 'tools/host/shell/guest/program.mjs')));
  for (let id = 1; id < count; id++) {
    try {
      const source = fs.readFileSync(join(directory, id + '.xang'), 'ascii');
      moduleImage(source);
    } catch (error) {
      console.error('アプリの部品 ' + id + ' を組み立てられません。' + error.message);
      process.exit(1);
    }
  }
  console.log('Bundle modules:', count);
}
