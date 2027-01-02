// One print-mode turn in an empty home. Only the CLI reads the login.
import { runCli } from './cli.mjs';
import { cliHome, CliFailure, linkLogin } from './cli-platform.mjs';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { structuredAnswer, validateInput } from './structured.mjs';

async function withLogin(run) {
  const home = await mkdtemp(join(tmpdir(), 'xos-claude-'));
  try {
    const config = join(home, '.claude');
    await mkdir(config, { mode: 0o700 });
    const env = {
      HOME: home, PATH: process.env.PATH, LANG: 'C.UTF-8',
      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1',
    };
    // A custom config directory selects a different macOS Keychain entry.
    // Keep HOME temporary, but let the CLI use its default Keychain login.
    if (process.platform !== 'darwin') env.CLAUDE_CONFIG_DIR = config;
    if (process.env.ANTHROPIC_API_KEY) env.ANTHROPIC_API_KEY = process.env.ANTHROPIC_API_KEY;
    else {
      const credentials = join(cliHome(), '.claude', '.credentials.json');
      // A Keychain-only login has no credentials file to link.
      if (process.platform !== 'darwin' || existsSync(credentials))
        await linkLogin(credentials, join(config, '.credentials.json'));
    }
    return await run(env);
  } catch (error) {
    if (error instanceof CliFailure || error.name === 'AbortError') throw error;
    throw new CliFailure(error.code === 'ENOENT' ? 'login' : 'reply', error.message);
  } finally {
    await rm(home, { recursive: true, force: true });
  }
}

export function checkClaudeLogin() {
  return withLogin(env => runCli('claude', ['auth', 'status', '--json'], env,
    AbortSignal.timeout(12000), async (stdin, lines) => {
      stdin.end();
      let status = '';
      for await (const line of lines) status += line;
      if (JSON.parse(status).loggedIn !== true)
        throw new CliFailure('login', 'Claude login required');
    }));
}

export async function claude(prompt, schema, notify, signal) {
  const input = validateInput(prompt, schema, notify);
  const active = AbortSignal.any([AbortSignal.timeout(75000), ...(signal ? [signal] : [])]);
  active.throwIfAborted();
  return withLogin(async env => {
    // No guest input in argv. Use text deltas for previews and validate the
    // final result independently before the guest can act on it.
    const args = [
      '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
      '--tools', '', '--permission-mode', 'dontAsk', '--strict-mcp-config',
      '--disable-slash-commands', '--setting-sources', '', '--no-session-persistence',
      '--settings', '{"disableAllHooks":true}', '--effort', 'low',
      '--system-prompt', input.schema === 'text'
        ? 'Web検索は無効です。要求されたパス、ソース本文、またはアプリの操作1行だけを返してください。'
        : 'Web検索は無効です。次のスキーマのキー順でJSONだけを返してください。' +
          '説明やコードフェンスは不要です。\n' + JSON.stringify(input.schema),
    ];
    return runCli('claude', args, env, active, async (stdin, output) => {
      stdin.end(input.prompt);
      const partial = structuredAnswer(input.schema, notify);
      let result;
      for await (const line of output) {
        const msg = JSON.parse(line);
        if (msg.is_error || msg.type === 'error')
          throw new CliFailure(msg.error === 'authentication_failed' ? 'login' : 'request', 'Invalid Claude turn');
        if (result) throw Error('Invalid Claude turn');
        if (msg.type === 'system' && msg.subtype === 'init' && msg.tools?.length)
          throw Error('Unexpected Claude tools');
        if (msg.type === 'stream_event' && msg.event?.type === 'content_block_delta' &&
            msg.event.delta.type === 'text_delta') partial.append(msg.event.delta.text);
        if (msg.type === 'result') {
          if (msg.subtype !== 'success' || msg.is_error !== false || msg.stop_reason !== 'end_turn')
            throw Error('Incomplete Claude turn');
          const answer = structuredAnswer(input.schema);
          answer.append(msg.result);
          result = answer.finish();
        }
      }
      if (!result) throw Error('Claude did not complete');
      return result;
    });
  });
}
