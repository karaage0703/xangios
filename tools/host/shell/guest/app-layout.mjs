// Decode the optional shell declarations once. Only the xang source goes
// through the assembler. Addresses are relative to this app's private RAM.
import { appLimits } from '../runtime/app-limits.mjs';

export const spriteBase = 640;
const spriteLimit = 256;
const spriteEnd = spriteBase + 4 * spriteLimit;
export const extent = 320;

function sprite(lines, index, sprites) {
  const [, idText, ...palette] = lines[index].replace(/^#\s*/, '').split(/\s+/);
  const id = Number(idText);
  if (!/^\d+$/.test(idText) || id < 1 || id > 64 || sprites.has(id) ||
      !palette.length || palette.length > 15 || palette.some(c => !/^[0-9a-f]{6}$/i.test(c)))
    throw Error('不正な @sprite 指定です。行 ' + (index + 1));
  const runs = [];
  let width, height = 0;
  while (/^#\s*\|/.test(lines[index + 1])) {
    const row = /^#\s*\|([.1-9a-fA-F]{1,16})\|$/.exec(lines[++index])?.[1];
    if (!row || (width && row.length !== width) || height >= 16)
      throw Error('@sprite の行幅か高さが不正です。行 ' + (index + 1));
    width = row.length;
    for (const run of row.matchAll(/([1-9a-f])\1*/gi)) {
      const color = palette[parseInt(run[1], 16) - 1];
      if (!color) throw Error('@sprite に未定義の色があります。行 ' + (index + 1));
      runs.push([run.index, height, run[0].length, parseInt(color, 16)]);
    }
    height++;
  }
  if (!height) throw Error('@sprite に絵がありません。');
  sprites.set(id, { runs, width, height });
  return index;
}

// A tile can reuse any sprite. Round shared edges identically to avoid gaps.
function tileAtlas(sprites, size) {
  const atlas = new Map();
  for (const [id, { runs, width, height }] of sprites) {
    const x = n => Math.floor(n * size / width);
    const y = n => Math.floor(n * size / height);
    atlas.set(id, runs.map(([dx, dy, length, color]) =>
      [x(dx), y(dy), x(dx + length) - x(dx), y(dy + 1) - y(dy), color])
      .filter(([, , w, h]) => w && h));
  }
  return atlas;
}

export function layout(source) {
  const lines = String(source).split('\n').map(line => line.trim());
  const sprites = new Map();
  const declarations = new Map();
  for (let i = 0; i < lines.length; i++) {
    const name = /^#\s*@(memory|sprite|tilemap|observe|action|state)\b/.exec(lines[i])?.[1];
    if (!name) continue;
    if (name === 'sprite') {
      i = sprite(lines, i, sprites);
      continue;
    }
    const args = lines[i].replace(/^#\s*@\w+/, '').trim().split(/\s+/);
    if (declarations.has(name) || args.some(n => !/^\d+$/.test(n) || !Number.isSafeInteger(+n)))
      throw Error('不正な @' + name + ' 指定です。行 ' + (i + 1));
    declarations.set(name, args.map(Number));
  }
  function args(name, count, max = count) {
    const values = declarations.get(name);
    if (values && (values.length < count || values.length > max))
      throw Error('@' + name + ' の引数の数が不正です。');
    return values ?? [];
  }
  const [words = appLimits.defaultWords] = args('memory', 1);
  const [version] = args('state', 1);
  const [base, cols, rows, size, camera] = args('tilemap', 4, 5);
  const tiles = base === undefined ? null : { base, cols, rows, size, camera };
  if (tiles && (!sprites.size || base < spriteEnd || !cols || !rows ||
      cols * rows > words - base || size < 4 || size > 64))
    throw Error('アプリの @tilemap の範囲かタイル寸法が不正です。');
  // Cell 24..31 belongs to the shell. Keep commands out of UI devices,
  // drawing lists and the map. Observations may include the map.
  function region(name, values, limit) {
    if (!values.length) return null;
    const [start, count] = values;
    const end = start + count;
    if (!count || count > limit || end > words ||
        !(start >= 32 && end <= 40 || start >= 65 && end <= 256 || start >= spriteEnd))
      throw Error('アプリの @' + name + ' の範囲が不正です。');
    return { start, end };
  }
  const observe = region('observe', args('observe', 2), appLimits.observeWords);
  const action = region('action', args('action', 2), appLimits.actionWords);
  const viewport = camera === undefined ? null : region('tilemap', [camera, 2], 2);
  const cells = tiles && { start: base, end: base + cols * rows };
  const overlap = (a, b) => a && b && a.start < b.end && b.start < a.end;
  if (overlap(viewport, cells) || [viewport, cells, observe].some(area => overlap(action, area)))
    throw Error('アプリのメモリ領域が重複しています。');
  const schema = { version, words, tiles, observe, action, spriteList: sprites.size > 0 };
  return { ...schema, sprites, atlas: tiles && tileAtlas(sprites, size),
    compatibility: JSON.stringify(schema) };
}

// Walk only the window on screen. An invalid offscreen ID is rejected
// before the event bringing it into view can commit.
export function visibleTiles({ tiles, atlas }, ram, fill) {
  if (!tiles) return;
  const { base, cols, rows, size, camera } = tiles;
  const x = camera === undefined ? 0 : ram[camera];
  const y = camera === undefined ? 0 : ram[camera + 1];
  const left = Math.max(0, Math.floor(x / size)), top = Math.max(0, Math.floor(y / size));
  const right = Math.min(cols, Math.ceil((x + extent) / size));
  const bottom = Math.min(rows, Math.ceil((y + extent) / size));
  for (let row = top; row < bottom; row++) {
    for (let col = left; col < right; col++) {
      const id = ram[base + row * cols + col];
      if (!id) continue;
      const runs = atlas.get(id);
      if (!runs) throw Error('アプリのタイル番号が不正です。');
      if (fill) for (const [dx, dy, w, h, color] of runs)
        fill(col * size - x + dx, row * size - y + dy, w, h, color);
    }
  }
}

export function validateFrame(spec, ram) {
  if ((ram[30] !== 0 && ram[30] !== 1) || ram[31] < 0 || ram[31] > 64)
    throw Error('アプリの描画指定が不正です。');
  visibleTiles(spec, ram);
  if (!spec.sprites.size) return; // Legacy apps may use cell 27 as scratch.
  if (ram[27] < 0 || ram[27] > spriteLimit) throw Error('アプリのスプライト数が不正です。');
  for (let i = 0; i < ram[27]; i++) {
    const at = spriteBase + 4 * i;
    if (!spec.sprites.has(ram[at + 2]) || ram[at + 3] < 1 || ram[at + 3] > 8)
      throw Error('アプリのスプライトの番号か倍率が不正です。');
  }
}
