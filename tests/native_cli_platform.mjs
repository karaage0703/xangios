import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { lstat, mkdir, mkdtemp, rm, stat, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { cliHome, linkLogin, windowsCli } from '../tools/host/shell/server/cli-platform.mjs';

async function fixture(t) {
  const dir = await mkdtemp(join(tmpdir(), 'xos CLI '));
  t.after(() => rm(dir, { recursive: true, force: true }));
  // A shebang cannot quote a Node path containing spaces. Keep PATH isolated.
  if (process.platform !== 'win32') await symlink(process.execPath, join(dir, 'node'));
  return dir;
}

// Replace the entire search path. No installed AI CLI or real login is used.
function check(dir, provider, extra = {}) {
  const start = fileURLToPath(new URL('../start.mjs', import.meta.url));
  const env = { HOME: dir, PATH: dir, USERPROFILE: dir, CODEX_HOME: join(dir, 'custom') };
  if (process.platform === 'win32') env.SystemRoot = process.env.SystemRoot;
  const args = provider ? [provider, '--check'] : ['--check'];
  const result = spawnSync(process.execPath, [start, ...args], {
    cwd: dir, env: { ...env, ...extra }, encoding: 'utf8', timeout: 20000,
  });
  assert.doesNotMatch(result.stdout + result.stderr, /PRIVATE_MARKER/);
  return result;
}

async function fake(dir, provider, script) {
  if (process.platform === 'win32') {
    const target = join(dir, 'node_modules', provider === 'codex'
      ? '@openai/codex/bin/codex.js' : '@anthropic-ai/claude-code/cli.js');
    await mkdir(dirname(target), { recursive: true });
    await writeFile(join(dir, provider + '.cmd'), 'exit /b 1');
    await writeFile(target, script);
  } else {
    await writeFile(join(dir, provider), '#!/usr/bin/env node\n' + script, { mode: 0o700 });
  }
}

test('check without a provider requires no AI CLI', async t => {
  const result = check(await fixture(t));
  assert.equal(result.status, 0);
  assert.match(result.stdout, /AI off/);
});

test('muse.ai distinguishes missing uv from an invalid Python override', async t => {
  const dir = await fixture(t);
  const missing = check(dir, 'muse.ai');
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /uv tool dir/);
  for (const path of ['relative', join(dir, 'PRIVATE_MARKER')]) {
    const result = check(dir, 'muse.ai', { XOS_MUSE_PYTHON: path });
    assert.equal(result.status, 1);
    assert.match(result.stderr, /XOS_MUSE_PYTHON/);
  }
});

test('muse.ai discovers the uv tool and checks login without opening a chat',
  { skip: process.platform === 'win32' }, async t => {
    const dir = await fixture(t);
    await fake(dir, 'uv', `
      if (process.argv.slice(2).join(' ') !== 'tool dir') process.exit(2);
      console.log(__dirname);
    `);
    const missing = check(dir, 'muse.ai');
    assert.equal(missing.status, 1);
    assert.match(missing.stderr.trim(), /uv tool install muse-cli$/);
    const bin = join(dir, 'muse-cli', 'bin');
    await mkdir(bin, { recursive: true });
    const config = join(dir, '.config', 'muse-cli');
    await mkdir(config, { recursive: true });
    await writeFile(join(config, 'config.json'), 'PRIVATE_MARKER');
    await writeFile(join(config, 'history'), 'PRIVATE_MARKER');
    const ready = `
      const fs = require('node:fs');
      if (process.argv.slice(2).join(' ') !== '-I -m muse_cli.bridge' ||
          fs.existsSync('.config/muse-cli/history') ||
          fs.readFileSync('.config/muse-cli/config.json', 'utf8') !== 'PRIVATE_MARKER') process.exit(2);
      const emit = msg => console.log(JSON.stringify(msg));
      emit({event:'ready'});
    `;
    await fake(bin, 'python', ready);
    assert.equal(check(dir, 'muse.ai').status, 1);
    for (const login of [true, false]) {
      await fake(bin, 'python', ready + `
        let methods = [];
        require('node:readline').createInterface({ input: process.stdin }).on('line', line => {
          const {id, method} = JSON.parse(line);
          methods.push(method);
          if (method === 'connect') {
            if (${login}) emit({id, result:{vm_id:'test', identity:'PRIVATE_MARKER'}});
            else emit({event:'connection', data:{state:'auth_needed', detail:'PRIVATE_MARKER'}});
          } else if (method === 'shutdown') emit({id, result:{}});
          else process.exit(1);
        }).on('close', () => {
          if (methods.join() !== 'connect,shutdown') process.exitCode = 1;
        });
      `);
      const result = check(dir, 'muse.ai');
      assert.equal(result.status, login ? 0 : 1, result.stderr);
      if (login) assert.match(result.stdout, /CLI login OK/);
      else assert.match(result.stderr, /muse-cli status/);
    }
  });

