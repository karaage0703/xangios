// Only the running OS chooses the disk, source and destination of a write.
import { assemble, appSlots, programNames, root, run } from '../runtime/io.mjs';
import { original, readGuide } from './source.mjs';

const targets = new Set(programNames.map(id => 'os/' + id + '.xang'));
for (const slot of appSlots) targets.delete(slot.name);
const guide = name => readGuide(root, 'tools/host/shell/guest/' + name + '.txt');

// Quote the exact code points so the model doesn't guess Japanese characters.
function commandGuide(goal) {
  const hints = [
    '入力長はセル32、文字は33から順に比較します。完全一致したときだけセル25に6、768に返信長、769から返信の文字を書きます。',
    '比較の例。長さが2なら先へ進み、不一致なら ok の1行で終了します。goto の後には必ず定義済みのラベル名が必要です。',
    'load r0 32', 'eq r0 2 first', 'ok', ':first', 'load r0 33',
  ];
  for (const [, text] of goal.matchAll(/「([^」]+)」/gu)) {
    const codes = Array.from(text, c => c.codePointAt(0));
    hints.push('「' + text + '」は' + codes.length + '文字。文字コードは順に ' + codes.join(' '));
  }
  return hints.join('\n');
}

export async function selectSource(goal, infer, active) {
  if (!goal.trim()) throw Error('編集依頼が必要です。');
  const selection = [guide('select'), ...targets];
  const next = appSlots.find(slot => !slot.installed);
  if (active) selection.push('現在の画面は自作アプリ ' + active.name + '（改造用）');
  if (next) selection.push('新規作成用', next.name);
  selection.push('今回 ' + goal);
  const choice = await infer(selection.join('\n'), 'text');
  const name = typeof choice === 'string' && choice.trim();
  const app = name && (name === next?.name || name === active?.name);
  if (!app && !targets.has(name)) throw Error('編集するxangを特定できません。');
  const source = original(root, name).toString('ascii');
  const ram = new Int32Array(34);
  const instruction = app ? guide('app') :
    guide('author') + (name === 'os/user.xang' ? '\n' + commandGuide(goal) : '');
  // One control state per request. Syntax errors and failed boots consume
  // the same budget, without reselecting a file or reading a failed version.
  return async function propose(feedback = '') {
    ram[24] = feedback ? 1 : 0;
    for (;;) {
      if (run('a_control', ram, 8192)[32] !== 0)
        throw Error(feedback || '自己編集を中止しました。');
      const prompt = [
        instruction, '今回の依頼', goal, '対象 ' + name, '残り試行回数 ' + ram[33],
        feedback && '前回のエラー ' + feedback.slice(0, 500),
        '現在のソース', source,
      ].filter(Boolean).join('\n');
      // A transport failure is final, even if a prefix would assemble.
      const reply = await infer(prompt, 'text');
      if (typeof reply !== 'string' || !reply.trim() || Buffer.byteLength(reply) > 49152)
        throw Error('生成が完了しませんでした。');
      try {
        if (/[^\t\n\r -~]/.test(reply) || reply.includes('```'))
          throw Error('ASCIIのxang本文だけを返してください。');
        if (reply.trim() === source.trim()) throw Error('変更がありません。');
        const bytes = Buffer.from(reply);
        assemble(bytes);
        ram[24] = 2;
        if (run('a_control', ram, 8192)[32] !== 1) throw Error('編集を拒否しました。');
        return { summary: name + ' を変更', files: { [name]: bytes.toString('base64') } };
      } catch (error) {
        feedback = error.message;
        const line = /^xang line (\d+)/.exec(feedback);
        if (line) {
          const lines = reply.split('\n');
          const at = Math.min(Number(line[1]), lines.length);
          feedback += '\n失敗した案の該当箇所付近\n' + lines.slice(Math.max(0, at - 3), at + 1).join('\n');
        }
        ram[24] = 1;
      }
    }
  };
}
