import fs from 'node:fs';
import { dirname, extname, join, resolve } from 'node:path';
import { appLimits } from '../runtime/app-limits.mjs';

const { O_RDONLY, O_NONBLOCK, O_NOFOLLOW } = fs.constants;
const keys = new Set(['version', 'entry', 'modules', 'pages', 'data']);

// Check before opening devices, then recheck the opened file and bound every
// read by the original size. A final byte probes for growth even at size zero.
export function readRegular(path, limit, consume) {
  const before = fs.lstatSync(path);
  if (!before.isFile() || before.nlink !== 1 || before.size > limit)
    throw Error('Expected a regular file within the size limit, without links.');
  const fd = fs.openSync(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW);
  try {
    const check = () => {
      const stat = fs.fstatSync(fd);
      if (!stat.isFile() || stat.nlink !== 1 || stat.dev !== before.dev ||
          stat.ino !== before.ino || stat.size !== before.size || stat.ctimeMs !== before.ctimeMs)
        throw Error('Bundle file changed while reading.');
    };
    check();
    const result = consume(fd, before.size);
    if (fs.readSync(fd, Buffer.alloc(1), 0, 1)) throw Error('Bundle file grew while reading.');
    check();
    return result;
  } finally {
    fs.closeSync(fd);
  }
}

function readExact(fd, buffer) {
  for (let offset = 0; offset < buffer.length;) {
    const count = fs.readSync(fd, buffer, offset, buffer.length - offset);
    if (!count) throw Error('Bundle file ended early.');
    offset += count;
  }
  return buffer;
}

function readSource(path) {
  return readRegular(path, appLimits.sourceBytes, (fd, size) => {
    const bytes = readExact(fd, Buffer.alloc(size));
    if (!size || bytes.some(c => !c || c > 127))
      throw Error('Expected non-empty ASCII source without NUL.');
    return bytes;
  });
}

function copyData(path, destination, pages) {
  return readRegular(path, pages * appLimits.pageWords * 4, (fd, size) => {
    if (size % 4) throw Error('Expected whole Int32LE words.');
    const buffer = Buffer.alloc(Math.min(size, 1024 * 1024));
    const output = fs.openSync(destination, 'wx', 0o600);
    try {
      for (let offset = 0; offset < size; offset += buffer.length) {
        const chunk = buffer.subarray(0, size - offset);
        fs.writeFileSync(output, readExact(fd, chunk));
      }
      return size;
    } finally {
      fs.closeSync(output);
    }
  });
}

function member(name, suffix) {
  if (typeof name !== 'string' || !/^[A-Za-z0-9_-][A-Za-z0-9_.-]*$/.test(name) ||
      extname(name) !== suffix || /^(con|prn|aux|nul|com[0-9]|lpt[0-9])\./i.test(name))
    throw Error('Expected a safe local ' + suffix + ' filename.');
}

function manifest(path) {
  if (extname(path) !== '.xapp') throw Error('Expected a .xapp file.');
  const text = readRegular(path, 128 * 1024, (fd, size) =>
    new TextDecoder('utf-8', { fatal: true }).decode(readExact(fd, Buffer.alloc(size))));
  const spec = JSON.parse(text);
  if (spec?.version !== 1 || Object.keys(spec).some(key => !keys.has(key)))
    throw Error('Invalid bundle version or field.');
  // JSON.parse keeps only the last duplicate. In this flat schema each
  // colon outside a string must correspond to one distinct top-level key.
  const fields = text.replace(/"(?:[^"\\]|\\.)*"/g, '').split(':').length - 1;
  if (fields !== Object.keys(spec).length) throw Error('Duplicate bundle field.');
  const { entry, modules = [], pages = 0, data } = spec;
  if (!Array.isArray(modules) || modules.length >= appLimits.maxModules)
    throw Error('Invalid bundle module list.');
  if (!Number.isInteger(pages) || pages < 0 || pages > appLimits.maxPages)
    throw Error('Invalid bundle page count.');
  const names = [entry, ...modules];
  for (const name of names) member(name, '.xang');
  if (new Set(names.map(name => name.toLowerCase())).size !== names.length)
    throw Error('Duplicate bundle source.');
  if (data !== undefined) member(data, '.xdata');
  return { modules: names, pages, data };
}

export function loadBundle(path, lab) {
  const { modules, pages, data } = manifest(path);
  const root = fs.realpathSync.native(dirname(path));
  const app = readSource(join(root, modules[0]));
  const directory = fs.mkdtempSync(resolve(lab, 'bundle-'));
  try {
    for (let i = 1; i < modules.length; i++) {
      const bytes = readSource(join(root, modules[i]));
      fs.writeFileSync(join(directory, i + '.xang'), bytes, { flag: 'wx', mode: 0o600 });
    }
    const dataBytes = data === undefined ? 0 :
      copyData(join(root, data), join(directory, 'data.bin'), pages);
    return { app, bundle: { directory, modules, pages, dataBytes } };
  } catch (error) {
    fs.rmSync(directory, { recursive: true, force: true });
    throw error;
  }
}
