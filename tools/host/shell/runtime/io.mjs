// Physical XSQT device. The guest boot volume is mounted read-only.
// Each edited xang source goes through the OS's own SUBLEQ assembler.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { appLimits, transferLimit } from './app-limits.mjs';
export const root = fileURLToPath(new URL('../../../../', import.meta.url)).replace(/\/$/, '');
export const rom = process.env.XOS_ROM || '/rom';
const device = process.env.XOS_DEVICE || '/device';
export const isPortable = process.env.XOS_PORTABLE === '1';
const portable = isPortable
  ? await import(pathToFileURL(path.resolve(device, 'port.mjs'))) : null;
const execute = portable ? portable.default : createRequire(import.meta.url)(path.resolve(device, 'port.node'));
const read = (name) => fs.readFileSync(path.join(root, name));
const json = (name) => JSON.parse(read(name).toString('utf8'));
export const meta = json('os/ports.json');
const manifest = json('os/programs.json');
export const programNames = Object.freeze(Object.keys(manifest));
const cache = new Map();
const hash = (data) => createHash('sha256').update(data).digest('hex');

export function putText(m, at, value) {
  const text = Array.from(value, (c) => c.codePointAt(0));
  if (at < 0 || at + text.length >= m.length) throw Error('text port');
  m[at] = text.length;
  m.set(text, at + 1);
  return text.length;
}
export function chars(words) {
  let result = '';
  for (let i = 0; i < words.length; i += 4096)
    result += String.fromCodePoint(...words.subarray(i, i + 4096));
  return result;
}
export function getText(m, at) {
  if (at < 0 || at >= m.length || m[at] < 0 || at + m[at] >= m.length) throw Error('text port');
  return chars(m.subarray(at + 1, at + 1 + m[at]));
}

function body(data) {
  const n = data.readUInt32LE(0);
  const bytes = 4 + n * 6;
  if (
    !n ||
    n > 65535 ||
    bytes > data.length ||
    (data.length !== bytes && (data.length !== 4096 || data.subarray(bytes).some(Boolean)))
  )
    throw Error('invalid SUBLEQ length');
  for (let pc = 0; pc < n; pc++) {
    const pos = 4 + pc * 6;
    const target = data.readUInt16LE(pos + 4);
    if (
      data.readUInt16LE(pos) >= 24 ||
      data.readUInt16LE(pos + 2) >= 24 ||
      target <= pc ||
      target > n
    )
      throw Error('invalid SUBLEQ instruction ' + pc);
  }
  return data.subarray(0, bytes);
}

function pack(slots) {
  const header = 12 + 8 * slots.length;
  const buf = Buffer.alloc(header + slots.reduce((n, s) => n + ((s.length + 3) & ~3), 0));
  buf.write('XSQT');
  buf.writeUInt32LE(1, 4);
  buf.writeUInt32LE(slots.length, 8);
  let offset = header;
  for (const [i, slot] of slots.entries()) {
    buf.writeUInt32LE(offset, 12 + 8 * i);
    buf.writeUInt32LE(slot.length, 16 + 8 * i);
    slot.copy(buf, offset);
    offset += (slot.length + 3) & ~3;
  }
  return buf;
}

let seeds;
export function assemble(source) {
  const layout = meta.assembler;
  if (!seeds)
    seeds = ['assemble', 'read', 'emit'].map((id) =>
      pack([body(read('apps/xang/' + id + '.bin'))])
    );
  if (source.length > layout.limit || source.some((c) => c > 127))
    throw Error('xang requires bounded ASCII');
  const m = new Int32Array(layout.words);
  m[layout.size] = source.length;
  m.set(source, layout.src);
  const status = execute(
    seeds[0],
    m,
    64,
    seeds.slice(1),
    new Uint32Array([0, m.length, 10000000, 0, layout.size, 1200000])
  );
  const count = m[25];
  if (status || count < 1 || count > 65535)
    throw Error('xang line ' + m[layout.line] + ', SUBLEQ status ' + status);
  const out = Buffer.alloc(4 + 6 * count);
  out.writeUInt32LE(count);
  for (let i = 0; i < 3 * count; i++) out.writeUInt16LE(m[layout.out + i], 4 + 2 * i);
  return body(out);
}

// Build the same XSQT format for external xang programs on a board.
export function assembleTable(source) {
  return pack([assemble(source)]);
}

// Names and call numbers belong to this disk. Nothing is renumbered when
// a different app is selected. The template hash identifies an unused entry.
export const appSlots = programNames.filter(id => manifest[id].app).map(id => {
  const name = 'os/' + id + '.xang';
  const source = read(name);
  const title = /^# +([A-Za-z0-9][A-Za-z0-9 _-]{0,19})\r?\n/.exec(source.toString('ascii'))?.[1];
  return Object.freeze({ id, name, title, source: source.toString('ascii'), index: manifest[id].app,
    installed: !!manifest[id].source && hash(source) !== manifest[id].source });
});

