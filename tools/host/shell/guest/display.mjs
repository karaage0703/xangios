// Compose the SUBLEQ display surfaces and translate pointer coordinates
// back to the surface that drew the controls.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { crc32, deflateSync } from 'node:zlib';
import { run, meta, getText, putText, root, rom, isPortable } from '../runtime/io.mjs';

const providerNames = { codex: 'Codex', muse: 'Muse', claude: 'Claude', 'muse-cloud': 'muse.ai' };
const d = meta.d;
const read = (file) => readFileSync(join(root, file));

function chunk(tag, payload) {
  const data = Buffer.allocUnsafe(12 + payload.length);
  data.writeUInt32BE(payload.length);
  data.write(tag, 4, 4, 'ascii');
  payload.copy(data, 8);
  data.writeUInt32BE(crc32(data.subarray(4, -4)), data.length - 4);
  return data;
}

// Left and right are windows on the same terminal. All input coordinates
// are in the composite framebuffer, including the transparent keyboard port.
const desktop = { width: 960, left: 40, right: 520, top: 70, height: 600 };

function png(pixels, width = d.width) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width);
  header.writeUInt32BE(d.height, 4);
  header.set([8, 2], 8);
  const rows = Buffer.allocUnsafe(d.height * (1 + 3 * width));
  let src = 0,
    out = 0;
  for (let y = 0; y < d.height; y++) {
    rows[out++] = 0;
    for (let x = 0; x < width; x++) {
      const rgb = pixels[src++];
      rows[out++] = rgb >>> 16;
      rows[out++] = rgb >>> 8;
      rows[out++] = rgb;
    }
  }
  return Buffer.concat([
    Buffer.from('89504e470d0a1a0a', 'hex'),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(rows, { level: 2 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

function skin(ram, text) {
  ram.set(d.ranges, d.printable);
  ram.set(d.literals, d.scenes);
  for (const [i, label] of d.imeLabels.entries()) putText(ram, 660 + i * 4, label);
  putText(ram, d.suggestions + 40, d.suggestionHint);
  putText(ram, d.suggestions + 312, d.followupHint);
  putText(ram, d.suggestions + 352, d.writingHint);
  putText(ram, d.suggestions + 120, d.selectionHint);
  putText(ram, d.suggestions + 160, d.preeditHint);
  for (const [i, label] of d.modeLabels.entries()) putText(ram, d.suggestions + 200 + i * 16, label);
  if (!isPortable) {
    ram[30] = meta.samples ? 1 : 0;
    run('d_theme', ram);
    return;
  }
  const json = text ?? new TextDecoder('utf-8', { fatal: true }).decode(
    read('tools/host/external/skin.json')
  );
  // Keep JSON integer and float tokens distinct at the int32 port.
  const data = JSON.parse(json, (key, value, context) =>
    key === 'radius' && typeof value === 'number' && !/^-?\d+$/.test(context.source) ? null : value
  );
  if (!Number.isInteger(data?.radius) || data.radius !== (data.radius | 0))
    throw Error('integer radius port');
  ram[24] = data.radius;
  let pos = d.strings;
  for (const [i, key] of ['name', 'brand', 'prompt'].entries()) {
    if (typeof data[key] !== 'string') throw Error('skin text port');
    ram[100 + i] = pos;
    pos += 1 + putText(ram.subarray(0, d.font), pos, data[key]);
  }
  for (const [i, key] of ['style', ...d.colors].entries()) {
    const addr = i === 0 ? 28 : 40 + 8 * (i - 1);
    if (typeof data[key] !== 'string') throw Error('skin string port');
    const text = Array.from(data[key], (c) => c.codePointAt(0));
    ram[addr] = text.length;
    ram.set(text.slice(0, i === 0 ? 8 : 7), addr + 1);
  }
}

function installFont(ram, bytes) {
  new Uint8Array(ram.buffer, 4 * d.font).set(bytes);
  const base = d.font + d.bmp;
  for (const addr of ram.subarray(d.font, base))
    if (addr < base || addr > d.font + bytes.length / 4 - d.block || (addr - base) % d.block)
      throw Error('invalid glyph pointer');

  // Supply the two RGB planes of the alpha lookup ROM. The painter
  // decodes and tints each distinct glyph on first use, including aliases.
  ram.set(d.levels[0], 96000);
  ram.set(d.levels[1], 96256);
  ram[96512] = d.font + bytes.length / 4;
}

export class Display {
  constructor(skinText) {
    const bytes = readFileSync(join(rom, 'font.rom'));
    const words = bytes.length / 4;
    if (words < d.bmp + d.block || (words - d.bmp) % d.block) throw Error('invalid font ROM size');
    const offset = d.font + words + (words - d.bmp) / d.block;
    const ram = (this.ram = new Int32Array(offset + d.input + 28));
    ram[96520] = offset;
    skin(ram, skinText);
    if (meta.samples) {
      const art = read('assets/panel_art.bin');
      if (art.length !== d.blank - d.art) throw Error('LCD atlas size');
      const lcd = ram.subarray(offset);
      lcd[1] = art.length;
      lcd.set(art, d.art);
      lcd.fill(-1, d.blank, d.input);
      ram.set(art.subarray(0, 512), d.indices);
    }
    run('d_boot', ram);
    this.prompt = getText(ram, 66850);
    installFont(ram, bytes);
  }

  blankHistory() {
    const ram = this.ram;
    ram[d.history + 26] = 1;
    ram[d.history + meta.t.first] = 0;
    ram[d.history + meta.t.first + meta.t.answer - meta.t.question] = 0;
  }

  appPanel(app) {
    // Reuse the trusted source header and back button. Only the square
    // below it is writable by the app's drawing port.
    const ram = this.ram;
    ram[64] = 2;
    ram[25] = ram[d.preview] = ram[27] = ram[28] = 0;
    this.blankHistory();
    const label = app.slot ? 'APP ' + app.slot.index : 'MY APP';
    putText(ram, d.draft, label + '    SCORE ' + app.score);
    putText(ram, d.hint, '< 戻る');
    run('d_scene', ram);
    app.draw(ram.subarray(d.fb), d.width);
  }

  render(s, preedit = '') {
    const { ram } = this;
    const t = s.console;
    ram.set(
      [
        Number(t.pending !== null),
        s.scroll,
        s.monitor,
        ...t.span,
        ...t.ime_status,
        Number(t.selected),
        t._edit.suffix,
      ],
      24
    );
    ram.set(t.frame, d.state);
    ram.set(t._edit.boundaries.slice(0, 3), 35);
    ram.set(t.history.subarray(0, d.clear), d.history);
    putText(ram.subarray(0, d.reply), d.draft, t.draft);
    putText(ram.subarray(0, d.hint), d.reply, t.reply);
    putText(ram.subarray(0, d.error), d.hint, t.hint);
    putText(ram.subarray(0, d.reading), d.error, t.error);
    ram.set(t._edit.reading, d.reading);
    // Keep uncommitted predictions out of the terminal's selectable list.
    const suggestions = preedit ? t.predict(preedit) : t.suggestions;
    ram.set([suggestions.length, t.suggestion], d.suggestions);
    ram[d.suggestions + 35] = +t.ai;
    ram[d.suggestions + 36] = +(suggestions === t.followups);
    ram[d.suggestions + 37] = +!!t.streaming;
    const input = t.request(preedit);
    const status = !input || suggestions.length ? 0 :
      t.matches(input) ? 2 : t.waitingTab ? 3 : 1;
    ram[d.suggestions + 38] = status;
    const offline = s.provider === 'none';
    ram[d.suggestions + 39] = +offline;
    putText(ram, d.suggestions + 216, d.modeLabels[1]);
    putText(ram, d.suggestions + 232, offline ? 'AI なし    ' + (meta.samples && !s.player ? '/panel' : '/apps') + ' でアプリ一覧' :
      providerNames[s.provider] ?? 'Codex');
    putText(ram, d.suggestions + 368, status ? d.completionStatus[status - 1] : '');
    for (const [i, suffix] of suggestions.entries()) {
      // The displayed prefix must agree with the text accepted by Enter.
      const { base } = t.completionContext(preedit, suffix);
      putText(ram, d.suggestions + 256 + 11 * i, base.length <= 10 ? base : '');
      putText(ram, d.suggestions + 2 + 11 * i, suffix);
    }
    putText(ram.subarray(0, d.preview + 641), d.preview, preedit);
    if (this.prompt === '/panel でサンプル一覧')
      putText(ram, 66850, s.player?.catalog ? '/apps でアプリ一覧' : s.player ? '/app でアプリを開く' : offline ? '例  /calc 80-12+3' : s.wide ? '何をしましょうか？' : this.prompt);
    ram[64] = 0;
    if (!s.wide && s.app && !s.source) {
      // Reserve the chat keyboard and mode tabs even on a fresh page.
      ram[d.state + 128] = ram[d.reply] = ram[26] = 0;
      this.blankHistory();
    }
    if (s.wide) {
      // Do not let a running app or its reply overlay the conversation.
      ram[d.state + 128] = ram[d.reply] = ram[26] = 0;
      // Keep code in the right pane without changing the actual transcript.
      const { first, step, answer, question } = meta.t;
      for (let i = 0; i < t.history[26]; i++) {
        const at = d.history + first + step * i;
        const query = getText(ram, at);
        if (/^\/source(?: |$)/.test(query) && getText(ram, at + answer - question).includes('\n'))
          putText(ram, at + answer - question, 'ソースを開きました。');
      }
    }
    run('d_scene', ram);
    s.scroll = ram[42];
    s.hits = Array.from(ram.subarray(46, 50));
    s.ime_keys = Array.from(ram.subarray(50, 55));
    s.input_rect = [ram[44], ram[47], ram[45], ram[46]];
    if (!s.wide) {
      if (!s.app || s.source) return png(ram.subarray(d.fb));
      const pixels = ram.slice(d.fb, d.fb + d.width * d.height);
      this.appPanel(s.app);
      pixels.set(ram.subarray(d.fb, d.fb + 400 * d.width));
      return png(pixels);
    }

    const { width, left, right, top, height } = desktop;
    const pixels = new Int32Array(width * d.height).fill(ram[88]);
    const copy = (x, y, rows) => {
      for (let row = 0, src = d.fb; row < rows; row++, src += d.width)
        pixels.set(ram.subarray(src, src + d.width), (row + y) * width + x);
    };
    copy(left, 0, d.height);
    s.input_rect[0] += left;
    s.input_rect[2] += left;
    for (let y = 24; y < d.height - 24; y++) pixels[y * width + width / 2] = ram[93];

    // Reuse the same glyph cache and display programs. Only the left
    // pane owns the keyboard. The second pass cannot move its caret.
    ram[d.preview] = ram[d.draft] = ram[27] = ram[28] = 0;
    if (s.source || (!s.app && s.appList)) {
      // The small build has no sample LCD. Show the installed app commands
      // in the text pane without entering source mode or changing history.
      ram[64] = 2;
      ram[25] = s.source?.scroll ?? 0;
      ram[d.history + 26] = 1;
      ram[d.history + meta.t.first] = 0;
      putText(ram, d.draft, s.source?.name ?? '/apps');
      putText(ram, d.history + meta.t.first + meta.t.answer - meta.t.question, s.source?.text ?? s.appList);
      putText(ram, d.hint, s.source ? '< 戻る' : 'アプリ');
      run('d_scene', ram);
      if (s.source) s.source.scroll = ram[42];
    } else if (s.app) {
      this.appPanel(s.app);
    } else {
      ram[64] = 1;
      ram[26] = s.monitor;
      ram.set((s.menu ?? t).frame, d.state);
      run('d_scene', ram);
      s.right = { hits: [d.height, d.height, ram[48], ram[49]], ime_keys: [0, 0, 0, 0, 0] };
    }
    copy(right, top, height);
    return png(pixels, width);
  }

  tap(s, x, y) {
    const { ram } = this;
    const right = s.wide && x >= desktop.right;
    if (right) {
      x -= desktop.right;
      y -= desktop.top;
      if (x >= d.width || y < 0 || y >= desktop.height) return {};
      if (s.preedit) return {};
      if (s.source) {
        if (x < 100 && y < 50) {
          s.source = null;
          s.console.reply = '';
        }
        return {};
      }
      if (!s.app && s.appList) return {};
    } else if (s.wide) {
      x -= desktop.left;
      if (x < 0 || x >= d.width) return {};
    }
    if (s.app && !s.source && (right || (!s.wide && y < 400))) {
      if (x < 100 && y < 50 && y >= 0) s.app = null;
      if (x >= 40 && x < 360 && y >= 64 && y < 384) return { app: [x - 40, y - 64] };
      return {};
    }
    const pane = right ? s.right : s;
    ram.set(pane.hits, 46);
    ram.set(pane.ime_keys, 50);
    ram[26] = s.monitor;
    ram[d.preview] = +!!s.preedit;
    ram.set([x, y], 80);
    run('d_touch', ram);
    s.monitor = ram[26];
    const [lx, ly, action, key] = ram.subarray(82, 86);
    return { action, lx, ly, key, launch: right && s.menu && action === 1 };
  }
}
