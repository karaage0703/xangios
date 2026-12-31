import { chat, editor, lines, validateInput, structuredAnswer } from './structured.mjs';
import http from 'node:http';

const model = 'muse-glimmer-1.5-30b';

// The shared wire schema allows both arrays. Constrain generation to the
// three forms accepted by portable and older disks.
const { action, summary, reads, edits } = editor.schema.properties;
const editorGrammar = {
  oneOf: action.enum.map((kind) => ({
    ...editor.schema,
    properties: {
      action: { const: kind },
      summary,
      reads: kind === 'read' ? { ...reads, minItems: 1, maxItems: 8 } : { const: [] },
      edits: kind === 'edit' ? { ...edits, minItems: 1, maxItems: 64 } : { const: [] },
    },
  })),
};

// llama.cpp /completion emits one data line per token and a final stop event.
// Never forward the event itself: the last one also echoes the entire prompt.
async function receive(response, schema, notify, signal) {
  if (response.statusCode !== 200 || !/^text\/event-stream(?:;|$)/i.test(response.headers['content-type']))
    throw Error('Invalid Muse response');
  const answer = structuredAnswer(schema, notify);
  let stopped = false;
  for await (const line of lines(response, signal)) {
    if (line.startsWith(':')) continue;
    if (stopped || !line.startsWith('data:')) throw Error('Invalid Muse event');
    const event = JSON.parse(line.slice(5));
    if (event.error || event.index !== 0 || typeof event.content !== 'string' ||
        typeof event.stop !== 'boolean' || event.truncated ||
        (event.model !== undefined && event.model !== model))
      throw Error('Invalid Muse event');
    if (event.stop) {
      if (event.model !== model || event.stop_type !== 'eos') throw Error('Incomplete Muse turn');
      stopped = true;
    }
    answer.append(event.content);
  }
  if (!stopped) throw Error('Incomplete Muse turn');
  return answer.finish();
}

export async function muse(prompt, schema, notify, signal) {
  signal?.throwIfAborted();
  const input = validateInput(prompt, schema, notify, [chat, editor.schema, 'text']);

  // Prevent guest text from opening another role in the raw completion template.
  return requestMuse({
    stream: true, temperature: 0, n_predict: 4096,
    ...(input.schema === 'text' ? {} : { json_schema: input.schema === editor.schema ? editorGrammar : chat }),
    prompt: '<|start|>user<|message|>' + input.prompt.replaceAll('<|', '\\u003c|') +
      '<|eot|><|start|>assistant to=user<|message|>',
  }, signal, (response, active) => receive(response, input.schema, notify, active));
}

export async function museTails(instruction, input, signal) {
  // Prefill the final-answer header to keep short suggestions out of reasoning mode.
  const prompt = '<|start|>system<|message|>' + instruction +
    '\n1行に1候補。句読点以外の記号や引用符は不要。<|eot|><|start|>user<|message|>' +
    input.replaceAll('<', '\\u003c') + '<|eot|><|start|>assistant to=user<|message|>';
  return requestMuse({
    prompt, stream: false, n_predict: 56, temperature: 0, cache_prompt: true,
    grammar: 'root ::= line "\\n" line "\\n" line\nline ::= [^\\n\\r\\t<>{}"]{1,10}',
  }, signal, async (response) => {
    if (response.statusCode !== 200) throw Error('Muse unavailable');
    const chunks = [];
    let bytes = 0;
    for await (const chunk of response) {
      bytes += chunk.length;
      if (bytes > 65536) throw Error('Muse completion limit');
      chunks.push(chunk);
    }
    const result = JSON.parse(new TextDecoder('utf8', { fatal: true }).decode(Buffer.concat(chunks)));
    if (result.model !== model || result.truncated || result.stop_type !== 'eos' ||
        !result.stop || result.error || typeof result.content !== 'string')
      throw Error('Invalid Muse completion');
    return result.content.split('\n');
  });
}

async function requestMuse(options, signal, read) {
  signal?.throwIfAborted();
  const body = JSON.stringify({ ...options, model });
  const controller = new AbortController();
  const stop = () => controller.abort();
  const timer = setTimeout(stop, 75000);
  signal?.addEventListener('abort', stop, { once: true });
  let request, response;
  try {
    // Direct connection only. No global proxy agent, redirect handling or retries.
    response = await new Promise((resolve, reject) => {
      request = http.request({
        hostname: '127.0.0.1', port: 8001, path: '/completion', method: 'POST',
        agent: false, signal: controller.signal,
        headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
      }, resolve);
      request.on('error', reject);
      request.end(body);
    });
    return await read(response, controller.signal);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', stop);
    response?.destroy();
    request?.destroy();
  }
}
