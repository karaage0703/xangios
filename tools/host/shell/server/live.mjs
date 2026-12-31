// Only serialize public operands. The terminal interprets commands and applies
// them to the current app. There is no remote keyboard or editor on this port.
export function operation(body) {
  const { action, app, position, expression } = body;
  const fields = Object.keys(body).length;
  switch (action) {
    case 'open':
      if (fields === 4 && ['lines', 'lights', 'rise', 'calc'].includes(app))
        return '/' + app;
      break;
    case 'move':
      if (fields === 4 && Number.isInteger(position) && position >= 1 && position <= 9)
        return '/move ' + position;
      break;
    case 'calculate':
      if (
        fields === 4 &&
        typeof expression === 'string' &&
        /^-?[0-9]{1,3}(?:[+-][0-9]{1,3}){1,12}$/.test(expression)
      )
        return '/calc ' + expression;
      break;
    case 'high':
    case 'low':
    case 'reset':
    case 'home':
      if (fields === 3) return '/' + action;
  }
  throw Error('invalid operation');
}

// One immutable snapshot per terminal. Slow displays skip intermediate frames.
// Waiting for a change never runs the guest or extends the terminal lifetime.
export class Screen {
  constructor(view) {
    this.view = view;
    this.sequence = 0;
    this.waiters = new Set();
  }
  publish({ image, state, pending }) {
    if (pending || !state) throw Error('invalid live frame');
    this.state = state;
    this.latest = { image, sequence: ++this.sequence };
    for (const finish of this.waiters) finish(this.latest);
  }
  close() {
    for (const finish of this.waiters) finish(null);
  }
  read(after, signal) {
    if (after > this.sequence) throw Error('invalid sequence');
    if (after < this.sequence) return this.latest;
    if (this.waiters.size >= 8) throw Object.assign(Error('busy'), { status: 429 });
    if (signal.aborted) return null;
    return new Promise((resolve) => {
      const abort = () => finish(null);
      const finish = (value) => {
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        this.waiters.delete(finish);
        resolve(value);
      };
      const timer = setTimeout(abort, 20000);
      signal.addEventListener('abort', abort, { once: true });
      this.waiters.add(finish);
    });
  }
}
