import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';

const dir = fileURLToPath(new URL('.', import.meta.url));
const unpack = name => gunzipSync(readFileSync(join(dir, name + '.rom.gz')), { maxOutputLength: 4 << 20 });

// Inverse of font.py --compact. Keep the display program and RGB addresses unchanged.
function expandFont() {
  const input = unpack('font');
  const index = 65536 * 4, levels = 256, styles = 6;
  const masks = input.subarray(index + styles * levels * 4);
  if (!masks.length || masks.length % levels) throw Error('Invalid font masks');
  const colors = new Uint32Array(input.buffer, input.byteOffset + index, styles * levels);
  const result = new Uint32Array(index / 4 + masks.length * styles);
  new Uint8Array(result.buffer).set(input.subarray(0, index));
  let dst = index / 4;
  for (let start = 0; start < masks.length; start += levels)
    for (let color = 0; color < colors.length; color += levels)
      for (let i = 0; i < levels; i++) result[dst++] = colors[color + masks[start + i]];
  return result;
}

export async function prepare(lab, { quiet = false, bundle, check = false } = {}) {
  const tree = join(lab, 'tree'), rom = join(lab, 'rom');
  const shell = join(tree, 'tools/host/shell');
  const external = join(tree, 'tools/host/external');
  mkdirSync(rom);
  const words = unpack('words');
  writeFileSync(join(rom, 'words.rom'), words);
  writeFileSync(join(rom, 'words.sha256'), createHash('sha256').update(words).digest('hex'));
  writeFileSync(join(rom, 'font.rom'), expandFont());
  const env = { XOS_DEVICE: dir, XOS_PORTABLE: '1' };
  for (const name of ['stage', 'compile']) {
    const file = join(dir, '../runtime', name + '.mjs');
    const args = [file, tree, '--samples'];
    if (name === 'compile' && bundle && check) args.push(bundle.directory, String(bundle.modules.length));
    execFileSync(process.execPath, args, {
      env, stdio: quiet ? ['ignore', 2, 2] : 'inherit', windowsHide: true,
    });
  }
  const { MachineRoom } = await import(pathToFileURL(join(shell, 'server/main.mjs')));
  const { serve } = await import(pathToFileURL(join(shell, 'server/device.mjs')));
  return {
    MachineRoom, serve, viewer: join(external, 'pixels.html'),
    options: { versions: join(lab, 'versions'), device: dir, portable: { rom, bundle } },
  };
}
