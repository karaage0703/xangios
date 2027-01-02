// Both launchers build the same guest tree. Only copy the inputs we ship.
import fs from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const source = fileURLToPath(new URL('../../../../', import.meta.url));
const base = 'tools/host/shell';
const external = 'tools/host/external';
const tree = process.argv[2];
const samples = process.argv[3] === '--samples';
const portable = process.env.XOS_PORTABLE === '1';
// Only expose programs that are part of the running editor and display.
const omit = new Set(portable ? ['app', 'd_theme'] : ['a_compare', 'a_edit', 'a_operation']);
function copy(from, to = from, replace = false) {
  const target = join(tree, to);
  fs.mkdirSync(dirname(target), { recursive: true });
  fs.copyFileSync(join(source, from), target, replace ? 0 : fs.constants.COPYFILE_EXCL);
}
function collect(dir, extension, dest) {
  for (const item of fs.readdirSync(join(source, dir), { recursive: true, withFileTypes: true })) {
    if (!item.isFile() || !item.name.endsWith(extension)) continue;
    if (dest === 'os' && omit.has(item.name.slice(0, -extension.length))) continue;
    const path = join(item.parentPath, item.name);
    const from = relative(source, path);
    copy(from, dest ? join(dest, item.name) : from);
  }
}
fs.mkdirSync(tree);
copy(base + '/os/ports.json', 'os/ports.json');
const programs = JSON.parse(fs.readFileSync(join(source, base, 'os/programs.json')));
if (portable) {
  for (const [id] of programs.app.stages) omit.add(id);
} else {
  // Stable file and call numbers. Editing an app never rewrites the system
  // table, shifts another app, or asks the model to construct a filename.
  const { instances, ...slot } = programs.app;
  for (let index = 1; index <= instances; ++index) {
    const id = index === 1 ? 'app' : 'app' + index;
    programs[id] = { ...slot, app: index };
    if (index > 1) copy(base + '/os/system/app.xang', 'os/' + id + '.xang');
  }
}
for (const name of omit) delete programs[name];
fs.writeFileSync(join(tree, 'os/programs.json'), JSON.stringify(programs), { flag: 'wx' });
collect(base + '/os', '.xang', 'os');
copy(base + '/runtime/io.mjs');
copy(base + '/runtime/app-limits.mjs');
copy(base + '/runtime/edits.mjs');
collect(base + '/server', '.mjs');
const editor = portable ? ['author', 'editor_wire', 'app-agent', 'program'] : ['xang'];
for (const name of ['app', 'app-layout', 'display', 'guest', 'prediction', 'source', 'terminal', ...editor])
  copy(base + '/guest/' + name + '.mjs');
copy(base + '/guest/codex.json');
if (portable) {
  for (const name of ['a_control.xang', 'd_skin.xang', 'user.xang'])
    copy(base + '/portable/' + name, 'os/' + name, true);
  copy(base + '/os/commands.json', 'os/commands.json');
  copy(external + '/skin.json');
  copy(base + '/portable/author.txt', external + '/author.txt');
} else {
  copy(base + '/guest/select.txt');
  copy(base + '/guest/author.txt');
  copy(base + '/guest/app.txt');
}
copy(portable ? base + '/portable/rewrite.txt' : external + '/rewrite.txt', external + '/rewrite.txt');
for (const file of ['pixels.html', 'watch.html'])
  copy(external + '/' + file);
for (const dir of ['apps/xang', 'apps/inference']) collect(dir, '.bin');
copy(base + (samples ? '/samples' : '/guest') + '/chat.txt', external + '/chat.txt');
if (samples) {
  // The sample disk replaces the standard terminal's frame, operation and reply.
  for (const file of fs.readdirSync(join(source, base, 'samples')))
    if (file.endsWith('.xang')) copy(join(base, 'samples', file), join('os', file), true);
  copy('samples/assets/panel_art.bin', 'assets/panel_art.bin');
  collect('samples/apps', '.bin', 'apps');
  await import('./samples.mjs');
}
