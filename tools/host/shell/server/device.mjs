import { execFile } from 'node:child_process';
import { cliHome, CliFailure, spawnCli, stopCli } from './cli-platform.mjs';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { codexExecArgs, codexTurn } from './settings.mjs';
import { finalAnswer, streamChat } from './stream.mjs';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { isIPv4 } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { promisify, stripVTControlCharacters } from 'node:util';

const whois = promisify(execFile);
const utf8 = new TextDecoder('utf-8', { fatal: true });

async function owner(address) {
  if (!isIPv4(address)) throw new Error('Invalid peer');
  const { stdout } = await whois('tailscale', ['whois', '--json', address], {
    timeout: 3000,
    killSignal: 'SIGKILL',
    encoding: 'buffer',
  });
  // Compare integer tokens before conversion to Number can alias adjacent UIDs.
  const { UserProfile, Node } = JSON.parse(utf8.decode(stdout), (key, value, context) => {
    if ((key === 'ID' || key === 'User') && typeof value === 'number') {
      return /^[1-9]\d*$/.test(context.source) ? BigInt(context.source) : null;
    }
    return value;
  });
  const id = UserProfile?.ID;
  if (
    !(typeof id === 'bigint' || (typeof id === 'string' && /^[1-9]\d*$/.test(id))) ||
    Node?.User !== id ||
    (Node.Tags != null && !(Array.isArray(Node.Tags) && Node.Tags.length === 0))
  ) {
    throw new Error('Invalid owner');
  }
  return id;
}

// The user can append &factory=1 to any terminal URL, even with search off.
function terminalPath(url) {
  if (url === '/') return true;
  if (!url.startsWith('/?')) return false;
  const keys = new Set();
  for (const field of url.slice(2).split('&')) {
    if (!/^(?:factory=1|search=off|model=(?:none|codex|muse|claude|muse-cloud))$/.test(field)) return false;
    const key = field.split('=')[0];
    if (keys.has(key)) return false;
    keys.add(key);
  }
  return true;
}

function single(headers, name) {
  const values = headers[name];
  return values?.length === 1 ? values[0] : undefined;
}

async function readEvent(req) {
  const headers = req.headersDistinct;
  const length = Number(single(headers, 'content-length'));
  // A USB frame can carry a host instruction on its first turn.
  const limit = req.url === '/usb' || req.url === '/turn' ? 196608 : 65536;
  if (headers['transfer-encoding'] || !Number.isInteger(length) || length < 1 || length > limit) {
    throw new Error('Invalid size');
  }
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const data = Buffer.concat(chunks);
  if (data.length !== length) throw new Error('Incomplete request');
  return JSON.parse(utf8.decode(data));
}

