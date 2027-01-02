// Run directly. The full profile needs room for two 1 GiB files plus code.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const full = process.argv[2] === '--large';
const count = full ? 1024 : 24;
const pages = full ? 262144 : 512;
const dir = fs.mkdtempSync(join(tmpdir(), 'xangios-scale-'));
const file = name => join(dir, name);
const modules = Array.from({ length: count - 1 }, (_, i) => (i + 1) + '.xang');
let sourceBytes = 0;
function write(name, source) {
  fs.writeFileSync(file(name), source);
  sourceBytes += source.length;
}
try {
  fs.writeFileSync(file('sum.xapp'), JSON.stringify({
    version: 1, entry: 'main.xang', modules, data: 'numbers.xdata', pages,
  }));
  const last = pages * 4096 - 4;
  const fd = fs.openSync(file('numbers.xdata'), 'wx');
  try {
    fs.writeSync(fd, Buffer.from([17, 0, 0, 0]), 0, 4, 4092);
    fs.writeSync(fd, Buffer.from([249, 255, 255, 255]), 0, 4, last); // -7
  } finally {
    fs.closeSync(fd);
  }
  // Sum the last word plus a different 63-word window for each module.
  write('main.xang', [
    '# @memory 4096', '# @action 84 2', '# @observe 80 2',
    'load r0 24', 'eq r0 3 select', 'store 31 1', 'store 258 20',
    'store 259 20', 'store 260 255', 'ok', ':select', 'load r0 84',
    'load r1 85', 'store 576 r0', 'store 577 1', 'store 578 r1',
    'store 579 2048', 'ok', '',
  ].join('\n'));
  for (let id = 1; id < count; id++) {
    const lines = ['store 80 ' + id, 'load r1 3071'];
    for (let j = 0; j < 63; j++)
      lines.push('load r2 ' + (2048 + (id + j) % 1023), 'set r1 r1+r2');
    write(modules[id - 1], [...lines, 'store 81 r1', 'ok', ''].join('\n'));
  }
  const ids = [...Array.from({ length: 20 }, (_, i) => i + 1), count - 1, 1];
  const requests = ids.map((id, i) => ({
    action: 'act', sequence: i + 1, values: [id, i % 2 ? pages - 1 : 0],
  }));
  const sequence = ids.length + 1, module = count - 1;
  requests.push(
    { action: 'edit', sequence, module, before: 'store 80 ' + module, after: 'store 80 42' },
    { action: 'act', sequence: sequence + 1, values: [module, pages - 1] },
    { action: 'undo', sequence: sequence + 2 },
    { action: 'act', sequence: sequence + 3, values: [module, pages - 1] },
  );
  const input = requests.map(x => JSON.stringify(x)).join('\n') + '\n';
  const args = [fileURLToPath(new URL('../start.mjs', import.meta.url)), '--app', file('sum.xapp'), '--no-open'];
  const start = performance.now();
  const child = spawnSync(process.execPath, [...args, '--agent'],
    { input, encoding: 'utf8', windowsHide: true });
  assert.ifError(child.error);
  assert.equal(child.status, 0, child.stderr);
  const output = child.stdout.trim().split('\n').map(JSON.parse);
  assert.equal(output.length, requests.length + 1);
  for (const [i, id] of ids.entries()) {
    const result = output[i + 1];
    assert.equal(result.sequence, i + 2, result.error);
    assert.deepEqual(result.state.observe, [id, i % 2 ? -7 : 17]);
  }
  assert.deepEqual(output.slice(-4).map(r => r.state?.observe), [[1, -7], [42, -7], [1, -7], [module, -7]]);
  const measured = performance.now();
  const check = spawnSync(process.execPath, [...args, '--check'], { encoding: 'utf8', windowsHide: true });
  assert.ifError(check.error);
  assert.equal(check.status, 0, check.stderr);
  assert.ok(check.stdout.includes('Bundle modules: ' + count + '\n'));
  console.log({ modules: count, sourceBytes, dataBytes: fs.statSync(file('numbers.xdata')).size,
    events: requests.length, runMs: Math.round(measured - start), checkMs: Math.round(performance.now() - measured) });
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}
