// Run from a trusted checkout or an extracted ZIP. No package install.
import { spawn } from 'node:child_process';
import { closeSync, constants, fstatSync, openSync, readSync, mkdtempSync, realpathSync, rmSync } from 'node:fs';
import { extname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { parseArgs } from 'node:util';
import { prepare } from './tools/host/shell/portable/prepare.mjs';
import { appLimits } from './tools/host/shell/runtime/app-limits.mjs';
import { loadBundle } from './tools/host/shell/portable/bundle.mjs';

if (Number(process.versions.node.split('.')[0]) < 22) {
  console.error('Install Node.js 22 or later from https://nodejs.org/');
  process.exit(1);
}
function readApp(path) {
  if (extname(path) !== '.xang') throw Error('Expected a .xang file.');
  const fd = openSync(path, constants.O_RDONLY | constants.O_NONBLOCK);
  try {
    const limit = appLimits.sourceBytes;
    const stat = fstatSync(fd);
    if (!stat.isFile() || !stat.size || stat.size > limit)
      throw Error('Expected a non-empty regular file up to 16 KiB.');
    const bytes = Buffer.alloc(stat.size + 1);
    let size = 0;
    while (size < bytes.length) {
      const count = readSync(fd, bytes, size, bytes.length - size);
      if (!count) break;
      size += count;
    }
    if (size !== stat.size) throw Error('App size changed while reading.');
    const source = bytes.subarray(0, size);
    if (source.some(c => !c || c > 127)) throw Error('Expected ASCII without NUL.');
    return source;
  } finally {
    closeSync(fd);
  }
}

function openBrowser(url) {
  if (values['no-open']) return;
  const opener = process.platform === 'win32' ? join(process.env.SystemRoot, 'explorer.exe')
    : process.platform === 'darwin' ? '/usr/bin/open' : 'xdg-open';
  const child = spawn(opener, [url], { detached: true, windowsHide: true, stdio: 'ignore' });
  child.on('error', () => console.error('Open the URL above in your browser.'));
  child.unref();
}

let values, positionals, app, bundle, bundlePath, imagePath, player;
try {
  ({ values, positionals } = parseArgs({
    options: {
      'no-open': { type: 'boolean' }, check: { type: 'boolean' },
      apps: { type: 'string', multiple: true },
      app: { type: 'string', multiple: true },
      agent: { type: 'boolean' },
    },
    allowPositionals: true,
  }));
  if (values.apps && (values.app || values.apps.length !== 1 || !values.apps[0]))
    throw Error('--apps requires one directory and cannot be combined with --app.');
  if (values.agent && !values.app) throw Error('--agent requires --app.');
  if (values.app) {
    if (values.app.length !== 1 || (positionals.length && extname(values.app[0]) !== '.bin')) throw Error('--app requires one file and AI off.');
    if (extname(values.app[0]) === '.xapp') bundlePath = values.app[0];
    else if (extname(values.app[0]) === '.bin') imagePath = values.app[0];
    else app = readApp(values.app[0]);
  }
  if (positionals.length > 1 || (positionals.length && !['codex', 'claude', 'muse.ai', 'muse'].includes(positionals[0]))) {
    throw Error('Invalid provider.');
  }
} catch (error) {
  console.error(error.message);
  console.error('Usage: node start.mjs [codex|claude|muse|muse.ai] [--apps DIR | --app PATH [--agent]] [--check] [--no-open]');
  process.exit(1);
}
if (imagePath || values.apps) {
  try {
    if (values.agent) throw Error('Binary apps use the player controls and are read-only.');
    const { loadPlayer } = await import('./tools/host/player/preview.mjs');
    if (values.apps) {
      const { catalog } = await import('./tools/host/shell/portable/catalog.mjs');
      player = catalog(values.apps[0], loadPlayer);
      console.log('Apps:', player.list().length, '  /apps   /app NAME [goal]');
    } else player = await loadPlayer(imagePath);
    if (values.check && !positionals.length) {
      if (imagePath) console.log('App boot OK.');
      process.exit(0);
    }
  } catch (error) {
    console.error(values.apps ? '--apps:' : '--app:', error.message);
    process.exit(1);
  }
}
const [provider = 'none'] = positionals;
const model = provider === 'muse.ai' ? 'muse-cloud' : provider;
const ai = model !== 'none';
if (!ai && !app && !bundlePath) {
  console.log('AI off. To enable chat, append codex, claude, muse or muse.ai to node start.mjs.');
  if (values.check) process.exit(0);
}
const lab = realpathSync(mkdtempSync(join(tmpdir(), 'xangios-')));
process.once('exit', () => rmSync(lab, { recursive: true, force: true, maxRetries: 3 }));
if (bundlePath) {
  try {
    ({ app, bundle } = loadBundle(bundlePath, lab));
  } catch (error) {
    console.error('--app:', error.message);
    process.exit(1);
  }
}
if (ai && values.check) {
  const { cliHint } = await import('./tools/host/shell/server/cli-platform.mjs');
  console.log('xangiOS', process.platform, process.arch, process.version, provider);
  try {
    if (model === 'muse') {
      console.log('Local Muse selected. No message sent.');
      process.exit(0);
    } else if (model === 'codex') {
      const { checkCodexCli } = await import('./tools/host/shell/server/device.mjs');
      await checkCodexCli(lab);
      console.log('Codex exec options OK.');
    } else if (model === 'muse-cloud') {
      const { checkMuseLogin } = await import('./tools/host/shell/server/muse-cloud.mjs');
      await checkMuseLogin();
    } else {
      const { checkClaudeLogin } = await import('./tools/host/shell/server/claude.mjs');
      await checkClaudeLogin();
    }
    console.log('CLI login OK. No message sent.');
    process.exit(0);
  } catch (error) {
    console.error(cliHint(model, error) || 'Could not verify CLI login.');
    process.exit(1);
  }
}
if (ai) console.log('AI変換 sends drafts as you type. Select IME before typing to keep drafts local.');
const { agent = false } = values;
const log = agent ? console.error : console.log;
log('Starting xangiOS…');
const { MachineRoom, serve, options, viewer } = await prepare(lab, { quiet: agent, bundle, check: values.check })
  .catch(error => {
    if (!bundle) throw error;
    console.error('--app: パッケージを準備できませんでした。');
    process.exit(1);
  });
const room = new MachineRoom({ ...options, ai, app, player, initialProvider: model, agent });
let first;
if (app) {
  // Exercise the same isolated boot and first draw as a new tab before listening.
  try {
    first = agent ? await room.control({ action: 'start' })
      : await room.frame({ token: '', event: ['draw', true] });
    if (!agent) await room.discard(first.token);
    if (first.state?.app !== 'custom') throw Error('App did not start.');
    log(agent ? 'App boot OK. Local controller on stdin.' : 'App boot OK. AI off.');
  } catch (error) {
    console.error('--app:', error.message);
    await room.close();
    process.exit(1);
  }
  if (values.check) {
    await room.close();
    process.exit(0);
  }
}
const host = '127.0.0.1';
const server = await serve({ host, port: player ? Number(process.env.XOS_PLAYER_PORT ?? 49170) : 0, viewer, player,
  ...(values.apps && { appPage: room.appPage.bind(room) }),
  ...(player && { play: room.play.bind(room), initialProvider: model }),
  ...agent ? { live: { watch: room.watch.bind(room) } } : { frame: room.frame.bind(room) },
});
const url = 'http://' + host + ':' + server.address().port +
  (agent ? '/watch#' + first.view : '/?model=' + model);
if (imagePath) log('App: ' + player.info.title + '   /app   /app ' + player.info.slug + ' [goal]');
log('Open ' + url);
log('Ctrl+C to stop. Portable edits last until the server stops.');
openBrowser(url);
async function close() {
  if (room.closing) return;
  server.close();
  await room.close();
  process.exit(0);
}
for (const signal of ['SIGTERM', 'SIGINT']) process.once(signal, close);
// A parent process can request the same orderly shutdown on Windows, where
// child.kill() would terminate Node before the guest releases its files.
if (process.connected) process.once('disconnect', close);
if (agent) {
  const { control } = await import('./tools/host/shell/portable/agent.mjs');
  await control(room, first, url);
  await close();
}