export async function serve({ host, port, frame, viewer, live, player, play, appPage, initialProvider }) {
  if (!isIPv4(host)) throw new Error('loopback or Tailscale IPv4 required');
  const [first, second] = host.split('.').map(Number);
  if (first !== 127 && !(first === 100 && second >= 64 && second <= 127)) {
    throw new Error('loopback or Tailscale IPv4 required');
  }
  const uid = first === 127 ? null : await owner(host);
  const server = createServer(async (req, res) => {
    function reply(status, data = Buffer.alloc(0), type = 'application/json', extra = {}) {
      req.socket.setTimeout(8000);
      res.writeHead(status, {
        'Content-Type': type === 'image/png' || type === 'application/octet-stream' ? type : type + '; charset=utf-8',
        'Content-Length': data.length,
        'Cache-Control': 'no-store',
        'Referrer-Policy': 'no-referrer',
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "frame-ancestors 'none'",
        Connection: 'close',
        ...extra,
      });
      res.end(req.method === 'HEAD' ? undefined : data);
    }

    const peer = req.socket.remoteAddress;
    try {
      if (uid === null ? !peer?.startsWith('127.') : (await owner(peer)) !== uid) {
        return reply(403);
      }
    } catch {
      return reply(403);
    }
    try {
      const authority = host + ':' + req.socket.localPort;
      const headers = req.headersDistinct;
      const validHost = single(headers, 'host') === authority;
      if (req.method === 'GET' || req.method === 'HEAD') {
        if (appPage && validHost && req.url.startsWith('/image?')) {
          const image = appPage(req.url.slice(7), true);
          return image ? reply(200, image, 'application/octet-stream') : reply(404);
        }
        if (player && validHost && (req.url === '/app' || req.url.startsWith('/app?'))) {
          const html = appPage ? appPage(req.url.slice(5)) : req.url === '/app' && player.html;
          if (!html) return reply(404);
          return reply(200, html, 'text/html', {
            'Content-Security-Policy': "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; frame-ancestors 'self'; base-uri 'none'"
          });
        }
        const watch = live && req.url === '/watch';
        if (!validHost || (!watch && (!frame || !terminalPath(req.url)))) return reply(404);
        // A bookmarked bare origin should start with the launcher's model as well.
        if (player && initialProvider && !watch && !req.url.includes('model=')) {
          const separator = req.url === '/' ? '?' : '&';
          return reply(302, Buffer.alloc(0), 'text/plain', {
            Location: req.url + separator + 'model=' + encodeURIComponent(initialProvider)
          });
        }
        const file = watch ? join(dirname(viewer), 'watch.html') : viewer;
        const html = await readFile(file).catch((error) => {
          if (error.code !== 'ENOENT') throw error;
          return null;
        });
        return html ? reply(200, html, 'text/html') : reply(404);
      }
      if (
        req.method !== 'POST' ||
        !(req.url === '/frame' && frame || play && (req.url === '/turn' || req.url === '/usb') || req.url === '/control' && live?.control ||
          req.url === '/watch' && live?.watch) ||
        !validHost ||
        single(headers, 'origin') !== 'http://' + authority ||
        single(headers, 'content-type')?.split(';', 1)[0].trim().toLowerCase() !==
          'application/json'
      ) {
        return reply(403);
      }
      const body = await readEvent(req);
      // The request is complete. Device work can outlast the socket read timeout.
      req.socket.setTimeout(0);
      if (req.url === '/turn' || req.url === '/usb') {
        const controller = new AbortController();
        res.once('close', () => controller.abort());
        if (req.url === '/turn') {
          const command = await play(body, controller.signal);
          if (!res.destroyed) reply(200, Buffer.from(JSON.stringify({ command })));
          return;
        }
        const begin = () => {
          if (!res.headersSent) res.writeHead(200, {
            'Content-Type': 'text/plain', 'Cache-Control': 'no-store', Connection: 'close',
            'X-Content-Type-Options': 'nosniff'
          });
        };
        await play(body, controller.signal, line => {
          if (!res.destroyed) { begin(); res.write(line); }
        });
        if (!res.destroyed) { begin(); res.end(); }
        return;
      }
      if (req.url === '/control')
        return reply(200, Buffer.from(JSON.stringify(await live.control(body))));
      if (req.url === '/watch') {
        const controller = new AbortController();
        res.once('close', () => controller.abort());
        const next = await live.watch(body, controller.signal);
        if (res.destroyed) return;
        if (!next) return reply(204);
        return reply(200, next.image, 'image/png', { 'X-Sequence': next.sequence });
      }
      const result = await frame(body);
      if (result.refresh !== undefined)
        return reply(204, Buffer.alloc(0), 'application/json', { 'X-Suggest': result.refresh ? 'poll' : '' });
      const { image, token, revision, pending, rect } = result;

      reply(200, image, 'image/png', {
        'X-Suggest': result.suggest ? 'wait' : '',
        'X-App-Tick': result.tick ? '1' : '0',
        ...(player ? { 'X-Application': encodeURIComponent(player.info.title), 'X-Shell-Model': result.provider } : {}),
        ...(player?.select && { 'X-App-Catalog': '1' }),
        ...(result.menu && { 'X-App-List': JSON.stringify(result.menu) }),
        ...(result.launch ? {
          ...(result.pageId && { 'X-App-Page': result.pageId }),
          'X-Launch': result.launch, 'X-Goal': encodeURIComponent(result.goal),
          ...(result.appName && { 'X-App-Name': result.appName })
        } : {}),
        'X-Confirm-Disk': result.confirmDisk ? '1' : '0',
        'X-Switch': result.switchProvider ? '1' : '0',
        'X-Terminal': token,
        'X-Revision': revision,
        'X-Pending': pending ? '1' : '0',
        'X-Input-Rect': rect.join(','),
      });
    } catch (error) {
      if (res.destroyed) return;
      if (res.headersSent) return res.end();
      const status = error?.status;
      reply(Number.isInteger(status) && status >= 400 && status <= 599 ? status : 400);
    }
  });
  server.setTimeout(8000);
  server.listen(port, host);
  await once(server, 'listening');
  return server;
}

// All invocations run outside the checkout. Bound output while reading it and
// kill the whole session on failure, including any child still holding a pipe.
function codex(args, cwd, env, input, timeout, signal) {
  signal?.throwIfAborted();
  const login = args[0] === 'login';
  const message = login ? 'ChatGPT login required' : 'Codex did not complete';
  return new Promise((resolve, reject) => {
    const child = spawnCli('codex', args, {
      cwd,
      env,
      stdio: [input === undefined ? 'ignore' : 'pipe', 'pipe', login ? 'pipe' : 'ignore'],
    });
    const chunks = [];
    const warnings = [];
    const limit = args.includes('--json') ? 2097152 : 49152;
    let size = 0;
    let failed = false;
    function stop() {
      if (failed) return;
      failed = true;
      clearTimeout(timer);
      stopCli(child);
    }
    let kind = login ? 'login' : input === undefined ? 'options' : 'request';
    const timer = setTimeout(() => { kind = 'timeout'; stop(); }, timeout);
    signal?.addEventListener('abort', stop, { once: true });
    function receive(chunk, output) {
      size += chunk.length;
      if (size > limit) return stop();
      output.push(chunk);
    }
    child.on('error', (error) => {
      kind = error.code === 'ENOENT' ? 'missing' : 'request';
      stop();
    });
    child.stdout.on('data', chunk => receive(chunk, chunks)).on('error', stop);
    child.stderr?.on('data', chunk => receive(chunk, warnings)).on('error', stop);
    child.on('close', (code) => {
      signal?.removeEventListener('abort', stop);
      clearTimeout(timer);
      if (failed || code !== 0) return reject(new CliFailure(kind, message));
      if (!login) return resolve(Buffer.concat(chunks));
      // login status prints to stderr in some releases. Keep streams separate
      // so a warning cannot split the status line, or become part of it.
      const lines = [chunks, warnings].flatMap(parts =>
        stripVTControlCharacters(Buffer.concat(parts).toString()).split(/\r?\n/).map(s => s.trim()));
      const status = lines.filter(line => /^(?:Not logged in|Logged in using\b)/i.test(line));
      if (status.length !== 1 || status[0] !== 'Logged in using ChatGPT')
        return reject(new CliFailure('login', message));
      resolve();
    });
    if (input !== undefined) child.stdin.on('error', stop).end(input);
  });
}

