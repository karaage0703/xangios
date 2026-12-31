import { CliFailure, spawnCli, stopCli } from './cli-platform.mjs';
import { lines } from './structured.mjs';

// Always reap a one-turn process, including on cancellation or invalid output.
export async function runCli(command, args, env, active, read) {
  active.throwIfAborted();
  const child = spawnCli(command, args, {
    cwd: env.HOME, env, stdio: ['pipe', 'pipe', 'ignore'],
  });
  const closed = new Promise(resolve => child.once('close', resolve));
  const stop = () => stopCli(child);
  let missing = false;
  child.on('error', error => {
    missing = error.code === 'ENOENT';
    stop();
  });
  child.stdin.on('error', stop);
  active.addEventListener('abort', stop, { once: true });
  try {
    const result = await read(child.stdin, lines(child.stdout, active));
    if (await closed !== 0) throw Error('CLI did not complete');
    active.throwIfAborted();
    return result;
  } catch (error) {
    if (missing) throw new CliFailure('missing', 'CLI not found');
    if (active.reason?.name === 'TimeoutError') throw new CliFailure('timeout', 'CLI timeout');
    throw error;
  } finally {
    active.removeEventListener('abort', stop);
    stop();
    await closed;
  }
}