function bindings(stages, words) {
  const images = stages.map(([key]) => load(key));
  const windows = new Uint32Array(
    stages.flatMap(([, offset, count, budget]) => {
      const start = offset < 0 ? words + offset : offset;
      return [start, count ?? words - start, budget];
    })
  );
  return [images, windows];
}

// Restrict every device call to private app memory.
export const defaultAppWords = appLimits.defaultWords;
export function appPort(source, slot, words = defaultAppWords) {
  if (!Number.isInteger(words) || words < defaultAppWords || words > appLimits.maxWords)
    throw stopped(true, '@memory 範囲外 ' + defaultAppWords + '〜' + appLimits.maxWords + 'セル');
  try {
    return prepareApp(slot ? load(slot.id) : assembleTable(Buffer.from(source)), slot, words);
  } catch (error) {
    const line = /^xang line (\d+), SUBLEQ status -?\d+$/.exec(error.message);
    throw stopped(true, '命令表の準備失敗' + (line ? '・行' + line[1] : ''));
  }
}

function stopped(boot, reason) {
  return Error('アプリの実行を停止（' + (boot ? '起動' : '通常') + '・' + reason + '）');
}

// The portable shell assembles individual modules from its private snapshot.
export function modulePort(image, words) {
  if (!portable || !Number.isInteger(words) || words < defaultAppWords || words > appLimits.maxWords)
    throw stopped(true, '部品のメモリ不正');
  return prepareApp(image, null, words);
}

function prepareApp(image, slot, words) {
  const codeSize = table => table.readUInt32LE(table.readUInt32LE(12));
  const size = codeSize(image);
  const copyLimit = appLimits.copyWords;
  const stages = manifest[slot?.id ?? 'app']?.stages;
  const args = stages ? bindings(stages, words) : [];
  const step = portable ? portable.bindApp(image, words, ...args)
    : (ram, fuel, copies) => execute(image, ram, fuel, ...args, copies);
  const leaf = stages ? Math.max(...stages.map(([, , , budget], i) => budget * codeSize(args[0][i]))) : 0;
  const normal = transferLimit(size, leaf, false), startup = transferLimit(size, leaf, true);
  return (ram, usage) => {
    const boot = usage ? usage.boot : ram?.[24] === 0;
    const fuel = usage ? Math.min(usage.transfers, Math.floor(usage.instructions / size))
      : boot ? startup : normal;
    if (!fuel) throw stopped(boot, '残り予算不足・転送上限0回');
    if (!(ram instanceof Int32Array) || ram.length !== words) throw stopped(boot, 'メモリ不正');
    let status;
    try {
      const before = usage?.transfers;
      status = step(ram, fuel, usage ? usage.copies : copyLimit, usage);
      if (usage && !status) usage.instructions -= (before - usage.transfers) * size;
    } catch {
      throw stopped(boot, '実行器エラー');
    }
    if (!status) return;
    const reason = status < 0 ? '部品転送上限' + stages[-status - 1][3] + '回' :
      [null, 'メモリ不正', '命令表不正', '制御エラー', '拒否', '範囲外',
       '部品エラー', '転送上限' + fuel + '回', 'コピー語数上限' + copyLimit + '語'][status];
    throw stopped(boot, reason);
  };
}

function load(id) {
  if (cache.has(id)) return cache.get(id);
  if (!Object.hasOwn(manifest, id) || !/^[a-zA-Z0-9_]+$/.test(id))
    throw Error('unknown SUBLEQ device image ' + id);
  const entry = manifest[id];
  let raw;
  if (entry.source || !fs.existsSync(path.join(root, 'os', id + '.bin'))) {
    const src = read('os/' + id + '.xang');
    if (hash(src) !== entry.source) raw = assemble(src);
  }
  const slots = [raw || body(read('os/' + id + '.bin')), ...entry.slots.map((p) => body(read(p)))];
  const table = pack(slots);
  cache.set(id, table);
  return table;
}

export function checkImages() {
  // Boot also checks cold paths so a broken editor can be rolled back.
  for (const id of Object.keys(manifest)) {
    try {
      load(id);
      for (const [target] of manifest[id].stages ?? []) {
        load(target);
        if (manifest[target].stages) throw Error('nested stage ' + target);
      }
    } catch (e) {
      throw Error(id + ': ' + e.message);
    }
  }
}
export function run(id, ram, fuel = 1000000) {
  const image = load(id);
  const stages = manifest[id].stages;
  const status = stages ? execute(image, ram, fuel, ...bindings(stages, ram.length))
    : execute(image, ram, fuel);
  if (status) throw Error(id + ' SUBLEQ status ' + status);
  return ram;
}
