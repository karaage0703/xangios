// A JSON line per operation. Keep the controller key in this process.
import { createInterface } from 'node:readline';

const { origin } = new URL(process.argv[2]);
async function request(body) {
  const response = await fetch(origin + '/control', {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    redirect: 'error',
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) throw Error('HTTP ' + response.status);
  return response.json();
}

const { token, view, sequence, state } = await request({ action: 'start' });
console.log(JSON.stringify({ watch: origin + '/watch#' + view, sequence, state }));
let current = sequence;
for await (const line of createInterface({ input: process.stdin })) {
  try {
    const command = JSON.parse(line);
    const reply = await request(
      command.action === 'state'
        ? { token, action: 'state' }
        : { ...command, token, sequence: current }
    );
    if (reply.closed) {
      console.log(JSON.stringify(reply));
      break;
    }
    current = reply.sequence;
    console.log(JSON.stringify(reply));
  } catch (error) {
    console.log(
      JSON.stringify({ error: error instanceof SyntaxError ? 'invalid JSON' : error.message })
    );
  }
}
