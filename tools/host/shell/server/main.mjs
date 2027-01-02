// Trusted development equipment. Never import a program from a saved guest.
// Enforce device budgets even when a modified guest ignores its own limits.
import fs from 'node:fs';
import path from 'node:path';
import { randomBytes } from 'node:crypto';
import { spawn, execFile } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs, promisify } from 'node:util';
import { Screen, operation } from './live.mjs';
import { serve, complete } from './device.mjs';
import { muse } from './muse.mjs';
import { claude } from './claude.mjs';
import { museCloud } from './muse-cloud.mjs';
import { suggest } from './completion.mjs';
import { cliHint } from './cli-platform.mjs';
import { appFile, overlay, skinFile } from '../runtime/edits.mjs';
import { appLimits } from '../runtime/app-limits.mjs';

const root = fileURLToPath(new URL('../../../../', import.meta.url)).replace(/\/$/, '');
const rom = process.env.XOS_ROM || '/rom';

const FACTORY = 'factory',
  LIMIT = 24 * 1024 * 1024;
const PNG = Buffer.from('89504e470d0a1a0a0000000d49484452', 'hex');
const fail = (reason, status = 400, code) => {
  throw Object.assign(Error(reason), { status, code });
};
const str = (s, max) =>
  typeof s === 'string' && s.isWellFormed() && !s.includes('\0') && [...s].length <= max;
const record = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);
const word = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
const encode = (x) => Buffer.from(JSON.stringify(x));
const load = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
const random = () => randomBytes(16).toString('hex');

function sample(e) {
  if (!Array.isArray(e)) return false;
  switch (e[0]) {
    case 'confirm':
      return e.length === 3 && str(e[1], 32) && typeof e[2] === 'boolean';
    case 'suggest':
    case 'tick':
      return e.length === 1;
    case 'draw':
    case 'poll':
      return e.length === 1 || (e.length === 2 && typeof e[1] === 'boolean');
    case 'preedit':
      return e.length === 2 && str(e[1], 640);
    case 'tap':
      return e.length === 3 && word(e[1], 0, 959) && word(e[2], 0, 739);
    case 'wheel':
      return (e.length === 2 || (e.length === 3 && e[2] === 'right')) && word(e[1], -10000, 10000);
    case 'key':
      return (
        e.length === 4 &&
        word(e[1], -5, 300) &&
        ![-3, -4].includes(e[1]) &&
        str(e[2], 640) &&
        typeof e[3] === 'boolean'
      );
    default:
      return false;
  }
}

function frameData(p) {
  if (
    p.op !== 'frame' ||
    typeof p.pending !== 'boolean' ||
    typeof p.image !== 'string' ||
    p.image.length > 2000000 ||
    !Array.isArray(p.rect) ||
    p.rect.length !== 4
  )
    fail('invalid frame');
  const [l, t, r, b] = p.rect;
  const image = Buffer.from(p.image, 'base64');
  if (image.length < 24 || !image.subarray(0, PNG.length).equals(PNG) ||
      ![400, 960].includes(image.readUInt32BE(16)) || image.readUInt32BE(20) !== 740) fail('image');
  const left = image.readUInt32BE(16) === 960 ? 40 : 0;
  if (!word(l, left, left + 399) || !word(r, l + 1, left + 400) ||
      !word(t, 0, 739) || !word(b, t + 1, 740)) fail('input bounds');
  let prediction = null;
  const input = p.prediction;
  if (!p.pending && record(input) && str(input.base, 640) && !/^\s*[／/]/u.test(input.base) &&
      typeof input.initial === 'string' && /^[a-z]?$/.test(input.initial))
    prediction = { base: input.base, initial: input.initial };
  return { image, pending: p.pending, rect: p.rect, state: p.state, tick: p.tick === true,
    launch: str(p.launch, 640) ? p.launch : undefined,
    prediction, switchProvider: p.switchProvider === true };
}

function checkedTree(tree, prepare = false) {
  let size = 0;
  for (const p of [
    tree,
    ...fs.readdirSync(tree, { recursive: true }).map((x) => path.join(tree, x)),
  ]) {
    const st = fs.lstatSync(p);
    if (!st.isDirectory() && (!st.isFile() || st.nlink !== 1)) fail('regular files required');
    if (prepare) fs.chmodSync(p, st.isDirectory() ? 0o755 : 0o644);
    size += st.size;
    if (size > LIMIT) fail('容量上限を超えました。', 400, 'VOLUME_FULL');
  }
}

