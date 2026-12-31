import { appPort, appSlots } from '../runtime/io.mjs';

// The generated program sees only its private cells and three event words.
// It cannot read the chat, issue a command or choose a file or model.
export class App {
  constructor(source, slot) {
    this.slot = slot;
    this.step = appPort(source, slot);
    this.ram = new Int32Array(2048);
    this.event(0);
    if (slot) this.check();
  }

  // Run probes on disposable state before the candidate revision can go live.
  // Inspect the composited image, not the number of drawing commands.
  check() {
    const initial = this.ram;
    const pixels = new Int32Array(320 * 320);
    this.draw(pixels, 320, 0, 0);
    if (pixels.every(pixel => pixel === (initial[28] & 0xffffff)))
      throw Error('アプリの初期画面が空です。背景と異なる色で操作対象を描いてください。');
    // Exercise actual controls even if they lie outside the middle row.
    // Bound the number of probes independently of the size of the program.
    const probes = [null, [80, 160], [240, 160]];
    for (let i = 0; i < initial[31] && probes.length < 7; i++) {
      const at = 256 + 5 * i;
      const [x, y, w, h, color] = initial.subarray(at, at + 5);
      const cx = x + (w >> 1), cy = y + (h >> 1);
      if (cx >= 0 && cx < 320 && cy >= 0 && cy < 320 &&
          pixels[cy * 320 + cx] === (color & 0xffffff)) probes.push([cx, cy]);
    }
    try {
      for (const tap of probes) {
        this.ram = initial;
        if (tap) this.event(1, ...tap);
        if (this.ticking) this.event(2);
      }
    } finally {
      this.ram = initial;
    }
  }

  event(kind, x = 0, y = 0) {
    const next = this.ram.slice();
    next.set([kind, x, y], 24);
    this.step(next);
    if ((next[30] !== 0 && next[30] !== 1) || next[31] < 0 || next[31] > 64)
      throw Error('アプリの描画指定が不正です。');
    this.ram = next;
  }

  get ticking() { return this.ram[30] === 1; }
  get score() { return this.ram[29]; }

  // Clip each row to the 320-square surface, including negative positions.
  draw(pixels, stride, leftEdge = 40, topEdge = 64) {
    const fill = (x, y, w, h, color) => {
      const left = Math.max(0, x), right = Math.min(320, x + w);
      if (left >= right) return;
      const bottom = Math.min(320, y + h);
      for (let row = Math.max(0, y); row < bottom; ++row) {
        const start = (row + topEdge) * stride + leftEdge;
        pixels.fill(color & 0xffffff, start + left, start + right);
      }
    };
    fill(0, 0, 320, 320, this.ram[28]);
    for (let i = 0; i < this.ram[31]; i++) {
      const at = 256 + i * 5;
      fill(...this.ram.subarray(at, at + 5));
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
