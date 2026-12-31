// Run from a trusted checkout or an extracted ZIP. No package install.
import { spawn } from 'node:child_process';
import { mkdtempSync, realpathSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { parseArgs } from 'node:util';
import { prepare } from './tools/host/shell/portable/prepare.mjs';

if (Number(process.versions.node.split('.')[0]) < 22) {
  console.error('Install Node.js 22 or later from https://nodejs.org/');
  process.exit(1);
}
const { values, positionals } = parseArgs({
  options: { 'no-open': { type: 'boolean' }, check: { type: 'boolean' } }, allowPositionals: true,
});
const [provider = 'none'] = positionals;
if (positionals.length > 1 || (positionals.length === 1 && !['codex', 'claude', 'muse.ai'].includes(provider))) {
  console.error('Usage: node start.mjs [codex|claude|muse.ai] [--check] [--no-open]');
  process.exit(1);
}
const model = provider === 'muse.ai' ? 'muse-cloud' : provider;
const ai = model !== 'none';
if (!ai) {
  console.log('AI off. To enable chat, append codex, claude or muse.ai to node start.mjs.');
  if (values.check) process.exit(0);
}
const lab = realpathSync(mkdtempSync(join(tmpdir(), 'xangios-')));
process.once('exit', () => rmSync(lab, { recursive: true, force: true, maxRetries: 3 }));
if (values.check) {
  const { cliHint } = await import('./tools/host/shell/server/cli-platform.mjs');
  console.log('xangiOS', process.platform, process.arch, process.version, provider);
  try {
    if (model === 'codex') {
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
console.log('Starting xangiOS…');
const { MachineRoom, serve, options, viewer } = await prepare(lab);
const room = new MachineRoom({ ...options, ai });
const host = '127.0.0.1';
const server = await serve({ host, port: 0, viewer, frame: room.frame.bind(room) });
const url = 'http://' + host + ':' + server.address().port + '/?model=' + model;
console.log('Open ' + url);
console.log('Ctrl+C to stop. Portable edits last until the server stops.');
if (!values['no-open']) {
  const opener = process.platform === 'win32' ? join(process.env.SystemRoot, 'explorer.exe')
    : process.platform === 'darwin' ? '/usr/bin/open' : 'xdg-open';
  const child = spawn(opener, [url], { detached: true, windowsHide: true, stdio: 'ignore' });
  child.on('error', () => console.error('Open the URL above in your browser.'));
  child.unref();
}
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
