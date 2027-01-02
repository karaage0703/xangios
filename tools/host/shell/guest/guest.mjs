// Device adapter inside a read-only guest. The host exchanges boot records,
// raw inputs, frames, model completions and candidate disk writes only.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { run, meta, root, chars, putText, getText, checkImages, isPortable } from '../runtime/io.mjs';
import { Terminal, accepted } from './terminal.mjs';
import { Display } from './display.mjs';
import { readPage } from './source.mjs';
import { App, Apps } from './app.mjs';
import { appFile, commandsFile, skinFile } from '../runtime/edits.mjs';

const S = meta.system;
const { chat } = JSON.parse(readFileSync(new URL('./codex.json', import.meta.url)));
const read = (name) => readFileSync(join(root, name), 'utf8');
const scalar = (c) => c.codePointAt(0);
const fields = (value) => Array.from(value, scalar);
const cut = (value, n) => Array.from(value).slice(0, n).join('');
const opcodes = ['draw', 'poll', 'preedit', 'tap', 'key', 'wheel', 'control'];
const chatGuide = read('tools/host/external/chat.txt');
const instructions = chatGuide + read('tools/host/external/rewrite.txt') + [
    '返答は action、text、next の順で出力する。',
    'chat の next には、この回答を読んだユーザーが次に送りそうな短い質問や依頼を3件入れる。',
    '回答に出た具体的な語を使い、異なる観点から各10文字以内で書く。例として虹の話なら「二重虹の仕組み」「虹は何色？」「家で作れる？」。',
    '候補は本文に書かない。コマンド、操作の承認、秘密情報を含めない。chat 以外の next は空配列にする。\n',
  ].join('');

function version(records, command) {
  const m = new Int32Array(3200 + records.length * 17000);
  m.set([command, records.length], 24);
  m.set(S.versions, 32);
  let p = 3184;
  const field = (value) => {
    p += 1 + putText(m, p, value);
  };
  for (const [name, info] of records) {
    field(name);
    field(info.summary);
    m[p++] = info.paths.length;
    for (const path of info.paths) field(path);
  }
  run('versions', m);
  return {
    history: chars(m.subarray(384, 384 + m[27])),
    notice: chars(m.subarray(128, 128 + m[26])),
  };
}

// The terminal already chose the conversation, screen and current question.
// Only this adapter knows the external model's wire format.
function prompt({ 履歴, 画面, 今回 }) {
  // The original port allows 77,904 code points, excluding JSON delimiters.
  const size = [画面, 今回, ...履歴.flat()].reduce(
    (n, value) => n + fields(JSON.stringify(value)).length,
    fields(instructions).length
  );
  if (履歴.length > 6 || size > 77904) throw Error('request length');
  return instructions + JSON.stringify({ 履歴, 画面, 今回 });
}

// Older disks omit ai. Transfer the preference, never a pending completion.
function checkpoint(direction, { ram, history, jp, question, ai = true }) {
  if (typeof ai !== 'boolean') throw Error('invalid input mode');
  const stride = S.ram + S.history + 640;
  const m = new Int32Array(64 + stride * 2);
  const text = fields(question);
  if (ram.length > S.ram || history.length > S.history || text.length > 640)
    throw Error('checkpoint size');
  m.set([direction, ram.length, history.length, jp, text.length], 24);
  m[31] = meta.samples ? 1 : 0;
  m.set(ram, 64);
  m.set(history, 64 + S.ram);
  m.set(text, 64 + S.ram + S.history);
  run('checkpoint', m);
  const start = 64 + stride;
  const end = start + S.ram + S.history;
  return {
    ram: Array.from(m.subarray(start, start + S.ram)),
    history: Array.from(m.subarray(start + S.ram, end)),
    jp: m[29],
    ai,
    question: chars(m.subarray(end, end + m[30])),
  };
}

function modelRoute(value, pending) {
  const m = new Int32Array(674);
  m.set([1, pending], 24);
  putText(m, 32, value);
  return run('revisions', m, 4096)[26];
}

