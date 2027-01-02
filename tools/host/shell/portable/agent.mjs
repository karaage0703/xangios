import { once } from 'node:events';

// Bound memory even if a controller never sends a newline. A malformed
// request consumes one line, without desynchronizing later commands.
async function* lines(input) {
  const buffer = Buffer.alloc(65536);
  let length = 0;
  for await (const chunk of input) {
    for (const byte of chunk) {
      if (byte === 10) {
        yield length <= buffer.length ? buffer.toString('utf8', 0, length) : null;
        length = 0;
      } else if (length <= buffer.length) buffer[length++] = byte;
    }
  }
  if (length) yield length <= buffer.length ? buffer.toString('utf8', 0, length) : null;
}

// Never send the control token to either the browser or the controller.
export async function control(room, { token, sequence, state }, watch) {
  async function send(data) {
    if (!process.stdout.write(JSON.stringify(data) + '\n')) await once(process.stdout, 'drain');
  }
  await send({ watch, sequence, state });
  for await (const line of lines(process.stdin)) {
    let result;
    try {
      const command = JSON.parse(line);
      if (!command || typeof command.action !== 'string' || command.action === 'start' ||
          Object.hasOwn(command, 'token')) throw Error();
      result = await room.control({ ...command, token });
    } catch (error) {
      result = { error: error.status ? error.message : 'invalid request' };
    }
    await send(result);
    if (result.closed) break;
  }
}
