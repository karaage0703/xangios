// JSON exchanged with the portable editor.
import { checkOffset, json, printable } from './source.mjs';

const length = (s) => Array.from(s).length;
const prefix = (s, n) => Array.from(s).slice(0, n).join('');

export function compose(guide, goal, feedback, remaining, error, sources) {
  if (!goal.trim() || [guide, goal, feedback, error].some((s) => length(s) > 65536))
    throw Error('編集依頼が必要');
  if (sources.length > 24) throw Error('invalid sources');
  if (!Number.isSafeInteger(remaining) || remaining < 1) throw Error('invalid remaining');
  // Keep the newest page even if it alone exceeds the source budget.
  let start = sources.length;
  let budget = 56000;
  while (start > 0 && sources.length - start < 16) {
    budget -= Buffer.byteLength(json(sources[start - 1])) + 2;
    if (budget < 0 && start < sources.length) break;
    start--;
  }
  const kept = sources.slice(start);
  const request = {
    goal,
    feedback: prefix(feedback, 2000),
    remaining,
    error: prefix(error, 240),
    sources: kept,
  };
  return [guide + '\n' + json(request), kept];
}

export function check(value, schema) {
  switch (schema.type) {
    case 'object':
      if (
        !value ||
        typeof value !== 'object' ||
        Array.isArray(value) ||
        Object.keys(value).length !== schema.required.length
      )
        throw Error('応答の項目が不正');
      for (const key of schema.required) {
        if (!Object.hasOwn(value, key)) throw Error('応答の項目が不正');
        check(value[key], schema.properties[key]);
      }
      break;
    case 'array':
      if (!Array.isArray(value)) throw Error('配列が必要');
      for (const item of value) check(item, schema.items);
      break;
    case 'integer':
      checkOffset(value);
      break;
    case 'string':
      if (
        typeof value !== 'string' ||
        !value.isWellFormed() ||
        value.includes('\0') ||
        (schema.enum && !schema.enum.includes(value))
      )
        throw Error('文字列または操作が不正');
      break;
  }
}

export function readLimit(count) {
  return Math.floor(24000 / count);
}

// a_control receives the action, array counts and a wire error index (codex.json).
export function answer(reply, schema) {
  check(reply, schema);
  const { action, reads, edits } = reply;
  const summary = reply.summary.trim();
  let error = 0;
  if (Buffer.byteLength(JSON.stringify(reply)) > 48 * 1024) error = 1;
  else if (action === 'read' && reads.length > 8) error = 3;
  else if (action === 'edit') {
    if (edits.length > 64) error = 5;
    else if (length(summary) > 160 || !printable(summary) || !/[ぁ-んァ-ン一-龥]/u.test(summary))
      error = 4;
  }
  return [{ read: 1, edit: 2, reject: 3 }[action], reads.length, edits.length, error];
}