function session() {
  return {
    console: new Terminal(),
    preedit: '',
    scroll: 0,
    monitor: 0,
    hits: [0, 0, 0, 0],
    ime_keys: [0, 0, 0, 0, 0],
    input_rect: [],
  };
}

function message(t, query, body) {
  const m = new Int32Array(28);
  m.set([t.state[128], fields(body).length], 24);
  run('message', m);
  t.pending = null;
  t.error = '';
  t._session(1, t.state, query, cut(body, m[26]));
  t._reset();
  t.reply = cut(body, m[27]);
}

function loadAliases(volume) {
  const entries = volume ? Object.entries(JSON.parse(volume[commandsFile] ?? read(commandsFile))) : [];
  const m = new Int32Array(2048 + entries.length * 1842);
  m[24] = entries.length;
  let pos = 2048;
  for (const [word, answer] of entries) {
    if (
      !word ||
      typeof answer !== 'string' ||
      !answer ||
      fields(word).length > 640 ||
      fields(answer).length > 1200
    )
      throw Error('invalid command record');
    pos += 1 + putText(m, pos, word);
    pos += 1 + putText(m, pos, answer);
  }
  return m;
}

export class Guest {
  constructor(exchange, overlay, program) {
    checkImages();
    const volume = isPortable ? overlay ?? {} : undefined;
    this.exchange = exchange;
    this.volume = volume;
    this.aliases = loadAliases(volume);
    this.display = new Display(volume?.[skinFile]);
    this.session = session();
    if (!isPortable) {
      this.apps = new Apps();
      // The installed programs are fixed for the lifetime of this revision.
      if (!meta.samples) this.session.appList = this.apps.list();
    }
    if (volume?.[appFile]) this.session.app = this.app = new App(volume[appFile], null, program);
    this.t = this.session.console;
    this.t.extension = (query) => this.command(query);
    this.t.isCommand = (query) => this.appCommand(query) || this.commandPort(query)[27] !== 0;
    this.local = 0;
  }

  async infer(prompt, schema) {
    const stream = schema === chat;
    let data = await this.exchange({ op: 'infer', prompt, schema, stream });
    while (stream && Object.hasOwn(data, 'partial')) {
      const view = { ...this.session, console: this.t.preview(data.partial), scroll: 0, monitor: 0 };
      const image = this.render(view);
      data = await this.exchange({
        op: 'frame', image: image.toString('base64'), pending: true, rect: view.input_rect,
      });
    }
    if (!Object.hasOwn(data, 'answer')) {
      const error = Error('AIに接続できませんでした。');
      if (typeof data.hint === 'string' && accepted(data.hint, 64)) error.hint = data.hint;
      throw error;
    }
    return data.answer;
  }

  commandPort(query) {
    const memory = this.aliases.slice();
    putText(memory, 32, query);
    memory[30] = this.t.state[129];
    return run('command', memory);
  }

  playerCommand(query) {
    return this.player && ((this.player.catalog && query.startsWith('/apps ')) || query === '/apps' || /^\/app(?:\s|$)/.test(query));
  }

  appCommand(query) {
    if (this.playerCommand(query)) return true;
    return this.apps ? /^\/app(?:s| [0-9]+)?$/.test(query) : this.app && query === '/app';
  }

