// The controller sees a declared window, never a pointer into guest RAM.
// The local controller reuses the portable xang editor.
import { appFile, overlay } from '../runtime/edits.mjs';
import { App } from './app.mjs';
import { validateFrame } from './app-layout.mjs';
import { changes } from './author.mjs';

export class AppAgent {
  constructor(guest) {
    this.guest = guest;
    this.previous = null;
  }

  snapshot() {
    const { ram, spec: { observe, action }, ticking } = this.guest.app;
    return {
      observe: observe ? Array.from(ram.subarray(observe.start, observe.end)) : [],
      actionWords: action ? action.end - action.start : 0,
      ticking, editable: true, undo: !!this.previous,
    };
  }

  prepare(id, before, after) {
    const { volume, app } = this.guest;
    // Reuse the bounded single-file editor without giving it a user path.
    const base = id ? { [appFile]: app.program.source(id) } : volume;
    const files = changes([{ path: appFile, op: 'replace', before, after }], base);
    const edited = overlay(base, files);
    const next = id ? volume : edited;
    const program = app.program?.revise(id, edited[appFile]);
    const candidate = new App(next[appFile], null, program);
    candidate.check();
    // A different memory layout starts from its own boot state. Undo still
    // holds the complete old instance, including its modified data pages.
    if (candidate.spec.compatibility === app.spec.compatibility) {
      validateFrame(candidate.spec, app.ram);
      candidate.ram = app.ram.slice();
      candidate.pages = app.pages;
      candidate.check();
    }
    return { volume: next, app: candidate };
  }

  run({ action, values, before, after, id = 0 }) {
    const g = this.guest;
    const { app, volume } = g;
    const saved = app.ram;
    const pages = app.pages;
    try {
      if (action === 'act') app.event(3, 0, 0, values);
      else if (action === 'tick' && app.ticking) app.event(2);
      else if (action === 'source')
        return { op: 'source', source: id ? app.program.source(id) : volume[appFile] };
      else {
        const next = action === 'edit' ? this.prepare(id, before, after)
          : action === 'undo' && this.previous;
        if (!next) throw Error('アプリの操作が無効です。');
        g.volume = next.volume;
        g.session.app = g.app = next.app;
      }
      const frame = g.paint();
      if (action === 'edit') {
        this.previous = { app, volume };
        frame.state.restarted = g.app.spec.compatibility !== app.spec.compatibility;
      }
      if (action === 'undo') this.previous = null;
      frame.state.undo = !!this.previous;
      return frame;
    } catch (error) {
      app.ram = saved;
      app.pages = pages;
      g.volume = volume;
      g.session.app = g.app = app;
      return { op: 'rejected', reason: error.code ? 'アプリの読み込み失敗' : error.message.slice(0, 150) };
    }
  }
}
