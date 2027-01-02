// Portable patches only. The Docker shell uses xang.mjs.
import { readFileSync } from 'node:fs';
import { isUtf8 } from 'node:buffer';
import { run, meta, root } from '../runtime/io.mjs';
import { checkConflicts, original, readGuide, readPage } from './source.mjs';
import { answer, check, compose, readLimit } from './editor_wire.mjs';
import { appFile, editable } from '../runtime/edits.mjs';

const { editor } = JSON.parse(readFileSync(new URL('./codex.json', import.meta.url)));
const DATA = 24;
const length = (s) => Array.from(s).length;

function excerpt(name, offset, limit, volume) {
  return readPage(root, name, offset, limit, volume);
}

function patchResult(id, ram, fuel, index) {
  const result = run(id, ram, fuel)[index];
  if (Object.hasOwn(meta.a.patchErrors, result)) throw Error(meta.a.patchErrors[result]);
  return result;
}

// Only the adapter distinguishes a text write from encoded binary.
const modes = new Map([
  ['replace', 1],
  ['write', 2],
  ['base64', 2],
  ['delete', 3],
]);
function patch(current, { op, before, after }, previous) {
  const header = new Int32Array(DATA);
  header.set([
    modes.get(op) ?? -1,
    previous === undefined ? 0 : (modes.get(previous) ?? -1),
    current?.length ?? -1,
    length(before),
    length(after),
  ]);
  const mode = patchResult('a_operation', header, 128, 5);
  if (mode === 1 && !isUtf8(current)) throw Error('UTF-8 が必要');
  if (
    op === 'base64' &&
    !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(after)
  )
    throw Error('不正なbase64');
  const payload = Buffer.from(after, op === 'base64' ? 'base64' : 'utf8');
  const pattern = Buffer.from(before);
  const m = pattern.length,
    n = current?.length ?? 0,
    k = payload.length;
  const output = DATA + 2 * m + n + k;
  const ram = new Int32Array(output + n + k);
  ram.set([m, n, k, mode]);
  ram.set(pattern, DATA);
  if (current) ram.set(current, DATA + 2 * m);
  ram.set(payload, output - k);
  const size = patchResult('a_edit', ram, 128 + 24 * (m + n), 4);
  if (size === -1) return null;
  if (size < 0 || size > n + k) throw Error('patch transfer refused');
  return Buffer.from(ram.subarray(output, output + size));
}

function changed(original, final) {
  const left = original?.length ?? -1,
    right = final?.length ?? -1;
  const words = Math.ceil(Math.max(left, right) / 3);
  const ram = new Int32Array(DATA + 2 * words);
  ram.set([left, right, words]);
  // The comparator consumes two padded arrays of unsigned 24-bit words.
  for (const [at, data] of [
    [DATA, original],
    [DATA + words, final],
  ]) {
    if (!data) continue;
    for (let i = 0, j = at; i < data.length; i += 3)
      ram[j++] = data[i] | (data[i + 1] << 8) | (data[i + 2] << 16);
  }
  return run('a_compare', ram, 32 + 6 * words)[3];
}

export function changes(edits, volume) {
  const files = new Map();
  let remaining = 24 * 1024 * 1024;
  for (const edit of edits) {
    const name = edit.path;
    if (volume && (!editable.includes(name) || edit.op === 'base64' ||
        (edit.op === 'delete' && name !== appFile)))
      throw Error('通常版で許可されていない編集です。');
    if (!files.has(name)) {
      const data = volume && Object.hasOwn(volume, name) ? Buffer.from(volume[name]) : original(root, name);
      files.set(name, { original: data, current: data });
    }
    const file = files.get(name);
    remaining -= file.current?.length ?? 0;
    if (remaining < 0) throw Error('読取合計が24MiBを超えます。置換範囲をまとめてください。');
    file.current = patch(file.current, edit, file.previous);
    file.previous = edit.op;
  }
  checkConflicts(files);
  return Object.fromEntries(
    [...files.keys()].map((name) => {
      const { original, current } = files.get(name);
      if (!changed(original, current)) throw Error(name + ': 変更なし');
      return [name, current?.toString('base64') ?? null];
    })
  );
}

const BEGIN = 0,
  ANSWER = 1,
  IO_ERROR = 2,
  READ_DONE = 3;
const ASK = 0,
  READ = 1,
  APPLY = 2,
  STOP = 3,
  EXHAUSTED = 4;

export async function rewrite(goal, infer, feedback = '', volume) {
  check(goal, { type: 'string' });
  const guide = readGuide(root, editor.guide);
  function page(name, offset, limit) {
    if (volume && !editable.includes(name)) throw Error('通常版で読めるのは編集対象のみです。');
    return excerpt(name, offset, limit, volume);
  }
  let sources = (volume ? editable : editor.sources).map((name) => page(name, 0, volume ? 16384 : 4096));
  let error = '',
    reply,
    prompt,
    event = BEGIN;
  const ram = new Int32Array(36);
  for (;;) {
    ram[24] = event;
    run('a_control', ram, 8192);
    if (event === ANSWER) error = editor.errors[ram[35]];
    const command = ram[32];
    if (command === STOP || command === EXHAUSTED)
      throw Error(error || '編集案が完成しませんでした');
    try {
      switch (command) {
        case ASK: {
          [prompt, sources] = compose(guide, goal, feedback, ram[33], error, sources);
          reply = await infer(prompt, editor.schema);
          ram.set(answer(reply, editor.schema), 25);
          event = ANSWER;
          break;
        }
        case READ: {
          const limit = readLimit(reply.reads.length);
          sources.push(...reply.reads.map((r) => page(r.path, r.offset, limit)));
          event = READ_DONE;
          break;
        }
        case APPLY:
          return { summary: reply.summary.trim(), files: changes(reply.edits, volume) };
        default:
          throw Error('未知の編集命令');
      }
    } catch (e) {
      // The editor can repair a bad proposal, not a failed CLI. Keep the
      // host's fixed diagnostic local and avoid retrying the same command.
      if (e.hint) throw e;
      error = e.code ? '読取または応答が不正' : String(e.message);
      event = IO_ERROR;
    }
  }
}