  command(query) {
    const t = this.t;
    if (this.playerCommand(query)) {
      if (this.player.catalog) {
        this.selection = query;
        return true;
      }
      const { title, slug } = this.player;
      const args = query === '/apps' ? '' : query.slice('/app'.length).trim();
      const [name] = args.split(/\s/, 1);
      if (query === '/apps' || (name && name !== slug)) {
        const hint = name ? '該当するアプリがありません。\n' : '';
        message(t, query, hint + '/app ' + slug + '  ' + title +
          '\n/app で起動・再開\n/app ' + slug + ' の後にAIへの指示も書けます。\n/panel でサンプル一覧');
      } else {
        this.launch = args.slice(name.length).trim();
        message(t, query, title + ' を開きました。/app で再開できます。');
      }
      return true;
    }
    if (this.appCommand(query)) {
      const selected = query === '/app' ? this.app : this.apps.entries.get(Number(query.slice(5)));
      this.session.source = null;
      this.session.app = selected;
      if (selected) this.app = selected;
      message(t, query, selected ? 'アプリを開きました。' : this.apps.list());
      return true;
    }
    const memory = this.commandPort(query);
    const op = memory[27];
    switch (op) {
      case 0:
        return false;
      case -1:
        t.error = '保留中の操作を先に完了してください。';
        break;
      case 4:
        message(t, query, this.version.history);
        break;
      case 5: {
        const name =
          chars(memory.subarray(memory[28], memory[28] + memory[29])) ||
          (this.volume ? skinFile : 'os/d_theme.xang');
        try {
          const page = readPage(root, name, 0, 1100, this.volume);
          const body = page.text || page.base64 || page.entries?.join('\n') || '空または見つかりません。';
          message(t, query, body);
          this.session.source = { name, text: cut(body, 1200), scroll: 0 };
        } catch {
          message(t, query, 'そのパスは読めません。');
        }
        break;
      }
      case 6:
        message(t, query, getText(memory, 768));
        break;
      default:
        this.local = op;
        t.pending = { 今回: query };
    }
    return true;
  }

  async boot(data) {
    if (this.apps) this.session.app = this.app = this.apps.latest(data.records);
    if (data.agent && isPortable && this.app && data.provider === 'none') {
      const { AppAgent } = await import('./app-agent.mjs');
      this.agent = new AppAgent(this);
    }
    this.t.ai = data.provider !== 'none';
    this.session.provider = data.provider;
    this.player = this.session.player = data.player;
    this.session.wide = data.wide === true;
    this.t.skipEmpty = data.provider === 'muse-cloud';
    this.version = version(data.records, data.command);
    this.hasParent = data.records.length > 1;
    const reg = new Int32Array(128);
    reg[25] = +(data.state != null);
    let output;
    for (;;) {
      switch (run('boot', reg)[24]) {
        case 1: {
          const sample = session();
          this.display.render(sample);
          sample.console.key(-2, getText(reg, 32));
          sample.console.submit();
          this.display.render(sample);
          reg[26] = putText(reg, 79, sample.console.pending?.今回 ?? '');
          // Exercise the same command chain as typing. A valid user program
          // can still fail before the built-in /undo handler gets control.
          this.commandPort(getText(reg, 32));
          reg[27] = this.commandPort(getText(reg, 64))[27];
          break;
        }
        case 2: {
          const state = checkpoint(2, data.state);
          const t = this.t;
          t.state = Int32Array.from(state.ram);
          t.frame = t._frame(t.state);
          t.history = Int32Array.from(state.history);
          t._edit.jp = state.jp;
          t.ai = data.provider !== 'none' && state.ai;
          message(t, state.question, this.version.notice);
          break;
        }
        case 3:
          if (data.initialApps) message(this.t, '/apps', data.initialApps);
          output = await this.frame(['draw']);
          break;
        case 4:
          return output;
        default:
          throw Error('起動検査に失敗しました ' + reg[28]);
      }
    }
  }

  async switchImage(op, question, purpose) {
    const t = this.t;
    const state = checkpoint(1, {
      ram: t.state, history: t.history, jp: t._edit.jp, question, ai: t.ai,
    });
    const m = new Int32Array(4096);
    const q = fields(question),
      p = fields(purpose);
    m.set([op, 0, q.length, p.length], 24);
    m.set(fields(S.detail), 32);
    m.set(q, 64);
    m.set(p, 704);
    m[29] = +this.hasParent;
    m[63] = +isPortable;
    let feedback = '', propose;
    for (;;) {
      const command = run('switch', m)[30];
      if (!command) break;
      const proposal = { op: ['', 'install', 'undo', 'factory'][command], state };
      if (command === 1) {
        const goal = chars(m.subarray(1904, 1904 + m[31]));
        const infer = this.infer.bind(this);
        if (this.volume) {
          const { rewrite } = await import('./author.mjs');
          Object.assign(proposal, await rewrite(goal, infer, feedback, this.volume));
        } else {
          if (!propose) {
            const { selectSource } = await import('./xang.mjs');
            // The routing model's summary is not part of the user's request.
            const slot = !this.session.source && this.session.app?.slot;
            propose = await selectSource(purpose ? question : goal, infer, slot);
          }
          Object.assign(proposal, await propose(feedback));
        }
      }
      const failure = await this.exchange(proposal);
      feedback = failure.rejected;
      m[28] = +Boolean(failure.full);
    }
    t.pending = null;
    t.error = cut('切替は中止。' + feedback, 42);
  }

