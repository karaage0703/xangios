// Synchronous device adapter. All per-tab state lives outside shared IME scratch.
import { createHash, randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { run, meta, putText, getText, rom } from '../runtime/io.mjs';
import { completionContext } from './prediction.mjs';

const t = meta.t;
// Transport errors enter the terminal as generic, busy, invalid, timeout or offline.
const errors = new Map([
  [429, 1],
  [502, 2],
  [504, 3],
  [-1, 3],
  [-2, 4],
]);
let keyboard;

function keyboardPort() {
  if (!keyboard) {
    const data = readFileSync(join(rom, 'words.rom'));
    const digest = readFileSync(join(rom, 'words.sha256'), 'ascii').trim();
    if (
      data.length % 4 ||
      data.length <= t.matrix * 4 ||
      createHash('sha256').update(data).digest('hex') !== digest
    ) {
      throw new Error('keyboard dictionary');
    }
    const words = data.length / 4;
    const ram = new Int32Array(t.dict + words);
    ram.set(t.roman, t.table);
    ram.set(new Int32Array(data.buffer, data.byteOffset, words), t.dict);
    keyboard = { ram };
  }
  // Only scratch is writable in the four keyboard programs. No callback or
  // await occurs between clearing this window and copying out the results.
  keyboard.ram.fill(0, 0, t.table);
  keyboard.ram.fill(0, t.dict, t.dict + t.scratch);
  return keyboard;
}

function scalar(value, lo, hi) {
  if (!Number.isInteger(value) || value < lo || value > hi) {
    throw new RangeError('keyboard input');
  }
}

function validText(value) {
  return typeof value === 'string' && value.isWellFormed() && !value.includes('\0');
}

export function accepted(value, limit) {
  if (!validText(value)) return false;
  const ram = new Int32Array(27 + limit);
  ram[24] = limit;
  // Report oversize input without copying it outside the device window.
  ram[26] = [...value].length;
  if (ram[26] <= limit) putText(ram, 26, value);
  return Boolean(run('t_text', ram)[25]);
}

function read(ram, at, n) {
  return String.fromCodePoint(...ram.subarray(at, at + n));
}

function port(id, values, size = 36) {
  const ram = new Int32Array(size);
  ram.set(values, 24);
  return run(id, ram);
}

export class Terminal {
  constructor() {
    this.state = new Int32Array(1024);
    this.history = new Int32Array(t.session);
    this.frame = this._frame(this.state);
    this.pending = this.extension = null;
    this.error = this.reply = '';
    this.ai = true;
    this._edit = { jp: 1 };
    this._reset();
  }

  _frame(state) {
    const ram = new Int32Array(8192);
    ram.set(state);
    ram.set(t.rom, t.romAt);
    for (const id of t.frames) run(id, ram);
    return ram;
  }

  _field(name) {
    return getText(this.frame, t.fields[name]);
  }

  // Export committed SUBLEQ outputs, never the draft, history or guest RAM.
  snapshot() {
    const m = this.state;
    const app = ['home', 'lights', 'lines', 'rise', 'calc', null, 'panel'][m[128]];
    const state = { app, result: this._field('result'), status: m[135] };
    if (app === 'lines' || app === 'lights') {
      state.board = Array.from(m.subarray(200, 209));
      state.outcome = m[197];
      state.moves = m[199];
      if (app === 'lines') state.turn = m[209];
    } else if (app === 'calc') {
      state.value = m[197];
    } else if (app === 'rise') {
      state.current = m[200];
      state.score = m[202];
    }
    return state;
  }

  _record(event, state, question = '', answer = '') {
    const ram = this.history.slice();
    ram.set([event, state[129]], 24);
    putText(ram.subarray(0, t.answer), t.question, question);
    putText(ram.subarray(0, t.question + t.step), t.answer, answer);
    return run('t_session', ram);
  }

  _session(event, state, question, answer) {
    this.history = this._record(event, state, question, answer);
    this.followups = null;
    this.prediction = null;
  }

  // Draw a disposable view. Failed or interrupted turns keep the original
  // draft and all six history slots, even after several partial frames.
  preview(text) {
    if (!this.pending || !accepted(text, 1200)) throw Error('invalid partial');
    const view = Object.create(this);
    view.history = this._record(1, this.state, this.pending.今回, text);
    view.streaming = true;
    view.reply = text;
    view.draft = '';
    view.span = [0, 0];
    view.dismissSuggestions();
    return view;
  }

  _turns() {
    scalar(this.history[26], 0, 6);
    return Array.from({ length: this.history[26] }, (_, i) => {
      const at = t.first + i * t.step;
      const question = getText(this.history, at);
      const answer = getText(this.history, at + t.answer - t.question);
      if (!accepted(question, 640) || !accepted(answer, 1200)) throw Error('history');
      return [question, answer];
    });
  }

  _signal(event, answer = 1, status = 0, draft = this.draft) {
    const ram = new Int32Array(97 + draft.length);
    ram.set(
      [
        event,
        this.state[128],
        Number(this.pending !== null),
        0,
        0,
        1,
        0,
        answer,
        0,
        this.history[26],
      ],
      80
    );
    ram[95] = errors.get(status) ?? 0;
    putText(ram, 96, draft);
    return run('t_signal', ram);
  }

  _operate(event, x = 0, y = 0, prompt = '', question = null) {
    const value = prompt.normalize('NFKC').toLowerCase();
    const ram = new Int32Array(8194 + t.rom.length);
    ram.set(t.rom, 8194);
    ram.set(this.state);
    ram.fill(0, 24, 128);
    ram.set([randomInt(1, 10), event, x, y], 131);
    ram[1024] = Number(question !== null);
    putText(ram, 1026, value);
    run('t_operation', ram);
    if (!ram[8193]) {
      this.error = t.inputErrors[2];
      return;
    }
    const work = ram.slice(0, 1024);
    const frame = ram.slice(0, 8192);
    this._session(ram[8193], work, question ?? '', getText(frame, t.fields.result));
    this.state = work;
    this.frame = frame;
    this.reply = '';
    this.error = this._field('error');
    if (ram[8192]) this._reset();
  }

  event(event, x = 0, y = 0) {
    scalar(event, 1, 5);
    const request = port('t_event', [event, Number(this.pending !== null)])[26];
    switch (request) {
      case 0:
        return;
      case 3:
        if (this._signal(request)[90] === 4) {
          this._session(4, this.state);
          this.error = this.reply = '';
          this._reset();
        }
        return;
      case 2:
        if (this._signal(request)[90] !== 3) return;
    }
    this._operate(event, x, y);
  }

  _hint(code) {
    this.hint = t.hints[port('t_hint', [this._edit.jp, this._edit.phase, code])[27]];
  }

  _reset() {
    this.suppressed = false;
    this.dismissSuggestions();
    this.selected = false;
    this.draft = '';
    this.span = [0, 0];
    this.nth = this.total = 0;
    this._edit = {
      jp: this._edit.jp,
      phase: 0,
      base: '',
      suffix: 0,
      raw: '',
      shown: '',
      focus: 0,
      choices: [],
      boundaries: [],
      reading: [],
      direct: 0,
    };
    this._hint(0);
    this.suggestions = this.predict();
  }

  get ime_status() {
    return [this._edit.jp, this._edit.phase, this.nth, this.total];
  }

  dismissSuggestions() {
    this.waitingTab = 0;
    this.suggestions = [];
    this.suggestion = 0;
  }

  completionContext(preedit = '', suffix) {
    // Host keyboards also compose Latin words. Treat a trailing consonant
    // as romaji only when it belongs to an active Japanese reading.
    let reading = this._edit.phase === 1 ? this._edit.shown : '';
    if (preedit) reading = /[ぁ-ゖ]/u.test(preedit) ? preedit : '';
    return completionContext(this.draft + preedit, reading, suffix);
  }

  // Only the current input goes to the completion provider. A PC IME
  // preview can share the result with its commit, but is never selectable.
  request(preedit = '') {
    if (!this.ai || this.error || this.pending || this.suppressed) return null;
    const length = [...this.draft, ...preedit].length;
    if (length >= 640 || (!length && this.followups)) return null;
    const { base, initial } = this.completionContext(preedit);
    if (this.skipEmpty && !base.trim() && !initial) return null;
    const first = this._signal(0, 1, 0, base)[86];
    if (!port('t_predict', [
      this._edit.phase, this._edit.suffix, +this.selected, 0, first, length,
    ])[27]) return null;
    return { base, initial: initial ? String.fromCodePoint(-initial) : '' };
  }

  matches(input) {
    return input && this.prediction?.base === input.base && this.prediction.initial === input.initial;
  }

  predict(preedit = '') {
    if (!this.ai || this.error || this.suppressed || this.selected) return [];
    if (!this.draft && !preedit && this.followups) return this.followups;
    return this.matches(this.request(preedit)) ? this.prediction.choices : [];
  }

  offer(input, candidates, preedit = '') {
    const current = this.request(preedit);
    if (!current || current.base !== input.base || current.initial !== input.initial) return;
    const choices = new Set();
    for (const suffix of candidates) {
      if (typeof suffix !== 'string' || !suffix.trim() || !accepted(suffix, 10) ||
          /[\p{Cc}\p{Zl}\p{Zp}]/u.test(suffix)) continue;
      const { base } = this.completionContext(preedit, suffix);
      const text = base + suffix;
      if ([...text].length > 640 || /^\s*[／/]/u.test(text) || this.isCommand?.(text.trim())) continue;
      choices.add(suffix);
      if (choices.size === 3) break;
    }
    this.prediction = { ...current, choices: [...choices] };
    if (!preedit) {
      this.suggestions = this.prediction.choices;
      if (this.waitingTab && choices.size) {
        this.suggestion = this.waitingTab < 0 ? choices.size : 1;
        this.waitingTab = 0;
      }
    }
  }

  key(code, text = '', shift = false) {
    scalar(code, -5, 300);
    if (!validText(text) || typeof shift !== 'boolean') throw new TypeError('keyboard input');
    const length = [...text].length;
    switch (port('t_event', [0, Number(this.pending !== null), 0, length, code])[26]) {
      case 0:
        return;
      case 4:
        this.dismissSuggestions();
        this.error = t.inputErrors[2];
        return;
      case 5:
        throw new TypeError('single character required');
    }
    if (this.error) this.dismissSuggestions();
    // Tab may arrive before the model. Never interpret the following
    // Enter as submission while the chosen text has not appeared.
    if (code === 27 && (this.suggestions.length || this.request())) {
      this.suppressed = true;
      return this.dismissSuggestions();
    }
    if (this.waitingTab && (code === 13 || code === t.execute) && !shift) return;
    this.suppressed = false;
    if (code === 9 && !this.suggestions.length && this.request()) {
      this.waitingTab = shift ? -1 : 1;
      this.prediction = null;
      return;
    }
    this.waitingTab = 0;
    const result = port('t_completion', [
      code, +shift, this.suggestions.length, this.suggestion, 0, +this.ai,
    ]);
    switch (result[28]) {
      case 1:
        this.suggestion = result[27];
        return;
      case 2:
        this.dismissSuggestions();
        return;
      case 3: {
        const suffix = this.suggestions[result[27] - 1];
        const { base } = this.completionContext('', suffix);
        code = base === this.draft ? -5 : -2;
        text = code === -5 ? suffix : base + suffix;
        break;
      }
      case 4:
        this.ai = Boolean(result[29]);
        this.suggestion = 0;
        this.suggestions = this.predict();
        return;
    }
    this.dismissSuggestions();
    const selection = port('t_selection', [
      code,
      Number(this.selected),
      Number(shift),
      0,
      [...this.draft].length,
    ]);
    const action = selection[27];
    this.selected = Boolean(selection[25]);
    if (this.selected) {
      this.span = [selection[29], selection[30]];
      return;
    }
    if (action === 2 || action === 3) {
      this.error = '';
      this._reset();
      if (action === 2) return;
      this.dismissSuggestions();
    }

    const e = this._edit;
    const route = port('t_keyboard', [
      code,
      this.draft.codePointAt(0) ?? 0,
      text.codePointAt(0) ?? 0,
      1,
      e.phase,
      e.jp,
      0,
      [...this.draft].length,
    ]);
    const { ram } = keyboardPort();
    const raw = Array.from(e.raw, (c) => c.codePointAt(0));
    const shown = Array.from(e.shown, (c) => c.codePointAt(0));
    ram.set(
      [
        code,
        e.jp,
        e.phase,
        0,
        raw.length,
        shown.length,
        0,
        e.focus,
        Number(shift),
        t.cap,
        action,
        route[32],
        e.suffix,
      ],
      24
    );
    ram.set(raw, t.raw);
    ram.set(shown, t.shown);
    ram.set(e.choices, t.choice);
    ram.set(e.boundaries, t.boundaries);
    ram[t.direct] = e.direct;
    putText(ram, t.prefix, e.base);
    putText(ram, t.text, text);
    try {
      run('t_ime', ram, 128);
    } catch {
      this.error = t.inputErrors[3];
      return;
    }
    this.error = t.inputErrors[ram[38]];
    if (ram[38]) return;
    this.nth = ram[49];
    this.total = ram[51];
    this._edit = {
      jp: ram[25],
      phase: ram[26],
      base: getText(ram, t.prefix),
      suffix: ram[36],
      raw: read(ram, t.raw, ram[28]),
      shown: read(ram, t.shown, ram[29]),
      focus: ram[31],
      choices: ram.slice(t.choice, t.choice + ram[50]),
      boundaries: ram[50] ? ram.slice(t.boundaries, t.boundaries + 3 + t.cap) : [],
      reading: ram[50] ? ram.slice(t.reading, t.reading + ram[t.boundaries + 2]) : [],
      direct: ram[t.direct],
    };
    this.draft = getText(ram, t.text);
    this.span = [ram[45], ram[46]];
    this._hint(ram[24]);
    switch (ram[48]) {
      case 1:
        this._submit();
        break;
      case 2:
        this.event(2);
        break;
      default:
        this.suggestions = this.predict();
    }
  }

  submit() {
    this.key(t.execute);
  }

  _submit() {
    const signal = this._signal(1);
    const prompt = getText(signal, 96);
    if (!signal[90] || this.extension?.(prompt)) return;
    switch (signal[90]) {
      case 1: {
        const active = this._field('active');
        if (!accepted(active, 200)) throw Error('screen');
        this.pending = { 今回: prompt, 履歴: this._turns(), 画面: active };
        break;
      }
      case 2:
        this._operate(0, 0, 0, prompt);
        break;
    }
  }

  answer(data, next) {
    const ram = new Int32Array(t.replyWords);
    if (
      !data ||
      Object.keys(data).length !== 2 ||
      !Object.hasOwn(data, 'action') ||
      !Object.hasOwn(data, 'text') ||
      !accepted(data.action, 8) ||
      !accepted(data.text, 1200)
    ) {
      this.failure(502);
      return;
    }
    putText(ram, t.action, data.action);
    putText(ram, t.body, data.text);
    const signal = this._signal(4, run('t_reply', ram, 2400)[24], 502);
    switch (signal[90]) {
      case 0:
        return;
      case 11:
        this._operate(0, 0, 0, data.text, this.pending.今回);
        break;
      case 5:
        this._session(1, this.state, this.pending.今回, data.text);
        // These are optional user replies, never actions or chat history.
        // Match the three ten-code-point display slots. Keep a valid answer
        // even when a model omits a suggestion or repeats one.
        const choices = new Set();
        for (const value of Array.isArray(next) ? next.slice(0, 3) : []) {
          if (typeof value !== 'string') continue;
          const text = value.trim();
          if (!accepted(text, 10) || /^[／/]|[\p{Cc}\p{Zl}\p{Zp}]/u.test(text)) continue;
          if (!this.isCommand?.(text)) choices.add(text);
        }
        this.followups = choices.size ? [...choices] : null;
        this.reply = signal[92] ? data.text : '';
        this.error = '';
        this._reset();
        break;
      case 10:
        this.error = t.errors[signal[95]];
        break;
    }
    this.pending = null;
  }

  failure(status) {
    const signal = this._signal(5, 1, status);
    if (signal[90] === 10) {
      this.error = t.errors[signal[95]];
      this.pending = null;
    }
  }
}