export class Store {
  constructor(directory, portable = false) {
    if (portable) this.memory = new Map();
    this.dir = path.resolve(directory);
    if (this.dir === root || this.dir.startsWith(root + '/'))
      fail('separate version store required');
    fs.mkdirSync(this.dir, { mode: 0o700, recursive: true });
    checkedTree(root);
  }
  image(name) {
    if (name === FACTORY)
      return { name, tree: root, info: { paths: [], summary: '標準版', parent: null } };
    if (typeof name !== 'string' || !/^[a-f0-9]{32}$/.test(name)) fail('revision');
    if (this.memory) return this.memory.get(name) ?? fail('revision', 404);
    const dir = path.join(this.dir, name);
    if (!fs.existsSync(path.join(dir, 'ready'))) fail('revision', 404);
    return { name, tree: path.join(dir, 'tree'), info: load(path.join(dir, 'info.json')) };
  }
  records(image) {
    const rows = [];
    while (rows.length < 8) {
      rows.push([image.name, image.info]);
      if (!image.info.parent) break;
      image = this.image(image.info.parent);
    }
    return rows;
  }
  stage(parent, files, summary, provider) {
    if (
      !record(files) ||
      !word(Object.keys(files).length, 1, 64) ||
      !str(summary, 160) ||
      !summary.trim() ||
      /[\p{C}\p{Zl}\p{Zp}]/u.test(summary)
    )
      fail('proposal');
    const changes = Object.entries(files);
    for (const [name, content] of changes) {
      if (
        !str(name, 256) ||
        /[\\:\p{C}]/u.test(name) ||
        name
          .split('/')
          .some((p) => ['', '.', '..', '.git'].includes(p) || Buffer.byteLength(p) > 200) ||
        (content !== null && typeof content !== 'string')
      )
        fail('path or content');
    }
    const info = { summary, parent: parent.name, paths: Object.keys(files) };
    if (provider === 'muse-cloud') {
      // Only cosmetic changes leave the trusted input path intact.
      info.museCloud = (parent.name === FACTORY || parent.info.museCloud === 'skin') &&
        info.paths.every(p => p === skinFile) ? 'skin' : 'custom';
    }
    if (this.memory) {
      if (this.memory.size >= 64) fail('容量上限です。', 400, 'VOLUME_FULL');
      return { name: random(), tree: root, info, provider, files: overlay(parent.files, files) };
    }
    if (fs.readdirSync(this.dir).length >= 64)
      fail('容量上限です。版を整理してください。', 400, 'VOLUME_FULL');
    const name = random(),
      dir = path.join(this.dir, name),
      tree = path.join(dir, 'tree');
    fs.mkdirSync(dir, { mode: 0o700 });
    try {
      fs.cpSync(parent.tree, tree, { recursive: true, verbatimSymlinks: true });
      for (const [key, value] of changes) {
        const dst = path.join(tree, key);
        if (value === null) {
          fs.unlinkSync(dst);
          continue;
        }
        const bytes = Buffer.from(value, 'base64');
        if (bytes.toString('base64') !== value) fail('invalid encoding');
        fs.mkdirSync(path.dirname(dst), { recursive: true });
        fs.writeFileSync(dst, bytes);
      }
      checkedTree(tree, true);
      fs.writeFileSync(path.join(dir, 'info.json'), encode(info), { mode: 0o600 });
      return { name, tree, info, dir };
    } catch (error) {
      fs.rmSync(dir, { recursive: true, force: true });
      throw error;
    }
  }
  publish(disk) {
    if (!this.memory) return fs.writeFileSync(path.join(disk.dir, 'ready'), '', { flag: 'wx' });
    if (this.memory.size >= 64) fail('容量上限です。', 400, 'VOLUME_FULL');
    this.memory.set(disk.name, disk);
  }
}

