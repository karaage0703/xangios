import { join } from 'node:path';
import { directory, readImage, scan } from '../../player/files.mjs';

export function catalog(root, loadPlayer) {
  function entries() {
    return scan(directory(root), null, false);
  }
  function names(files) {
    return [...files.values()].map(file => file.slice(0, -4)).sort();
  }

  async function select(query) {
    const files = entries();
    const apps = names(files);
    const page = /^\/apps ([1-9]\d*)$/.exec(query);
    if (query === '/apps' || query === '/app' || page) {
      if (!apps.length) return { message: 'アプリがありません。/apps で再読込できます。' };
      const number = Number(page?.[1] ?? 1);
      const start = (number - 1) * 20;
      if (start >= apps.length) return { message: '/apps で一覧を開いてください。' };
      const choices = apps.slice(start, start + 20);
      const lines = choices.map(name => '/app ' + name);
      if (start + 20 < apps.length) lines.push('次へ  /apps ' + (number + 1));
      return { menu: { choices, number, more: start + 20 < apps.length }, message: lines.join('\n') };
    }
    const match = /^\/app\s+(\S+)(?:\s+([\s\S]*))?$/.exec(query);
    const file = match && files.get(match[1].toLowerCase());
    if (!file) return { message: '該当するアプリがありません。/apps で一覧を確認してください。' };
    const path = join(directory(root), file);
    const player = await loadPlayer(path, readImage(path));
    return { player, goal: match[2]?.trim() ?? '', message: file.slice(0, -4) + ' を開きました。' };
  }
  async function safeSelect(query) {
    try {
      return await select(query);
    } catch {
      return { message: '読み込めませんでした。/apps で一覧を確認してください。' };
    }
  }
  return { info: { catalog: true, title: 'アプリ一覧' }, list: () => names(entries()), select: safeSelect };
}
