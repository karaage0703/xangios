// Only the host chooses side chats and bridge methods. Keep completions,
// conversation and source edits apart, even when an old reply arrives late.
import { execFile } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdir, mkdtemp, rm, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { isAbsolute, join } from 'node:path';
import { promisify } from 'node:util';
import { CliFailure, cliHome, linkLogin } from './cli-platform.mjs';
import { runCli } from './cli.mjs';
import { chat, candidates, structuredAnswer, validateInput } from './structured.mjs';
import { preview } from './stream.mjs';

function instruction(id, input) {
  return [
    'xangiOS の開発用シェルからの独立したリクエストです。前のリクエストの結果は使わないでください。',
    'ツール、外部操作、連携、記憶への保存は不要です。以下の仕様に沿って JSON だけを返してください。',
    '出力形式 {"request":"' + id + '","result":{...}}。request をそのままコピーし、説明やコードフェンスは付けません。',
    'result の JSON Schema（プロパティは記載順、全項目必須） ' + JSON.stringify(input.schema),
    input.prompt,
  ].join('\n');
}

async function interpreter(active) {
  const python = process.env.XOS_MUSE_PYTHON;
  if (python) {
    if (!isAbsolute(python)) throw new CliFailure('missing', 'Expected an absolute Python path');
    return python;
  }
  // Resolve uv's own tool directory only when the user requests muse.ai.
  const { stdout } = await promisify(execFile)('uv', ['tool', 'dir'], {
    timeout: 5000, signal: active, windowsHide: true, encoding: 'utf8',
  }).catch(() => { throw new CliFailure('uv', 'uv tool dir failed'); });
  const dir = stdout.trim();
  if (!isAbsolute(dir)) throw new CliFailure('uv', 'Invalid uv tool directory');
  return join(dir, 'muse-cli', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
}

async function bridge(active, read) {
  const python = await interpreter(active);
  const home = await mkdtemp(join(tmpdir(), 'xos-muse-'));
  try {
    // Keep the bridge's last-open chat state separate from the user's TUI.
    const config = join(home, '.config', 'muse-cli');
    await mkdir(config, { recursive: true, mode: 0o700 });
    for (const name of ['config.json', 'cookies.txt', 'tokens.json']) {
      const source = join(cliHome(), '.config', 'muse-cli', name);
      try {
        // Missing files created by the CLI must stay in the temporary home.
        if ((await stat(source)).isFile()) await linkLogin(source, join(config, name));
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
    }
    const env = { HOME: home, LANG: 'C.UTF-8', PATH: process.env.PATH };
    return await runCli(python, ['-I', '-m', 'muse_cli.bridge'], env, active, read);
  } finally {
    await rm(home, { recursive: true, force: true, maxRetries: 3 });
  }
}

function packetOf(line) {
  const packet = JSON.parse(line);
  if (packet.error?.kind === 'auth' ||
      (packet.event === 'connection' && packet.data?.state === 'auth_needed'))
    throw new CliFailure('login', 'Muse login required');
  if (packet.error) throw new CliFailure('request', 'Muse connection failed');
  return packet;
}

// "ready" only means the local bridge started. Authenticate without creating a
// chat, fetching its history or submitting a prompt. Never print the identity.
export async function checkMuseLogin() {
  await bridge(AbortSignal.timeout(30000), async (stdin, output) => {
    let phase = 0;
    for await (const line of output) {
      const { id, event, result } = packetOf(line);
      if (event === 'ready' && phase === 0) {
        phase = 1;
        stdin.write('{"id":1,"method":"connect","params":{}}\n');
      } else if (id === 1 && phase === 1) {
        if (!result?.vm_id) throw new CliFailure('request', 'Invalid Muse connection');
        phase = 2;
        stdin.end('{"id":2,"method":"shutdown","params":{}}\n');
      }
    }
    if (phase !== 2) throw new CliFailure('request', 'Muse connection not confirmed');
  });
}

export async function museCloud(prompt, schema, notify, signal, conversation) {
  const input = validateInput(prompt, schema, notify);
  if (!conversation || !input.prompt.trim())
    throw Error('Muse chat unavailable');
  const kind = input.schema === chat ? 'chat' : input.schema === candidates ? 'completion' : 'edit';
  // A fresh side chat correlates a raw source reply without adding a nonce
  // to the model's output. Never reuse it for a second selection or write.
  const plain = input.schema === 'text';
  const session = plain ? {} : (conversation[kind] ??= {});
  const request = randomBytes(8).toString('hex');
  const text = plain
    ? 'ツール、外部操作、連携、記憶への保存は不要です。\n' + input.prompt
    : instruction(request, input);
  const active = AbortSignal.any([AbortSignal.timeout(75000), ...(signal ? [signal] : [])]);
  active.throwIfAborted();
  return bridge(active, async (stdin, output) => {
    const send = (id, method, params) => stdin.write(JSON.stringify({ id, method, params }) + '\n');
    let phase = 0, baseline, answer;
    for await (const line of output) {
      const { id, result, event, data } = packetOf(line);
      if (event === 'ready' && phase === 0) {
        phase = 1;
        if (session.id) send(1, 'open', { session_id: session.id, limit: 1 });
        else send(1, 'new_chat', { title: 'xangiOS ' + kind });
      } else if (id === 1 && phase === 1) {
        const sid = result.chat.session_id;
        if (typeof sid !== 'string' || !sid.trim() || (session.id && session.id !== sid) ||
            Object.values(conversation).some(other => other !== session && other.id === sid))
          throw Error('Invalid Muse side chat');
        session.id = sid;
        phase = 2;
        active.throwIfAborted();
        send(2, 'send', { text });
      } else if (id === 2 && phase === 2) {
        if (!result.sent || !Number.isSafeInteger(result.baseline)) throw Error('Muse send failed');
        baseline = result.baseline;
        phase = 3;
      } else if (phase === 3 && (event === 'draft' || event === 'message') &&
                 data.session_id === session.id) {
        const m = data.message;
        if (m.role !== 'assistant' || m.push || !Number.isSafeInteger(m.seq) || m.seq <= baseline ||
            !m.text?.trim()) continue;
        const json = plain ? '' : m.text.trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
        if (plain) {
          if (event !== 'message' || m.final !== true) continue;
          const checked = structuredAnswer('text');
          checked.append(m.text);
          answer = checked.finish();
        } else if (event === 'draft' && notify) {
          const start = /^\{\s*"request"\s*:\s*"([a-f0-9]+)"\s*,\s*"result"\s*:\s*/.exec(json);
          if (start?.[1] === request) {
            const body = preview(json.slice(start[0].length));
            if (body) notify(body);
          }
        } else if (event === 'message' && m.final) {
          if (!json.includes(request)) continue;
          const packet = JSON.parse(json);
          if (packet.request !== request || Object.keys(packet).length !== 2)
            throw Error('Invalid Muse response');
          const checked = structuredAnswer(input.schema);
          checked.append(JSON.stringify(packet.result));
          answer = checked.finish();
        }
        if (answer) {
          phase = 4;
          send(3, 'shutdown', {});
          stdin.end();
        }
      } else if (event === 'idle' && phase === 3) throw Error('Missing Muse reply');
    }
    if (!answer) throw Error('Incomplete Muse chat');
    return answer;
  });
}