  async resolve() {
    const t = this.t,
      question = t.pending.今回;
    let op = this.local,
      purpose = '';
    this.local = 0;
    try {
      if (!op) {
        const current = this.session.app && !this.session.source
          ? { ...t.pending, 画面: '作成したミニアプリ ' + (this.session.app.slot?.name ?? appFile) } : t.pending;
        const result = await this.infer(prompt(current), chat);
        if (!result || !accepted(result.action, 8) || !accepted(result.text, 1200))
          return t.failure(502);
        op = modelRoute(result.action, t.state[129]);
        if (!op) {
          const { next, ...answer } = result;
          return t.answer(answer, next);
        }
        if (op < 0) throw Error('保留中の操作を先に完了してください。');
        purpose = result.text;
      }
      await this.switchImage(op, question, purpose);
    } catch (e) {
      if (!op) {
        t.failure(-2);
        if (e.hint) t.error = e.hint;
        return;
      }
      t.pending = null;
      t.error = e.hint ?? cut('変更できませんでした。' + e.message, 42);
    }
  }

  async select(query) {
    const reply = await this.exchange({ op: 'catalog', query });
    if (reply.message) {
      message(this.t, query, reply.message);
      this.session.scroll = 0;
    }
    return reply.goal;
  }

  async frame(event) {
    if (event[0] === 'agent' && this.agent) return this.agent.run(event[1]);
    const s = this.session,
      t = this.t;
    if ((event[0] === 'draw' || event[0] === 'poll') && event.length === 2)
      s.wide = event[1];
    if (event[0] === 'play' && this.player && !t.pending) {
      if (!this.player.catalog) return { ...this.paint(), launch: '' };
      const launch = await this.select(event[1] ?? '/apps');
      return { ...this.paint(), launch };
    }
    if (event[0] === 'wheel' && event[2] === 'right') {
      if (s.source) s.source.scroll -= event[1];
      return this.paint();
    }
    // Internal replies are supplied only by the host, never by a key event.
    if (event[0] === 'suggest') {
      t.offer(event[1], event[2], s.preedit);
      return this.paint();
    }
    if (event[0] === 'tick') {
      if (!t.pending && !s.source && s.app?.ticking) this.appEvent(2);
      return this.paint();
    }
    const before = t.state;
    const reg = new Int32Array(36);
    const code = opcodes.indexOf(event[0]);
    if (code < 0) throw Error('invalid sample');
    // The keyboard sends a key on commit or draw on cancellation. Scrolling
    // and tapping a preview must not discard it or act on the older draft.
    if (s.preedit && (event[0] === 'draw' || (code === 2 && !event[1]))) {
      t.suggestions = t.predict();
    }
    if (event[0] === 'key' || event[0] === 'draw') s.preedit = '';
    const tap = code === 3 && !t.pending ? this.display.tap(s, event[1], event[2]) : {};
    if (tap.app) {
      this.appEvent(1, ...tap.app);
      return this.paint();
    }
    const key = code === 4 ? event[1] : tap.key;
    if (s.provider === 'none' && [114, 115, 261, 262, 263].includes(key)) return this.paint();
    if (!s.preedit && (tap.key === 263 || (code === 4 && event[1] === 115)))
      return { ...this.paint(), switchProvider: true };
    if (tap.launch) {
      // A preview of /panel becomes active only when its LCD receives a tap.
      t.state = s.menu.state;
      t.frame = s.menu.frame;
    }
    const update = (n) => {
      reg.set(
        [
          n,
          +(t.pending !== null),
          tap.action || 0,
          code === 5 ? event[1] : 0,
          s.scroll,
          +(before !== t.state),
          t.history[26],
          t.state[136],
          s.monitor,
          this.local,
        ],
        24
      );
      run('device', reg);
      s.scroll = reg[28];
      s.monitor = reg[32];
      return reg[34];
    };
    const hadHistory = t.history[26] > 0;
    const action = update(code);
    switch (action) {
      case 0:
        break;
      case 1:
      case 2:
        await this.resolve();
        break;
      case 3:
        t.event(tap.action, tap.lx, tap.ly);
        break;
      case 4:
        t.submit();
        break;
      case 5:
        s.source = null;
        t.reply = '';
        break;
      case 6:
        t.key(tap.key);
        if (s.preedit) t.dismissSuggestions();
        break;
      case 7:
        t.key(...event.slice(1));
        break;
      case 8:
        t.suppressed = false;
        if (event[1]) t.dismissSuggestions();
        s.preedit = event[1];
        break;
      case 10:
        t._operate(0, 0, 0, event[1]);
        break;
      default:
        return { op: 'invalid' };
    }
    if (this.selection) {
      this.launch = await this.select(this.selection);
      this.selection = undefined;
    }
    // Only chat (0) and rewrite (1) need inference. Keep undo and factory local.
    if (s.provider === 'none' && t.pending && (this.local === 0 || this.local === 1)) {
      this.local = 0;
      message(t, t.pending.今回, 'AI なしで動作中です。' +
        (meta.samples && !s.player ? '/panel' : '/apps') + ' でアプリ一覧を開けます。');
    }
    if (before !== t.state || (hadHistory && !t.history[26])) {
      s.source = null;
      s.app = null;
    }
    if (reg[35]) update(7);
    const frame = this.paint();
    if (this.launch !== undefined) {
      frame.launch = this.launch;
      this.launch = undefined;
    }
    if (hadHistory && !t.history[26]) frame.resetChat = true;
    return frame;
  }

