import { appPort, appSlots } from '../runtime/io.mjs';
import { layout, spriteBase, extent, validateFrame, visibleTiles } from './app-layout.mjs';

// The generated program sees only its private cells and bounded input.
// It cannot read the chat, issue a command or choose a file or model.
export class App {
  constructor(source, slot, program) {
    this.slot = slot;
    this.spec = layout(slot?.source ?? source);
    const { words, sprites } = this.spec;
    this.sprites = sprites;
    this.program = program;
    this.pages = program?.emptyPages();
    this.step = program ? program.bind(source, words) : appPort(source, slot, words);
    this.ram = new Int32Array(words);
    this.event(0);
    if (slot) this.check();
  }

  // Run probes on disposable state before the candidate revision can go live.
  // Inspect the composited image, not the number of drawing commands.
  check() {
    const initial = this.ram;
    const pages = this.pages;
    const pixels = new Int32Array(extent * extent);
    this.draw(pixels, extent, 0, 0);
    // An external agent may operate entirely through the observation cells.
    if (this.slot && pixels.every(pixel => pixel === (initial[28] & 0xffffff)))
      throw Error('アプリの初期画面が空です。背景と異なる色で操作対象を描いてください。');
    // Exercise actual controls even if they lie outside the middle row.
    // Bound the number of probes independently of the size of the program.
    const probes = [null, [80, 160], [240, 160]];
    for (let i = 0; i < initial[31] && probes.length < 7; i++) {
      const at = 256 + 5 * i;
      const [x, y, w, h, color] = initial.subarray(at, at + 5);
      const cx = x + (w >> 1), cy = y + (h >> 1);
      if (cx >= 0 && cx < extent && cy >= 0 && cy < extent &&
          pixels[cy * extent + cx] === (color & 0xffffff)) probes.push([cx, cy]);
    }
    for (let i = 0; this.sprites.size && i < initial[27] && probes.length < 7; i++) {
      const at = spriteBase + 4 * i;
      const [x, y, id, scale] = initial.subarray(at, at + 4);
      for (const [dx, dy, length, color] of this.sprites.get(id).runs) {
        const px = x + dx * scale + (length * scale >> 1), py = y + dy * scale + (scale >> 1);
        if (px >= 0 && px < extent && py >= 0 && py < extent && pixels[py * extent + px] === color) {
          probes.push([px, py]);
          break;
        }
      }
    }
    try {
      for (const tap of probes) {
        this.ram = initial;
        this.pages = pages;
        if (tap) this.event(1, ...tap);
        if (this.ticking) this.event(2);
      }
    } finally {
      this.ram = initial;
      this.pages = pages;
    }
  }

  event(kind, x = 0, y = 0, values) {
    const next = this.ram.slice();
    next.set([kind, x, y], 24);
    const { action } = this.spec;
    if (kind === 3) {
      if (!action || !Array.isArray(values) || values.length !== action.end - action.start ||
          !values.every(n => Number.isInteger(n) && n === (n | 0)))
        throw Error('アプリの操作データが不正です。');
      next.set(values, action.start);
    }
    const pages = this.program ? this.program.execute(next, this.pages) : this.step(next);
    if (kind === 3) next.fill(0, action.start, action.end);
    validateFrame(this.spec, next);
    this.ram = next;
    this.pages = pages;
  }

  get ticking() { return this.ram[30] === 1; }
  get score() { return this.ram[29]; }

  // Clip each row to the square surface, including negative positions.
  draw(pixels, stride, leftEdge = 40, topEdge = 64) {
    const fill = (x, y, w, h, color) => {
      const left = Math.max(0, x), right = Math.min(extent, x + w);
      if (left >= right) return;
      const bottom = Math.min(extent, y + h);
      for (let row = Math.max(0, y); row < bottom; ++row) {
        const start = (row + topEdge) * stride + leftEdge;
        pixels.fill(color & 0xffffff, start + left, start + right);
      }
    };
    fill(0, 0, extent, extent, this.ram[28]);
    visibleTiles(this.spec, this.ram, fill);
    for (let i = 0; i < this.ram[31]; i++) {
      const at = 256 + i * 5;
      fill(...this.ram.subarray(at, at + 5));
    }
    if (!this.sprites.size) return;
    for (let i = 0; i < this.ram[27]; i++) {
      const at = spriteBase + 4 * i;
      const [x, y, id, scale] = this.ram.subarray(at, at + 4);
      for (const [dx, dy, length, color] of this.sprites.get(id).runs)
        fill(x + dx * scale, y + dy * scale, length * scale, scale, color);
    }
  }
}

// Each terminal owns a set of independent app states. Switching between
// already checked programs changes only the next event's destination.
export class Apps {
  constructor() {
    this.entries = new Map();
    for (const slot of appSlots) {
      if (slot.installed) this.entries.set(slot.index, new App(null, slot));
    }
  }

  latest(records) {
    const apps = [...this.entries.values()];
    for (const [, info] of records) {
      const app = apps.find(a => info.paths.includes(a.slot.name));
      if (app) return app;
    }
    return apps[0];
  }

  list() {
    return [...this.entries.values()].map(({ slot }) =>
      '/app ' + slot.index + '  ' + (slot.title || slot.name)).join('\n') || 'まだアプリはありません。';
  }
}
