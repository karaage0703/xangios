const consonants = {
  k: 'かきくけこ', s: 'さしすせそ', t: 'たちつてと', c: 'ち', n: 'なにぬねの',
  h: 'はひふへほ', m: 'まみむめも', y: 'やゆよ', r: 'らりるれろ', w: 'わを',
  g: 'がぎぐげご', d: 'だぢづでど', b: 'ばびぶべぼ', p: 'ぱぴぷぺぽ', f: 'ふ',
  z: 'ざじずぜぞ', j: 'じ',
};

// A Japanese reading can end with a pending Latin consonant. Only a matching
// kana continuation consumes it. Other suggestions must keep literal input.
export function completionContext(draft, reading, suffix) {
  const partial = reading.match(/(?:ch|sh|ts|[bcdfghjkmnprstwyz]y?)$/)?.[0];
  if (!partial) return { base: draft, initial: 0 };
  const base = draft.slice(0, -partial.length);
  if (partial === 'n' && /[ぁ-ゖ]$/.test(base) && !base.endsWith('ん')) {
    return { base: base + 'ん', initial: 0 };
  }
  if (suffix && !consonants[partial[0]].includes(suffix[0])) return { base: draft, initial: 0 };
  return { base, initial: -partial.codePointAt(0) };
}
