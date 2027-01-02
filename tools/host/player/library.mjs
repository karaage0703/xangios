import {
  closeSync, fsyncSync, lstatSync, mkdirSync, mkdtempSync, openSync,
  readFileSync, realpathSync, renameSync, rmdirSync, rmSync, unlinkSync, writeFileSync
} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {tmpdir} from 'node:os';
import {basename, dirname, join} from 'node:path';
import {randomUUID} from 'node:crypto';
import {checkName, directory, readImage, scan} from './files.mjs';
import {openPackage} from '../../player/wasm/runtime.mjs';

const usage = 'Usage: node library.mjs list DIR | install DIR SOURCE.bin [NAME] | update DIR SOURCE.bin [NAME] | remove DIR NAME | pack DIR OUTPUT | usb DIR PORT --replace';

// Pack the exact bytes tested here. No serial connection until the entire
// selection has passed validation and fits on the internal volume.
async function syncApps(dir, output, port) {
  if (output && (lstatSync(output, {throwIfNoEntry:false}) ||
                 realpathSync(dirname(output)) === realpathSync(dir)))
    throw Error('Choose a new output file outside the app directory');
  const files = scan(dir);
  if (!files.size) throw Error('No .bin apps to install');
  const temp = realpathSync(mkdtempSync(join(tmpdir(), 'tab5-')));
  const stage = join(temp, 'apps');
  try {
    mkdirSync(stage);
    let remaining = 13 * 1024 * 1024;
    for (const file of [...files.values()].sort()) {
      const source = join(dir, file);
      if (lstatSync(source).size > remaining) throw Error('Internal apps exceed 13 MiB. Use microSD.');
      const image = await validate(source);
      remaining -= image.length;
      if (remaining < 0) throw Error('Internal apps exceed 13 MiB. Use microSD.');
      writeFileSync(join(stage, file), image, {flag:'wx'});
      console.log(file, image.length, 'bytes');
    }
    const volume = output ?? join(temp, 'apps.fat');
    const run = (script, ...args) => execFileSync('uv', ['run', join(import.meta.dirname, script), ...args], {stdio:'inherit'});
    run('pack_fat.py', stage, volume);
    if (port) run('tab5_usb.py', volume, '--port', port, '--replace');
  } finally {
    rmSync(temp, {recursive:true, force:true});
  }
}

async function validate(source) {
  directory(dirname(source));
  const image = readImage(source);
  const wasm = readFileSync(new URL('../shell/portable/port.wasm', import.meta.url));
  const vm = await openPackage(image, wasm);
  vm.event(0);
  vm.draw(new Uint32Array(vm.width * vm.height));
  return image;
}

function publish(dir, target, image, install) {
  const temp = join(dir, '.install-' + randomUUID() + '.tmp');
  const fd = openSync(temp, 'wx');
  try {
    try {
      writeFileSync(fd, image);
      fsyncSync(fd);
    } finally {
      closeSync(fd);
    }
    if (install && lstatSync(target, {throwIfNoEntry:false})) throw Error('Already installed');
    renameSync(temp, target);
  } catch (err) {
    unlinkSync(temp);
    throw err;
  }
}

async function main(action, path, ...args) {
  if (!path || args.some(arg => !arg)) throw Error(usage);
  if (action === 'pack' && args.length === 1) return syncApps(directory(path), args[0]);
  if (action === 'usb' && args.length === 2 && args[1] === '--replace')
    return syncApps(directory(path), null, args[0]);
  if (action === 'list' && !args.length) {
    const files = scan(directory(path));
    for (const key of [...files.keys()].sort()) console.log(files.get(key));
    return;
  }
  const install = action === 'install';
  const remove = action === 'remove';
  if (remove ? args.length !== 1 :
      (!install && action !== 'update') || args.length > 2 || !/\.bin$/i.test(args[0]))
    throw Error(usage);
  const name = remove ? args[0] : args[1] ?? basename(args[0]).slice(0, -4);
  checkName(name);
  const image = remove ? null : await validate(args[0]);
  const dir = directory(path, install);
  // Serialize CLI writers on FAT too, where rename can replace an existing file.
  const lock = join(dir, '.library.lock');
  mkdirSync(lock);
  try {
    const existing = scan(dir, name).get(name.toLowerCase());
    if (install && existing) throw Error('Already installed: ' + existing);
    if (!install && !existing) throw Error('Not installed: ' + name);
    const file = existing ?? name + '.bin';
    const target = join(dir, file);
    if (remove) unlinkSync(target);
    else publish(dir, target, image, install);
    console.log(file);
  } finally {
    rmdirSync(lock);
  }
}

try {
  await main(...process.argv.slice(2));
} catch (err) {
  console.error(err.message);
  process.exitCode = 1;
}
