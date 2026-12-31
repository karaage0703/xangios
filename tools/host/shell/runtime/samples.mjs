// Install only the extra terminal programs and ports used by the sample disk.
import fs from 'node:fs';
import { join } from 'node:path';

const read = (path) => JSON.parse(fs.readFileSync(path));
const sample = (name) => read(new URL('../samples/' + name, import.meta.url));
function update(path, patch) {
  const file = join(process.argv[2], path);
  const data = read(file);
  patch(data);
  fs.writeFileSync(file, JSON.stringify(data, null, path === 'os/ports.json' ? 0 : 2) + '\n');
}

update('os/programs.json', (programs) => Object.assign(programs, sample('programs.json')));
update('os/ports.json', (ports) => {
  ports.samples = true;
  ports.t.rom = sample('rom.json');
});
if (process.env.XOS_PORTABLE === '1') update('tools/host/external/skin.json', (skin) => {
  skin.prompt = '/panel でサンプル一覧';
});
update('tools/host/shell/guest/codex.json', ({ chat }) => {
  chat.properties.action.enum.push('operate');
});