// The JSON event stream is host-only. A search must never authorize edits,
// revision changes or app actions, even when the final message asks for one.
export function searchedAnswer(output, plain = false) {
  let searched = false, final, done = false;
  for (const line of output.split('\n')) {
    if (!line.trim()) continue;
    const { type, item } = JSON.parse(line);
    if (type === 'turn.failed' || type === 'error' || done) throw Error('Invalid Codex turn');
    if (type === 'turn.completed') done = true;
    if (item?.type === 'web_search') searched = true;
    if (type === 'item.completed' && item?.type === 'agent_message' &&
        (item.phase === 'final_answer' || item.phase == null)) final = item.text;
  }
  if (!done) throw Error('Incomplete Codex turn');
  if (plain) {
    if (searched || typeof final !== 'string' || !final.trim() || Buffer.byteLength(final) > 49152)
      throw Error('Invalid source response');
    return final;
  }
  return finalAnswer(final, searched);
}

function codexEnv() {
  const env = {};
  for (const key of ['HOME', 'PATH', 'LANG']) {
    if (process.env[key] !== undefined) env[key] = process.env[key];
  }
  if (process.platform === 'win32') env.HOME = cliHome();
  if (process.env.CODEX_HOME) env.CODEX_HOME = resolve(process.env.CODEX_HOME);
  return env;
}

export function checkCodexLogin(cwd, env = codexEnv(), signal) {
  return codex(['login', 'status'], cwd, env, undefined, 12000, signal);
}

// Parse the editor's actual options without starting a turn or passing a prompt.
export async function checkCodexCli(cwd) {
  const env = codexEnv();
  await checkCodexLogin(cwd, env);
  const args = codexExecArgs(join(cwd, 'reply.json'), 'disabled');
  await codex([...args, '--help'], cwd, env, undefined, 12000);
}

export async function complete(prompt, schema, notify, signal, allowSearch = true, image) {
  if (typeof prompt !== 'string' && !Buffer.isBuffer(prompt)) throw new TypeError('Invalid prompt');
  const env = codexEnv();
  const cwd = await mkdtemp(join(tmpdir(), 'xos-dialog-'));
  try {
    await checkCodexLogin(cwd, env, signal);
    if (schema === 'text') {
      if (notify) throw Error('Source previews are disabled');
      const args = codexExecArgs(null, 'disabled');
      if (image) {
        const screen = join(cwd, 'screen.png');
        await writeFile(screen, image, { flag: 'wx', mode: 0o600 });
        args.push('--image', screen);
      }
      const output = await codex([...args, '-'], cwd, env, prompt, 75000, signal);
      return searchedAnswer(utf8.decode(output), true);
    }
    const path = join(cwd, 'reply.json');
    await writeFile(path, JSON.stringify(schema), { flag: 'wx', mode: 0o600 });
    const turn = codexTurn(prompt, schema, allowSearch);
    // Old disks, the editor and non-file credential stores keep exec.
    const authDir = env.CODEX_HOME || (env.HOME && join(env.HOME, '.codex'));
    if (notify && process.platform !== 'win32' && authDir && existsSync(join(authDir, 'auth.json'))) {
      try {
        return await streamChat(turn, schema, cwd, env, notify, signal);
      } catch (error) {
        if (error instanceof CliFailure || signal?.aborted) throw error;
        throw new CliFailure(error instanceof SyntaxError ? 'reply' : 'request', error.message);
      }
    }
    const args = codexExecArgs(path, turn.search);
    const output = utf8.decode(await codex([...args, '-'], cwd, env, turn.prompt, 75000, signal));
    const result = turn.search === 'live' ? searchedAnswer(output) : JSON.parse(output);
    if (!result || typeof result !== 'object' || Array.isArray(result)) {
      throw new Error('Invalid Codex response');
    }
    return result;
  } catch (error) {
    if (error instanceof CliFailure || signal?.aborted) throw error;
    throw new CliFailure('reply', error.message);
  } finally {
    await rm(cwd, { recursive: true, force: true });
  }
}
