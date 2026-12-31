// Private stdio connection for one structured chat turn. No RPC events or
// model text cross the browser boundary. The guest still renders every frame.
import { codex } from './settings.mjs';
import { cliHome, CliFailure, linkLogin, spawnCli, stopCli } from './cli-platform.mjs';
import { once } from 'node:events';
import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';

const limit = 49152;
const utf8 = new TextDecoder('utf8', { fatal: true });

// Only the leading action and text fields can form a preview. Stop at the
// closing quote, even when the same delta contains the next-question array.
// JSON.parse handles escapes. Hold back a split escape or surrogate pair.
export function preview(json) {
  const start = /^\s*\{\s*"action"\s*:\s*"chat"\s*,\s*"text"\s*:\s*"/.exec(json);
  if (!start) return '';
  const tail = json.slice(start[0].length);
  const match = /^(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*/.exec(tail);
  const text = JSON.parse('"' + match[0] + '"').replace(/[\ud800-\udbff]$/u, '');
  if (!text.isWellFormed() || text.includes('\0') || [...text].length > 1200) return '';
  return text;
}

// Results from a search can inform an answer but cannot authorize changes.
export function finalAnswer(text, searched) {
  if (typeof text !== 'string' || Buffer.byteLength(text) > limit)
    throw Error('Incomplete Codex turn');
  const answer = JSON.parse(text);
  if (searched && answer?.action !== 'chat') throw Error('Unexpected search action');
  return answer;
}

async function* packets(output) {
  let rest = Buffer.alloc(0);
  let size = 0;
  for await (const chunk of output) {
    size += chunk.length;
    if (size > 2097152) throw Error('Codex event limit');
    const bytes = Buffer.concat([rest, chunk]);
    let at = 0;
    for (;;) {
      const end = bytes.indexOf(10, at);
      if (end < 0) break;
      yield JSON.parse(utf8.decode(bytes.subarray(at, end)));
      at = end + 1;
    }
    rest = bytes.subarray(at);
  }
  throw Error('Incomplete Codex turn');
}

export async function streamChat({ prompt, search }, schema, dir, env, notify, signal) {
  // app-server has no --ignore-user-config. Use an empty private Codex home
  // and a separate empty working directory. Let the CLI read its login itself.
  const home = join(dir, 'cli');
  const cwd = join(dir, 'work');
  await mkdir(home, { mode: 0o700 });
  await mkdir(cwd, { mode: 0o700 });
  const authDir = env.CODEX_HOME || join(cliHome(env), '.codex');
  await linkLogin(join(authDir, 'auth.json'), join(home, 'auth.json'));
  const flags = [
    ...codex.flags,
    'sandbox_mode=' + JSON.stringify(codex.sandbox), 'web_search=' + JSON.stringify(search),
  ];
  signal?.throwIfAborted();
  const child = spawnCli('codex', [
    // Stdio is the default. Older CLIs reject the newer explicit transport
    // and login switches. forced_login_method is pinned in codex.flags.
    'app-server', ...flags.flatMap((f) => ['-c', f]),
  ], { cwd, env: { ...env, CODEX_HOME: home }, stdio: ['pipe', 'pipe', 'ignore'] });
  const closed = once(child, 'close').catch(() => {});
  const stop = () => stopCli(child);
  child.stdin.on('error', stop);
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; stop(); }, 75000);
  signal?.addEventListener('abort', stop, { once: true });
  function send(id, method, params) {
    child.stdin.write(JSON.stringify({ id, method, params }) + '\n');
  }
  try {
    send(1, 'initialize', {
      clientInfo: { name: 'xangios', title: 'xangiOS', version: '1.0' }, capabilities: null,
    });
    let threadId, turnId, itemId, final, searched = false;
    let expect = 1, json = '', sent = '';
    for await (const msg of packets(child.stdout)) {
      if (msg.id !== undefined) {
        if (msg.error || msg.method || msg.id !== expect++) throw Error('Unexpected Codex RPC');
        const r = msg.result;
        if (msg.id === 1) {
          send(undefined, 'initialized', {});
          send(2, 'thread/start', { ephemeral: true, cwd, approvalPolicy: 'never', sandbox: codex.sandbox });
        } else if (msg.id === 2) {
          if (r.sandbox.type !== 'readOnly' || r.approvalPolicy !== 'never') throw Error('Codex policy');
          threadId = r.thread.id;
          send(3, 'turn/start', {
            threadId, effort: codex.effort, outputSchema: schema,
            input: [{ type: 'text', text: String(prompt), text_elements: [] }],
          });
        } else if (msg.id === 3) {
          turnId = r.turn.id;
        } else throw Error('Unexpected response');
        continue;
      }

      const p = msg.params;
      if (!turnId || p?.threadId !== threadId) continue;
      if (msg.method === 'turn/completed' && p.turn.id === turnId) {
        if (p.turn.status !== 'completed' || !final) throw Error('Incomplete answer');
        return finalAnswer(final, searched);
      }
      if (p.turnId !== turnId) continue;
      if (p.item?.type === 'webSearch') searched = true;
      if (msg.method === 'item/started' && p.item.type === 'agentMessage' &&
          p.item.phase === 'final_answer') {
        itemId = p.item.id;
        json = sent = '';
      } else if (msg.method === 'item/agentMessage/delta' && itemId && p.itemId === itemId) {
        json += p.delta;
        if (Buffer.byteLength(json) > limit) throw Error('Answer limit');
        const text = preview(json);
        if (text.length > sent.length && text.startsWith(sent)) {
          notify(text);
          sent = text;
        }
      } else if (msg.method === 'item/completed' && p.item.type === 'agentMessage' &&
          (p.item.phase === 'final_answer' || p.item.phase == null)) {
        if (Buffer.byteLength(p.item.text) > limit) throw Error('Answer limit');
        final = p.item.text;
        itemId = null;
      }
    }
  } catch (error) {
    if (timedOut) throw new CliFailure('timeout', 'Codex timeout');
    throw error;
  } finally {
    signal?.removeEventListener('abort', stop);
    clearTimeout(timer);
    stop();
    await closed;
  }
}
