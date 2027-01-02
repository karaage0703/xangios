// Portable revisions are data, never a directory to run or import from.
// Both the editor (before reading) and the host (before booting) check these names.
import { appLimits } from './app-limits.mjs';

export const skinFile = 'tools/host/external/skin.json';
export const commandsFile = 'os/commands.json';
export const appFile = 'os/app.xang';
export const editable = Object.freeze([skinFile, commandsFile, appFile]);

export function overlay(previous, changes) {
  const next = { ...previous };
  for (const [name, content] of Object.entries(changes)) {
    if (!editable.includes(name)) throw Error('通常版の編集対象外です。');
    if (name === appFile && content === null) {
      delete next[name];
      continue;
    }
    if (typeof content !== 'string' || content.length > 32768) throw Error('編集サイズ超過');
    const bytes = Buffer.from(content, 'base64');
    const limit = name === appFile ? appLimits.sourceBytes : 16384;
    if (!bytes.length || bytes.length > limit || bytes.toString('base64') !== content || bytes.includes(0))
      throw Error('編集データが不正です。');
    const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    if (name !== appFile) {
      const data = JSON.parse(text);
      if (!data || Array.isArray(data) || typeof data !== 'object' || Object.keys(data).length > 64 ||
          Object.entries(data).some(([key, value]) =>
            !key.isWellFormed() || key.includes('\0') ||
            (name === skinFile && key === 'radius' ? !Number.isInteger(value) :
              typeof value !== 'string' || !value.isWellFormed() || value.includes('\0'))))
        throw Error('設定の形式が不正です。');
    }
    next[name] = text;
  }
  return Object.freeze(next);
}