class Machine {
  docker(tree, image, device) {
    this.name = 'xos-' + random();
    const args = [
      'run',
      '--pull=never',
      '--rm',
      '--name',
      this.name,
      '-i',
      '--read-only',
      '--network=none',
      '--user=65534:65534',
      '--cap-drop=ALL',
      '--security-opt=no-new-privileges',
      '--pids-limit=64',
      '--memory=512m',
      '--cpus=2',
      '--ulimit=nofile=128:128',
      '--tmpfs=/tmp:noexec,nosuid,nodev,size=8m',
      '--workdir=/source',
    ];
    const imageNode = process.env.XOS_IMAGE_NODE === '1';
    const node = imageNode ? '/usr/local/bin/node' : '/node';
    const mounts = [
      [tree, '/source'],
      [rom, '/rom'],
      [device, '/device'],
    ];
    if (!imageNode) mounts.push([process.execPath, node]);
    for (const [src, target] of mounts) {
      const real = fs.realpathSync(src);
      if (/[,\n]/.test(real)) fail('mount path');
      args.push('--mount', 'type=bind,src=' + real + ',dst=' + target + ',readonly');
    }
    return spawn(
      'docker',
      [...args, image, node, '--no-warnings', 'tools/host/shell/guest/guest.mjs'],
      { stdio: ['pipe', 'pipe', 'pipe'] }
    );
  }
  constructor(tree, { image, device, portable }) {
    if (portable) {
      // Only the fixed checkout may run on the host. Never launch a saved disk.
      if (tree !== root) fail('portable shell requires the factory disk');
      this.child = spawn(process.execPath, ['tools/host/shell/guest/guest.mjs'], {
        cwd: root, windowsHide: true,
        env: { XOS_PORTABLE: '1', XOS_DEVICE: device, XOS_ROM: portable.rom },
      });
    } else this.child = this.docker(tree, image, device);
    this.stderr = '';
    this.child.stderr.setEncoding('utf8').on('data', (text) => {
      this.stderr = (this.stderr + text).slice(-1400);
    });
    this.output = this.child.stdout[Symbol.asyncIterator]();
    this.done = new Promise((resolve) => {
      this.child.once('close', resolve);
      this.child.on('error', () => resolve(-1));
    });
    this.child.stdin.on('error', () => {});
  }
  async exchange(packet) {
    const edit = packet?.answer?.action === 'edit';
    const limit = 2000000 + (edit ? (LIMIT * 4) / 3 : 0);
    const receive = async () => {
      this.child.stdin.write(JSON.stringify(packet) + '\n');
      let size = 0;
      const chunks = [];
      for (;;) {
        const { done, value } = await this.output.next();
        if (done) {
          // Editor feedback can leave the PC. Never include portable stack traces or paths.
          if (this.name) {
            const message = this.stderr.match(/^Error: (アプリの[^\r\n]{1,150})$/m);
            fail('起動失敗 ' + (message?.[1] ?? this.stderr.slice(-650)));
          }
          const line = this.stderr.match(/^Error: (アプリの[^\r\n]{1,150}|xang line \d+, SUBLEQ status -?\d+)$/m);
          fail('起動失敗 ' + (line?.[1] ?? 'アプリの実行上限、描画指定、設定を確認してください。'));
        }
        size += value.length;
        if (size > limit) fail('OS応答サイズ超過');
        chunks.push(value);
        const at = value.indexOf(10);
        if (at === -1) continue;
        if (at !== value.length - 1) fail('OS応答不正');
        const data = JSON.parse(Buffer.concat(chunks));
        if (!record(data)) fail('OS応答形式');
        return data;
      }
    };
    let timer;
    try {
      return await Promise.race([
        receive(),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(Error('OS応答時間超過')), edit ? 60000 : 15000);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }
  async close() {
    this.child.stdin.end();
    let timer;
    const code = await Promise.race([
      this.done,
      new Promise((r) => {
        timer = setTimeout(() => r(null), 1000);
      }),
    ]);
    clearTimeout(timer);
    if (code === null) {
      if (this.name) await promisify(execFile)('docker', ['rm', '-f', this.name], { timeout: 6000 }).catch(
        () => {}
      );
      if (this.child.exitCode === null) this.child.kill('SIGKILL');
    }
  }
}

class Tab {
  constructor(server, disk, provider, allowSearch) {
    // Fixed by the viewer at boot. A saved disk cannot change providers.
    this.provider = provider;
    this.allowSearch = allowSearch;
    if (provider === 'muse-cloud') this.conversation = {};
    this.server = server;
    this.disk = disk;
    this.pending = false;
    this.busy = false;
    this.guest = null;
  }
  async boot(disk, command = 0, state = null) {
    const guest = new Machine(disk.tree, this.server);
    try {
      const records = this.server.store.records(disk);
      const initialApps = this.server.player?.select && !command
        ? (await this.server.player.select('/apps')).message : undefined;
      const result = frameData(await guest.exchange({
        initialApps,
        records, command, state, provider: this.provider, wide: this.wide, player: this.server.player?.info,
        overlay: this.server.appFiles ?? disk.files,
        agent: !!this.screen && this.server.agent,
        bundle: this.server.portable?.bundle,
      }));
      if (result.pending) throw Error('起動時の通信は無効です。');
      return { guest, result };
    } catch (error) {
      await guest.close();
      throw error;
    }
  }
  async change(command, p) {
    if (this.server.portable && this.provider === 'none') fail('AI disabled');
    const store = this.server.store;
    const next =
      command === 2
        ? store.stage(this.disk, p.files, p.summary, this.provider)
        : store.image(command === 4 ? FACTORY : this.disk.info.parent);
    let candidate;
    try {
      candidate = await this.boot(next, command, p.state);
      if (command === 2) store.publish(next);
    } catch (e) {
      await candidate?.guest.close();
      if (command === 2 && next.dir) fs.rmSync(next.dir, { recursive: true, force: true });
      throw e;
    }
    const old = this.guest;
    this.guest = candidate.guest;
    this.disk = next;
    this.consent = undefined;
    await old.close();
    return candidate.result;
  }
  // Only a short idle period followed by a viewer request starts the LLM.
  // Never hold the keyboard queue or the guest IPC channel during inference.
  track(input) {
    if (input && this.input?.base === input.base && this.input.initial === input.initial) return;
    this.job?.controller.abort();
    this.job = null;
    this.input = input;
  }
  async suggestion() {
    if (this.pending || !this.input || this.server.closing) return { refresh: false };
    if (!this.job) {
      const job = this.job = { controller: new AbortController() };
      // A local completion may queue behind a long Muse turn. Keep waiting
      // for the current draft only. track() cancels a superseded one at once.
      const provider = this.provider;
      const limit = provider === 'muse' || this.conversation ? 75000 : 18000;
      const signal = AbortSignal.any([job.controller.signal, AbortSignal.timeout(limit)]);
      const input = this.input;
      const work = Promise.resolve().then(() => this.server.suggest(provider, input, signal, this.conversation))
        .then((choices) => { job.choices = choices; }, () => { job.choices = []; })
        .finally(() => this.server.jobs.delete(work));
      this.server.jobs.add(work);
    }
    if (!this.job.choices) return { refresh: true };
    const packet = ['suggest', this.input, this.job.choices];
    this.track(null);
    return frameData(await this.guest.exchange(packet));
  }

  get needsConsent() {
    return this.conversation && this.disk.info.museCloud === 'custom' && this.consent !== true;
  }
  // Keep a single operation, including its model and revision budgets,
  // across all the browser's polls. Only a poll may resume a partial frame.
  async event(event) {
    if (this.operation && event[0] !== 'poll') fail('invalid event');
    if (event[0] === 'confirm') {
      if (!this.needsConsent || this.consent !== undefined || event[1] !== this.disk.name)
        fail('invalid event');
      this.consent = event[2];
      event = ['draw'];
    }
    const operation = this.operation ?? this.frames(event);
    this.operation = null;
    const step = await operation.next();
    if (!step.done) this.operation = operation;
    return step.value;
  }
  async *frames(event) {
    if ((event[0] === 'draw' || event[0] === 'poll') && event.length === 2)
      this.wide = event[1];
    if (!this.guest) {
      if (event[0] !== 'draw') fail('draw first');
      const { guest, result } = await this.boot(this.disk);
      this.guest = guest;
      return result;
    }
    const polling = event[0] === 'poll' && this.pending;
    let calls = 0, changes = 0;
    let target, candidate;
    let p = await this.guest.exchange(event);
    if (p.op === 'catalog' && this.server.player?.select && str(p.query, 640) &&
        ['key', 'tap', 'play'].includes(event[0]) && !this.pending) {
      const reply = await this.server.player.select(p.query);
      if (event[0] === 'play') this.menu = reply.menu;
      if (reply.player && (this.mounted?.info.slug !== reply.player.info.slug ||
          !this.mounted.image.equals(reply.player.image))) {
        this.mounted = reply.player;
        this.pageId = random();
      }
      // The browser presents its own chooser. A USB terminal needs the text.
      const menuOnly = event[0] === 'play' && event[1] && reply.menu;
      p = await this.guest.exchange({ message: menuOnly ? undefined : reply.message, goal: reply.goal });
    }
    for (;;) {
      if (p.op === 'frame') {
        if (this.conversation && p.resetChat === true) this.conversation = {};
        return frameData(p);
      }
      if (event[0] === 'agent') {
        const sequence = this.screen.sequence;
        if (p.op === 'rejected') return { sequence, error: p.reason };
        if (p.op === 'source' && this.server.agent) return { sequence, source: p.source };
      }
      if (!polling) fail('invalid event');
      switch (p.op) {
        case 'infer':
          if (this.conversation && p.stream === true && calls) fail('duplicate cloud request');
          if (++calls > 11 || this.needsConsent) return frameData(await this.guest.exchange({}));
          if (p.stream !== true) {
            const result = await this.server.infer(
              p, undefined, this.provider, this.allowSearch, this.conversation
            );
            if (p.schema === 'text') {
              // Bind every attempt to the first selection and the exact final
              // bytes received on this tab. Never accept an edited host path.
              const text = typeof result.answer === 'string' ? result.answer : '';
              if (target === undefined) target = text.trim();
              else candidate = text && Buffer.from(text).toString('base64');
            }
            p = await this.guest.exchange(result);
            break;
          }
          for await (const update of this.server.updates(p, this)) {
            p = await this.guest.exchange(update);
            if (update.partial !== undefined) {
              const frame = frameData(p);
              if (!frame.pending) fail('incomplete preview');
              yield frame;
            }
          }
          break;
        case 'install':
        case 'undo':
        case 'factory': {
          if (target !== undefined) {
            if (p.op !== 'install' || !candidate || !/^os\/\w+\.xang$/.test(target) ||
                !fs.existsSync(path.join(this.disk.tree, target)) || !record(p.files) ||
                Object.keys(p.files).length !== 1 || p.files[target] !== candidate)
              fail('invalid source proposal');
            candidate = undefined;
          } else if (++changes > 2) {
            return frameData(await this.guest.exchange({ rejected: '変更回数の上限です。' }));
          }
          const command = { install: 2, undo: 3, factory: 4 }[p.op];
          if (command === 3 && !this.disk.info.parent) fail('invalid revision');
          try {
            return await this.change(command, p);
          } catch (e) {
            const reason = /^(容量|起動|OS応答)/u.test(e.message)
              ? e.message
              : 'ファイルの検査に失敗しました。';
            p = await this.guest.exchange({
              rejected: reason.slice(0, 500),
              full: e.code === 'VOLUME_FULL',
            });
          }
          break;
        }
        default:
          fail('invalid event');
      }
    }
  }
}

export class MachineRoom {
  constructor({ versions, image, device, portable, app, player, initialProvider, ai = true, model = complete, localModel = muse,
    claudeModel = claude, cloudModel = museCloud, predict = suggest, agent = false }) {
    if (!portable && !/^sha256:[0-9a-f]{64}$/.test(image)) fail('pinned Docker image required');
    this.portable = portable;
    this.player = player;
    this.initialProvider = initialProvider;
    if (app !== undefined) {
      if (!portable || ai) fail('External apps require portable mode with AI off');
      this.appFiles = overlay({}, { [appFile]: app.toString('base64') });
    }
    if ((agent || portable?.bundle) && !this.appFiles) fail('invalid agent options');
    this.agent = agent;
    this.ai = ai;
    this.store = new Store(versions, portable);
    this.image = image;
    this.device = device;
    this.model = model;
    this.localModel = localModel;
    this.claudeModel = claudeModel;
    this.cloudModel = cloudModel;
    this.suggest = predict;
    this.jobs = new Set();
    this.active = new Map();
    this.sessions = new Map();
    this.timer = setInterval(() => this.expire(), 60000).unref();
  }
  // Never queue a frame per token. Keep at most the most recent prefix
  // while the display or browser is busy. The CLI can finish independently
  // even if the tab goes away, releasing the model lock in infer().
  async *updates(request, { provider, allowSearch, conversation }) {
    let latest, finished, wake;
    const notify = (text) => {
      if (!str(text, 1200) || !text.trim()) return;
      latest = text;
      wake?.();
    };
    this.infer(request, notify, provider, allowSearch, conversation).catch(() => ({})).then((packet) => {
      finished = packet;
      wake?.();
    });
    let sent = '', next = 0;
    while (!finished) {
      if (!latest) await new Promise((resolve) => { wake = resolve; });
      if (finished) break;
      const delay = next - Date.now();
      if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));
      if (finished) break;
      const text = latest;
      latest = null;
      if (!text.startsWith(sent) || sent === text) continue;
      sent = text;
      next = Date.now() + 90;
      yield { partial: text };
    }
    yield finished;
  }
  modelFor(provider) {
    if (!this.ai) return;
    switch (provider) {
      case 'codex': return this.model;
      case 'muse': return this.localModel;
      case 'claude': return this.claudeModel;
      case 'muse-cloud': return this.cloudModel;
    }
  }
  async infer(p, notify, provider = 'codex', allowSearch = true, conversation) {
    if (
      this.closing || this.active.has(provider) || !this.modelFor(provider) ||
      typeof p.prompt !== 'string' ||
      Buffer.byteLength(p.prompt) > 300000 ||
      (!record(p.schema) && (p.schema !== 'text' || this.portable || notify !== undefined)) ||
      encode(p.schema).length > 8192
    )
      return {};
    const job = { controller: new AbortController() };
    this.active.set(provider, job);
    try {
      const model = this.modelFor(provider);
      job.promise = provider === 'muse-cloud'
        ? model(p.prompt, p.schema, notify, job.controller.signal, conversation)
        : model(p.prompt, p.schema, notify, job.controller.signal, provider === 'codex' && allowSearch);
      return { answer: await job.promise };
    } catch (error) {
      const hint = cliHint(provider, error);
      if (hint) {
        console.warn('[xangiOS]', hint);
        return { hint };
      }
      return {};
    } finally {
      this.active.delete(provider);
    }
  }
  discard(token) {
    const tab = this.sessions.get(token);
    this.sessions.delete(token);
    tab.track(null);
    tab.playerJob?.abort();
    tab.screen?.close();
    return tab.guest?.close();
  }
  expire() {
    for (const [id, tab] of this.sessions)
      if (!tab.busy && tab.used < Date.now() - 3600000) this.discard(id);
  }
  async close() {
    clearInterval(this.timer);
    this.closing = true;
    for (const job of this.active.values()) job.controller.abort();
    for (const tab of this.sessions.values()) tab.track(null);
    await Promise.allSettled([...Array.from(this.active.values(), job => job.promise), ...this.jobs]);
    await Promise.all([...this.sessions.keys()].map((id) => this.discard(id)));
  }
  allocate(disk, screen, provider = 'codex', allowSearch = true) {
    if (this.sessions.size >= 6) {
      const free = [...this.sessions].find(([, t]) => !t.busy);
      if (!free) fail('busy', 429);
      this.discard(free[0]);
    }
    const token = random() + random();
    const tab = new Tab(this, disk, this.ai ? provider : 'none', allowSearch);
    tab.screen = screen;
    this.sessions.set(token, tab);
    return token;
  }
  lookup(token, live) {
    const tab = this.sessions.get(token);
    if (!tab || Boolean(tab.screen) !== live) fail('expired', 404);
    if (tab.busy) fail('busy', 429);
    return tab;
  }
  watch(body, signal) {
    if (
      !record(body) ||
      Object.keys(body).length !== 2 ||
      !str(body.view, 64) ||
      !word(body.after, 0, Number.MAX_SAFE_INTEGER)
    )
      fail('input');
    for (const { screen } of this.sessions.values())
      if (screen && screen.view === body.view) return screen.read(body.after, signal);
    fail('expired', 404);
  }
  async control(body) {
    if (!record(body)) fail('input');
    const { action, token, sequence } = body;
    const count = Object.keys(body).length;
    if (action === 'start' && count === 1) {
      const screen = new Screen(random() + random());
      const id = this.allocate(this.store.image(FACTORY), screen);
      const first = await this.run(id, this.sessions.get(id), ['draw']);
      return { token: id, view: screen.view, ...first };
    }
    if (!str(token, 64)) fail('input');
    const tab = this.lookup(token, true);
    const screen = tab.screen;
    if (action === 'state' && count === 2)
      return { sequence: screen.sequence, state: screen.state };
    const modules = this.portable?.bundle?.modules;
    if (this.agent && modules && action === 'modules' && count === 2)
      return { sequence: screen.sequence, modules };
    const target = Object.hasOwn(body, 'module');
    const id = target ? body.module : 0;
    const valid = !target || (modules && word(id, 0, modules.length - 1));
    if (this.agent && action === 'source' && valid && count === 2 + Number(target))
      return this.run(token, tab, ['agent', { action, id }]);
    if (!word(sequence, 1, Number.MAX_SAFE_INTEGER)) fail('sequence');
    if (sequence !== screen.sequence) fail('stale', 409);
    if (action === 'close' && count === 3) {
      await this.discard(token);
      return { closed: true };
    }
    if (this.agent) {
      const { values, before, after } = body;
      const text = s => str(s, appLimits.sourceBytes) && /^[\x01-\x7f]*$/.test(s);
      if (action === 'act' && count === 4 && Array.isArray(values) && values.length <= appLimits.actionWords)
        return this.run(token, tab, ['agent', { action, values }]);
      if (count === 3 && (action === 'tick' || action === 'undo'))
        return this.run(token, tab, ['agent', { action }]);
      if (action === 'edit' && valid && count === 5 + Number(target) &&
          before && text(before) && text(after))
        return this.run(token, tab, ['agent', { action, id, before, after }]);
      fail('invalid operation');
    }
    return this.run(token, tab, ['control', operation(body)]);
  }
  async frame(body) {
    const bind = this.player && Array.isArray(body?.event) && body.event.length === 3 &&
      body.event[0] === 'bind' && str(body.event[1], 32) && str(body.event[2], 8) &&
      /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(body.event[1]) && /^[0-9a-f]{8}$/.test(body.event[2]);
    const shortcut = this.player && Array.isArray(body?.event) &&
      body.event[0] === 'play' && (body.event.length === 1 ||
        (this.player.select && body.event.length === 2 && str(body.event[1], 40) &&
          /^\/(?:app [A-Za-z0-9][A-Za-z0-9_-]{0,31}|apps [1-9][0-9]{0,6})$/.test(body.event[1])));
    if (!record(body) || (!bind && !shortcut && !sample(body.event)) || typeof body.token !== 'string') fail('input');
    let token = body.token;
    const event = body.event;
    // The launcher decides whether AI is available, even if the URL changes.
    const requested = !token && body.followShell === true && this.initialProvider
      ? this.initialProvider : body.provider;
    const provider = this.ai ? requested : 'none';
    if (provider !== undefined && provider !== 'none' && !this.modelFor(provider)) fail('provider');
    // Only the initial browser request may opt out. The guest cannot
    // turn search back on when sending an inference or replacing its disk.
    if (body.search !== undefined && (body.search !== 'off' || token)) fail('search');
    if (!token && event[0] === 'draw') {
      let disk;
      try {
        disk = this.store.image(this.portable && provider === 'none' ? FACTORY : body.revision || FACTORY);
        if (this.portable && disk.name !== FACTORY && disk.provider !== (provider ?? 'codex'))
          disk = this.store.image(FACTORY);
      } catch {
        if (!this.portable && provider === 'muse-cloud') fail('revision');
        disk = this.store.image(FACTORY);
      }
      if (provider === 'muse-cloud' && disk.name !== FACTORY &&
          !['skin', 'custom'].includes(disk.info.museCloud)) fail('revision');
      token = this.allocate(disk, null, provider, body.search !== 'off');
    }
    const tab = this.lookup(token, false);
    if (event[0] === 'tick' && !tab.ticking) fail('input');
    if (!tab.wide && ((event[0] === 'tap' && event[1] >= 400) ||
        (event[0] === 'wheel' && event[2] === 'right'))) fail('input');
    if (provider && provider !== tab.provider) fail('provider');
    // A shell event ends the previous foreground app session, including late answers.
    if (tab.playing) {
      tab.playerJob?.abort();
      tab.playing = false;
    }
    if (bind) {
      // Selection belongs to the device. Only the matching local binary can
      // interpret its frame. Do not forward a device-supplied string as a goal.
      const selection = this.player.select ? ['play', '/app ' + event[1]] : ['play'];
      return this.run(token, tab, selection, event[2]);
    }
    return this.run(token, tab, event);
  }
  appPage(id, binary = false) {
    for (const tab of this.sessions.values())
      if (id && tab.playing && tab.pageId === id) return binary ? tab.mounted.image : tab.mounted.html;
  }
  async play({ token, ...data }, signal, write) {
    const tab = this.sessions.get(token);
    if (!this.player || !tab?.playing || tab.needsConsent || this.closing || tab.screen)
      fail('inactive app', 403);
    tab.used = Date.now();
    const request = async (prompt, cancel, screen) => {
      // Select exactly the same backend as the terminal. App data cannot switch it.
      const provider = tab.provider, model = this.modelFor(provider);
      if (!model || !tab.playing || tab.pending || tab.needsConsent || this.active.has(provider))
        fail('model unavailable', 409);
      const controller = new AbortController();
      const active = AbortSignal.any([cancel, controller.signal, AbortSignal.timeout(25000)]);
      active.throwIfAborted();
      const job = { controller };
      this.active.set(provider, job);
      tab.playerJob = controller;
      try {
        const image = provider === 'codex' ? screen?.() : undefined;
        job.promise = model(prompt, 'text', undefined, active, provider === 'muse-cloud' ? tab.conversation : false, image);
        const text = await job.promise;
        active.throwIfAborted();
        return text;
      } finally {
        this.active.delete(provider);
        if (tab.playerJob === controller) tab.playerJob = undefined;
      }
    };
    return (tab.mounted ?? this.player).request(tab, data, signal, request, write);
  }
  async run(token, tab, event, expectedCRC) {
    tab.busy = true;
    this.sessions.delete(token);
    this.sessions.set(token, tab);
    try {
      const result = event[0] === 'suggest' ? await tab.suggestion() : await tab.event(event);
      if (!result.image) return result;
      tab.pending = result.pending;
      if (tab.screen) {
        tab.screen.publish(result);
        return { sequence: tab.screen.sequence, state: tab.screen.state };
      }
      const { prediction, switchProvider, launch, ...frame } = result;
      // Check the trusted model selector in the same coordinate system as the tap.
      const left = tab.wide ? 40 : 0;
      const change = tab.provider !== 'none' && switchProvider && !result.pending &&
        ((event[0] === 'key' && event[1] === 115) ||
          (event[0] === 'tap' && event[1] >= left + 282 && event[1] < left + 384 &&
            event[2] >= result.rect[1] - 102 && event[2] < result.rect[1] - 58));
      // The trusted viewer grants access once per custom revision. Until
      // then the program may neither send drafts nor issue model requests.
      const blank = tab.conversation && !prediction?.base.trim() && !prediction?.initial;
      const active = this.player?.select ? tab.mounted : this.player;
      if (active && (!expectedCRC || active.info.crc === expectedCRC) &&
          !change && !result.pending && launch !== undefined &&
          ['key', 'tap', 'play'].includes(event[0])) {
        tab.playing = true;
        tab.goal = launch;
        frame.launch = active.info.crc;
        frame.appName = active.info.slug;
        if (tab.pageId) frame.pageId = tab.pageId;
        frame.goal = launch;
      }
      if (event[0] === 'play' && tab.menu) frame.menu = tab.menu;
      tab.menu = undefined;
      if (this.player) frame.provider = tab.needsConsent ? 'none' : tab.provider;
      tab.track(tab.playing || tab.provider === 'none' || change || tab.needsConsent || blank ? null : prediction);
      if (tab.needsConsent && tab.consent === undefined) frame.confirmDisk = true;
      tab.ticking = frame.tick && !frame.pending && !change && !tab.playing;
      return { ...frame, token, revision: tab.disk.name, switchProvider: change, suggest: !!tab.input,
        tick: tab.ticking };
    } catch (e) {
      if (!tab.screen && e.message === 'invalid event') throw e;
      if (this.sessions.has(token)) await this.discard(token);
      throw e;
    } finally {
      tab.busy = false;
      tab.used = Date.now();
    }
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const { values: opts } = parseArgs({
    options: Object.fromEntries(
      ['host', 'port', 'versions', 'image', 'model'].map((name) => [name, { type: 'string' }])
    ),
  });
  if (opts.model !== undefined && !['none', 'codex', 'claude', 'muse', 'muse-cloud'].includes(opts.model))
    throw Error('Invalid model');
  const query = opts.model ? '?model=' + opts.model : '';
  const room = new MachineRoom({ versions: opts.versions, image: opts.image,
    device: process.env.XOS_DEVICE, ai: opts.model !== 'none' });
  const server = await serve({
    host: opts.host || '127.0.0.1',
    port: Number(opts.port || 0),
    viewer: path.join(root, 'tools/host/external/pixels.html'),
    frame: room.frame.bind(room),
    live: room,
  });
  console.log('Open http://' + server.address().address + ':' + server.address().port + '/' + query);
  for (const signal of ['SIGTERM', 'SIGINT'])
    process.once(signal, async () => {
      server.close();
      await room.close();
      process.exit(0);
    });
}
