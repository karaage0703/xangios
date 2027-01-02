import {lstatSync, mkdirSync, readdirSync, readSync} from 'node:fs';
import {join, parse, sep} from 'node:path';
import {readRegular} from '../shell/portable/bundle.mjs';
import {maxPackageBytes, validAppName} from '../../player/wasm/runtime.mjs';

export function checkName(name) {
  if (!validAppName(name))
    throw Error('Invalid or reserved app name: ' + name);
}

// Inspect each component before descending, including parents of a new library.
export function directory(path, create = false) {
  const {root} = parse(path);
  let dir = root || '.';
  for (const part of path.slice(root.length).split(sep)) {
    if (!part || part === '.') continue;
    dir = join(dir, part);
    if (create && !lstatSync(dir, {throwIfNoEntry:false})) {
      try { mkdirSync(dir); }
      catch (err) { if (err.code !== 'EEXIST') throw err; }
    }
    if (!lstatSync(dir).isDirectory()) throw Error('Expected directory without links: ' + dir);
  }
  return dir;
}

function regular(stat, path) {
  if (!stat.isFile() || stat.nlink > 1) throw Error('Expected regular file without links: ' + path);
}

export function scan(dir, wanted, strict = true) {
  const files = new Map(), seen = new Set();
  for (const file of readdirSync(dir)) {
    if (!/\.bin$/i.test(file)) continue;
    const name = file.slice(0, -4);
    const key = name.toLowerCase();
    if (wanted && key !== wanted.toLowerCase()) continue;
    try {
      checkName(name);
      regular(lstatSync(join(dir, file)), file);
      if (seen.has(key)) throw Error('Ambiguous app name: ' + name);
      files.set(key, file);
    } catch (error) {
      if (strict) throw error;
      files.delete(key);
    }
    seen.add(key);
  }
  return files;
}

// Hold one immutable version while the directory entry can be replaced.
export function readImage(path) {
  if (lstatSync(path).size > maxPackageBytes) throw Error("Exceeds XAZ4 package limit");
  return readRegular(path, maxPackageBytes, (fd, size) => {
    const image = Buffer.alloc(size);
    for (let offset = 0; offset < size;) {
      const n = readSync(fd, image, offset, size - offset);
      if (!n) throw Error('Incomplete app.');
      offset += n;
    }
    return image;
  });
}