test('Codex check distinguishes absent CLI, warnings, denied and ambiguous login', async t => {
  const dir = await fixture(t);
  const missing = check(dir, 'codex');
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /codex --version/);
  const login = `
    if (process.argv[2] === 'exec') {
      // Codex 0.155.1 rejects newer switches. --check may parse arguments
      // but must never send an actual prompt to a model.
      if (process.argv.at(-1) !== '--help' || process.argv.includes('-') ||
          !process.argv.includes('--output-schema') ||
          !process.argv.includes('web_search="disabled"') ||
          !process.argv.includes('model_reasoning_effort="low"') ||
          ['--no-subagents', '--no-read-memories', '--web-search', '--effort']
            .some(option => process.argv.includes(option))) process.exit(2);
      process.exit(0);
    }
    if (process.argv.slice(2).join(' ') !== 'login status' ||
        process.env.CODEX_HOME !== require('node:path').join(process.env.HOME, 'custom'))
      process.exit(2);
    console.error('warning PRIVATE_MARKER');
    console.error('\\x1b[32mLogged in using ChatGPT\\x1b[0m');
  `;
  await fake(dir, 'codex', login);
  const ok = check(dir, 'codex');
  assert.equal(ok.status, 0, ok.stderr);
  assert.match(ok.stdout, /CLI login OK/);
  assert.match(ok.stdout, /Codex exec options OK/);
  await fake(dir, 'codex', login.replace('process.exit(0)', "console.error('PRIVATE_MARKER'); process.exit(2)"));
  const unsupported = check(dir, 'codex');
  assert.equal(unsupported.status, 1);
  assert.match(unsupported.stderr, /起動オプション/);
  for (const extra of ['process.exitCode = 1', "console.log('Logged in using an API key')"]) {
    await fake(dir, 'codex', login + extra);
    const denied = check(dir, 'codex');
    assert.equal(denied.status, 1);
    assert.match(denied.stderr, /codex login/);
  }
});

test('Claude check uses auth status and suppresses account details', async t => {
  const dir = await fixture(t);
  await mkdir(join(dir, '.claude'));
  await writeFile(join(dir, '.claude', '.credentials.json'), '{}');
  for (const loggedIn of [true, false]) {
    await fake(dir, 'claude', `
      if (process.argv.slice(2).join(' ') !== 'auth status --json') process.exit(2);
      console.log(JSON.stringify({ loggedIn: ${loggedIn}, email: 'PRIVATE_MARKER' }, null, 2));
    `);
    const result = check(dir, 'claude');
    assert.equal(result.status, loggedIn ? 0 : 1, result.stderr);
  }
});

test('Windows login uses the profile without HOME and links only the selected file', async t => {
  const dir = await fixture(t);
  assert.equal(cliHome({ USERPROFILE: dir }), dir);
  assert.equal(cliHome({ HOME: dir, USERPROFILE: 'other' }), dir);
  const source = join(dir, 'dummy');
  const target = join(dir, 'login');
  await writeFile(source, '{}');
  await linkLogin(source, target, true);
  assert.equal((await lstat(target)).isFile(), true);
  assert.equal((await stat(source)).nlink, 2);
  await assert.rejects(linkLogin(source, target, true), { code: 'EEXIST' });
});

for (const [name, script] of [['codex', '@openai/codex/bin/codex.js'],
                              ['claude', '@anthropic-ai/claude-code/cli.js']]) {
  test(name + ' bypasses cmd, preserves argv and prefers a native executable', async t => {
    const dir = await fixture(t);
    const path = ';.;"' + dir + '"';
    const args = ['--tools', '', '日本語 & | ^ %PATH% ! < >', '"quoted"\nend\\'];
    await writeFile(join(dir, name + '.cmd'), 'exit /b 1');
    assert.throws(() => windowsCli(name, args, path), /No supported/);
    const entry = join(dir, 'node_modules', script);
    await mkdir(dirname(entry), { recursive: true });
    await writeFile(entry, 'console.log(JSON.stringify(process.argv.slice(2)))');
    const [command, argv] = windowsCli(name, args, path);
    assert.equal(command, process.execPath);
    assert.equal(argv[0], entry);
    const run = spawnSync(command, argv, { cwd: dir, env: {}, encoding: 'utf8' });
    assert.equal(run.status, 0);
    assert.deepEqual(JSON.parse(run.stdout), args);
    const exe = join(dir, name + '.exe');
    await writeFile(exe, '');
    assert.deepEqual(windowsCli(name, args, path), [exe, args]);
  });
}