  appEvent(...args) {
    try {
      this.app.event(...args);
    } catch (error) {
      this.session.app = null;
      this.t.error = error.message.startsWith('アプリの') ? cut(error.message, 60) :
        this.session.provider === 'none'
        ? 'アプリを停止しました。/app で直前の状態に戻れます。'
        : 'アプリを停止しました。/undo で戻せます。';
    }
  }

  render(s, preedit = '') {
    const t = s.console;
    if (s.wide && !s.app && meta.samples && !t.state[128]) {
      // Preview the launcher without committing a command or resetting a draft.
      if (s.menu?.home !== t.state) {
        const menu = new Terminal();
        menu.state = t.state;
        menu._operate(0, 0, 0, '/panel');
        s.menu = { home: t.state, state: menu.state, frame: menu.frame };
      }
    } else s.menu = null;
    return this.display.render(s, preedit);
  }

  paint() {
    const s = this.session, t = this.t;
    const input = t.request(s.preedit);
    const image = this.render(s, s.preedit);
    return {
      op: 'frame',
      prediction: t.matches(input) ? null : input,
      tick: !t.pending && !s.source && !!s.app?.ticking,
      state: s.app && !s.source ? { app: 'custom', score: s.app.score, ...this.agent?.snapshot() } : t.snapshot(),
      image: image.toString('base64'),
      pending: t.pending !== null,
      rect: s.input_rect,
    };
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const lines = createInterface({ input: process.stdin, terminal: false, crlfDelay: Infinity })[
    Symbol.asyncIterator
  ]();
  function send(data) {
    process.stdout.write(JSON.stringify(data) + '\n');
  }
  async function receive() {
    const item = await lines.next();
    return item.done ? null : JSON.parse(item.value);
  }
  const boot = await receive();
  const program = isPortable && boot.bundle
    ? new (await import('./program.mjs')).Program(boot.bundle) : undefined;
  const guest = new Guest(async (data) => {
    send(data);
    return receive();
  }, boot.overlay, program);
  send(await guest.boot(boot));
  for (;;) {
    const event = await receive();
    if (event === null) break;
    try {
      send(await guest.frame(event));
    } catch (e) {
      console.error(e.message);
      send({ op: 'invalid' });
    }
  }
}
