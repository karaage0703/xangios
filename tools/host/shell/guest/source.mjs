// The snapshot is immutable during a request. Check each component before descent.
import { lstatSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { isUtf8 } from 'node:buffer';

export const printable = (s) => !/[\p{C}\p{Z}]/u.test(s.replaceAll(' ', ''));

function locate(root, name, edit) {
  if (typeof name !== 'string' || Array.from(name).length > 256) throw Error('不正な相対パス');
  const parts = !edit && name === '.' ? [] : name.split('/');
  for (const part of parts) {
    if (
      !part ||
      part === '.' ||
      part === '..' ||
      part === '.git' ||
      /[:\\]/.test(part) ||
      !printable(part) ||
      Buffer.byteLength(part) > 200
    )
      throw Error('不正な相対パス');
  }
  let path = root;
  for (let i = 0; i <= parts.length; ++i) {
    if (i) path = join(path, parts[i - 1]);
    const st = lstatSync(path, { throwIfNoEntry: false });
    if (st?.isDirectory()) {
      if (i < parts.length) continue;
      if (edit) throw Error('ディレクトリは編集不可');
      return { path, directory: true };
    }
    if (i && !st) return { missing: true };
    if (i && i === parts.length && st.isFile() && st.nlink === 1) return { path };
    throw Error('リンク・特殊ファイル・不正な親を拒否');
  }
}

export function readGuide(root, name) {
  return readFileSync(locate(root, name, false).path, 'utf8').trimEnd();
}

export function original(root, name) {
  const target = locate(root, name, true);
  return target.missing ? null : readFileSync(target.path);
}

export function checkConflicts(files) {
  for (const name of files.keys()) {
    for (let i = name.indexOf('/'); i !== -1; i = name.indexOf('/', i + 1)) {
      if (files.has(name.slice(0, i))) throw Error('ファイルと親パスが競合');
    }
  }
}

function entries(path) {
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
  return readdirSync(path, { encoding: 'buffer' })
    .sort(Buffer.compare)
    .map((b) => decoder.decode(b))
    .filter((name) => name !== '.git');
}

// Match the source port's JSON separators, including their budget cost.
export function json(value) {
  if (Array.isArray(value)) return '[' + value.map(json).join(', ') + ']';
  if (value && typeof value === 'object') {
    return (
      '{' +
      Object.entries(value)
        .map(([k, v]) => JSON.stringify(k) + ': ' + json(v))
        .join(', ') +
      '}'
    );
  }
  return JSON.stringify(value);
}

export function checkOffset(n) {
  if (!Number.isInteger(n) || n < 0) throw Error('offset は0以上の整数');
}

const PAGE_BYTES = 32000;

export function readPage(root, name, offset = 0, limit = 1100, overlay) {
  checkOffset(offset);
  checkOffset(limit);
  const entry = overlay && Object.hasOwn(overlay, name) ? overlay[name] : undefined;
  const { path, missing, directory } = entry === undefined ? locate(root, name, false) : {};
  if (missing) return { path: name, missing: true };
  let encoding, data;
  if (directory) {
    encoding = 'entries';
    data = entries(path);
    limit = Math.min(limit, 100);
  } else {
    const raw = entry === undefined ? readFileSync(path) : Buffer.from(entry);
    const text = isUtf8(raw) && !raw.includes(0);
    encoding = text ? 'text' : 'base64';
    data = raw.toString(text ? 'utf8' : 'base64');
  }
  const window = [];
  let total = 0;
  for (const item of data) {
    if (total >= offset && window.length < Math.min(limit, PAGE_BYTES)) window.push(item);
    total++;
  }
  // Halve the requested span, including when it exceeds our buffered window.
  let count = Math.min(limit, Math.max(0, total - offset));
  for (;;) {
    const items = window.slice(0, count);
    const page = { path: name, offset, total, [encoding]: directory ? items : items.join('') };
    if (Buffer.byteLength(json(page)) <= PAGE_BYTES) return page;
    count = Math.floor(count / 2);
  }
}
