import { readFileSync } from 'node:fs';
import { isDeepStrictEqual } from 'node:util';
import { preview } from './stream.mjs';

export const { chat, editor } = JSON.parse(readFileSync(new URL('../guest/codex.json', import.meta.url)));

export const candidates = {
  type: 'object', required: ['candidates'], additionalProperties: false,
  properties: {
    candidates: {
      type: 'array', minItems: 3, maxItems: 3,
      items: { type: 'string', minLength: 1, maxLength: 10 },
    },
  },
};

// Match the host copy, never pass a guest-controlled schema to a CLI or API.
export function validateInput(prompt, schema, notify, schemas = [chat, editor.schema, candidates, 'text']) {
  if ((typeof prompt !== 'string' && !Buffer.isBuffer(prompt)) || Buffer.byteLength(prompt) > 300000)
    throw TypeError('Invalid prompt');
  if (Buffer.isBuffer(prompt)) prompt = new TextDecoder('utf8', { fatal: true }).decode(prompt);
  if (!prompt.isWellFormed()) throw TypeError('Invalid prompt');
  const allowed = schemas.find((known) => isDeepStrictEqual(schema, known));
  if (!allowed ||
      (notify !== undefined && (allowed !== chat || typeof notify !== 'function')))
    throw TypeError('Invalid schema');

  return { prompt, schema: allowed };
}

// Validate the wire format independently. The guest still checks each operation.
function valid(value, schema) {
  switch (schema.type) {
    case 'object':
      return value && typeof value === 'object' && !Array.isArray(value) &&
        Object.keys(value).length === schema.required.length &&
        schema.required.every((key) => Object.hasOwn(value, key) && valid(value[key], schema.properties[key]));
    case 'array':
      return Array.isArray(value) && value.length >= (schema.minItems ?? 0) &&
        value.length <= (schema.maxItems ?? Infinity) &&
        value.every((item) => valid(item, schema.items));
    case 'integer':
      return Number.isSafeInteger(value);
    case 'string':
      return typeof value === 'string' && value.isWellFormed() && !value.includes('\0') &&
        (!schema.enum || schema.enum.includes(value)) &&
        (!schema.minLength || [...value].length >= schema.minLength) &&
        (!schema.maxLength || [...value].length <= schema.maxLength);
    default:
      return false;
  }
}

export function structuredAnswer(schema, notify) {
  let json = '', sent = '', bytes = 0;
  return {
    append(delta) {
      if (typeof delta !== 'string') throw Error('Invalid text delta');
      bytes += Buffer.byteLength(delta);
      if (bytes > 49152) throw Error('Model answer limit');
      json += delta;
      if (notify && delta) {
        const text = preview(json);
        if (text.length > sent.length && text.startsWith(sent)) {
          notify(text);
          sent = text;
        }
      }
    },
    finish() {
      if (schema === 'text') {
        if (!json.trim() || !json.isWellFormed() || json.includes('\0')) throw Error('Invalid text');
        return json;
      }
      const result = JSON.parse(json);
      if (!valid(result, schema) || (schema === chat && [...result.text].length > 1200))
        throw Error('Invalid answer');
      return result;
    },
  };
}

// CLI JSON lines and single-line SSE payloads may split a UTF-8 sequence.
export async function* lines(source, signal) {
  const decoder = new TextDecoder('utf8', { fatal: true });
  let pending = '', bytes = 0;
  for await (const chunk of source) {
    bytes += chunk.length;
    if (bytes > 2097152) throw Error('Model event limit');
    const batch = decoder.decode(chunk, { stream: true }).split('\n');
    batch[0] = pending + batch[0];
    pending = batch.pop();
    for (const line of batch) {
      signal.throwIfAborted();
      if (line.trim()) yield line;
    }
  }
  signal.throwIfAborted();
  if ((pending + decoder.decode()).trim()) throw Error('Incomplete event');
}
