// One immutable set of source revisions per app. Only numeric IDs cross the
// VM boundary. Filenames here belong to the launcher's private snapshot.
import { closeSync, openSync, readFileSync, readSync } from 'node:fs';
import { join } from 'node:path';
import { endianness } from 'node:os';
import { appLimits as limits } from '../runtime/app-limits.mjs';
import { appPort, assembleTable, modulePort } from '../runtime/io.mjs';

const pageBytes = limits.pageWords * 4;
const directoryWidth = 512;
const mailbox = 576; // After the 64 five-word rectangles, before the sprite list.

export function moduleImage(source) {
  if (/^[ \t]*#[ \t]*@(state|action|observe|tilemap|sprite|memory)\b/m.test(source))
    throw Error('アプリの宣言は入口だけに置いてください。');
  return assembleTable(Buffer.from(source));
}

function initialPage({ directory, dataBytes }, id) {
  const offset = id * pageBytes;
  const data = new Int32Array(limits.pageWords);
  if (offset >= dataBytes) return data;
  const bytes = Buffer.from(data.buffer);
  const fd = openSync(join(directory, 'data.bin'), 'r');
  try {
    const size = Math.min(pageBytes, dataBytes - offset);
    for (let n = 0; n < size;) {
      const count = readSync(fd, bytes, n, size - n, offset + n);
      if (!count) throw Error('データの読み込みに失敗しました。');
      n += count;
    }
  } finally {
    closeSync(fd);
  }
  if (endianness() !== 'LE') bytes.swap32();
  return data;
}

// Two sparse levels bound the amount of metadata copied per write. A
// checkpoint is a single reference, including for an unpopulated 1 GiB map.
class Pages {
  constructor(previous) {
    this.rows = new Map(previous?.rows);
    this.count = previous?.count ?? 0;
  }

  read(bundle, id) {
    return this.rows.get(Math.floor(id / directoryWidth))?.get(id) ?? initialPage(bundle, id);
  }

  write(previous, id, words) {
    const row = Math.floor(id / directoryWidth);
    let cells = this.rows.get(row);
    if (cells === previous.rows.get(row)) {
      cells = new Map(cells);
      this.rows.set(row, cells);
    }
    if (!cells.has(id) && ++this.count > limits.dirtyPages)
      throw Error('変更ページ上限' + limits.dirtyPages + '枚');
    cells.set(id, words.slice());
  }
}

export class Program {
  constructor(bundle, previous) {
    this.bundle = bundle;
    this.edits = new Map(previous?.edits);
    this.cache = new Map(previous?.cache);
    this.entry = previous?.entry;
    this.words = previous?.words;
  }

  emptyPages() { return new Pages(); }

  checkId(id) {
    if (!Number.isInteger(id) || id < 1 || id >= this.bundle.modules.length)
      throw Error('部品番号が範囲外です。');
  }

  source(id) {
    this.checkId(id);
    return this.edits.get(id) ?? readFileSync(join(this.bundle.directory, id + '.xang'), 'ascii');
  }

  revise(id, source) {
    const revision = new Program(this.bundle, this);
    if (id === 0) revision.entry = undefined;
    else {
      this.checkId(id);
      revision.edits.set(id, source);
      revision.cache.delete(id);
      // Validate the edit even if no startup or probe event reaches it.
      revision.port(id, this.words);
    }
    return revision;
  }

  bind(source, words) {
    if (this.words !== undefined && this.words !== words)
      throw Error('アプリの部品間でメモリの大きさが異なります。');
    this.words = words;
    this.entry ??= appPort(source, null, words);
    return this.entry;
  }

  port(id, words) {
    this.checkId(id);
    let step = this.cache.get(id);
    if (step) this.cache.delete(id);
    else {
      step = modulePort(moduleImage(this.source(id)), words);
      if (this.cache.size >= limits.residentModules) this.cache.delete(this.cache.keys().next().value);
    }
    this.cache.set(id, step);
    return step;
  }

  // The entry and all selected modules are one event. Their registers are
  // private, their RAM is shared and they cannot reset the event budget.
  execute(ram, previous) {
    const boot = ram[24] === 0;
    const usage = { boot, transfers: limits.transfers, copies: limits.copyWords,
      instructions: limits.instructions * (boot ? limits.bootFactor : 1) };
    let pages = previous, id = 0;
    try {
      for (let n = 0; n < limits.dispatches; n++) {
        ram.fill(0, mailbox, mailbox + 4);
        const step = id ? this.port(id, ram.length) : this.entry;
        step(ram, usage);
        const [next, op, page, start] = ram.subarray(mailbox, mailbox + 4);
        if (op) {
          if ((op !== 1 && op !== 2) || page < 0 || page >= this.bundle.pages ||
              start < 1664 || start > ram.length - limits.pageWords)
            throw Error('ページ操作または範囲が不正です。');
          if (op === 1) ram.set(pages.read(this.bundle, page), start);
          else {
            if (pages === previous) pages = new Pages(previous);
            pages.write(previous, page, ram.subarray(start, start + limits.pageWords));
          }
        }
        if (!next) {
          ram.fill(0, mailbox, mailbox + 4);
          return pages;
        }
        id = next;
      }
      throw Error('部品実行上限' + limits.dispatches + '回');
    } catch (error) {
      const message = error.code ? '読み込み失敗' : error.message;
      throw Error('アプリの部品 ' + id + ' ' + message);
    }
  }
}
