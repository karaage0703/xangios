import { spawn, spawnSync } from 'node:child_process';
import { statSync } from 'node:fs';
import { link, symlink } from 'node:fs/promises';
import { homedir } from 'node:os';
import { basename, dirname, isAbsolute, join } from 'node:path';

const windows = process.platform === 'win32';

// The viewer gets a fixed hint only. Never forward command output, paths,
// account names, exception text or a model response on the error channel.
export class CliFailure extends Error {
  constructor(kind, message) {
    super(message);
    this.kind = kind;
  }
}

export function cliHint(provider, error) {
  if (!(error instanceof CliFailure)) return;
  if (provider === 'muse-cloud') {
    if (error.kind === 'uv') return 'uv tool dir を実行できません。uv の設定と PATH を確認してください。';
    if (error.kind === 'missing') return process.env.XOS_MUSE_PYTHON
      ? 'XOS_MUSE_PYTHON に指定した Python の絶対パスを確認してください。'
      : 'uv の環境に muse-cli が見つかりません。uv tool install muse-cli';
    if (error.kind === 'login') return 'muse.ai のログインを確認してください。muse-cli status';
    if (error.kind === 'timeout') return 'muse.ai が時間内に応答しませんでした。';
    return 'muse.ai に接続できません。muse-cli の版と接続を確認してください。';
  }
  if (!['codex', 'claude'].includes(provider)) return;
  if (provider === 'codex' && error.kind === 'options')
    return 'Codex の起動オプションを確認できません。codex --version を確認してください。';
  const name = provider === 'codex' ? 'Codex' : 'Claude';
  switch (error.kind) {
    case 'missing': return name + ' CLI が見つかりません。' + provider + ' --version を確認';
    case 'login': return provider === 'codex'
      ? 'codex login で ChatGPT にログインしてください。'
      : 'Claude のログインを確認してください。';
    case 'timeout': return name + ' CLI が時間内に応答しませんでした。';
    case 'request': return name + ' の実行に失敗。CLIの版と接続を確認してください。';
    case 'reply': return name + ' の応答を読み取れませんでした。';
  }
}

export function cliHome(env = process.env) {
  return env.HOME || env.USERPROFILE || homedir();
}

// A Windows file hard link needs no symlink privilege. Fail closed across
// volumes rather than copying credentials or exposing the whole profile.
export function linkLogin(source, target, win = windows) {
  return win ? link(source, target) : symlink(source, target);
}

function file(path) {
  return statSync(path, { throwIfNoEntry: false })?.isFile();
}

// Never interpret a batch file or interpolate arguments into cmd.exe.
export function windowsCli(command, args, path) {
  const script = command === 'codex' ? '@openai/codex/bin/codex.js' :
    command === 'claude' ? '@anthropic-ai/claude-code/cli.js' : null;
  if (!script) return [command, args];
  for (const entry of (path || '').split(';')) {
    const dir = entry.replace(/^"(.*)"$/, '$1');
    if (!isAbsolute(dir)) continue;
    const exe = join(dir, command + '.exe');
    if (file(exe)) return [exe, args];
    if (!file(join(dir, command + '.cmd'))) continue;
    const modules = basename(dir) === '.bin' ? dirname(dir) : join(dir, 'node_modules');
    const base = join(modules, script);
    if (file(base)) return [process.execPath, [base, ...args]];
  }
  throw new CliFailure('missing', 'No supported Windows CLI found for ' + command);
}

export function spawnCli(command, args, { cwd, env, stdio }) {
  if (windows) {
    [command, args] = windowsCli(command, args, env.PATH);
    const home = cliHome(env);
    env = { ...env, HOME: home, USERPROFILE: home, SystemRoot: process.env.SystemRoot,
      TEMP: cwd, TMP: cwd };
  }
  return spawn(command, args, { cwd, env, stdio, detached: !windows, windowsHide: true, shell: false });
}

export function stopCli(child) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  if (windows) {
    // npm launchers can leave a native child holding the output pipe.
    const result = spawnSync(join(process.env.SystemRoot, 'System32', 'taskkill.exe'),
      ['/PID', String(child.pid), '/T', '/F'],
      { windowsHide: true, stdio: 'ignore', timeout: 3000, env: { SystemRoot: process.env.SystemRoot } });
    if (result.status !== 0) child.kill('SIGKILL');
    return;
  }
  try { process.kill(-child.pid, 'SIGKILL'); }
  catch (error) { if (error.code !== 'ESRCH') child.kill('SIGKILL'); }
}
