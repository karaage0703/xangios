import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

if (process.argv.length !== 4) throw Error('usage: node tools/tab5/build-layout.mjs LAB OUTPUT');
const lab = resolve(process.argv[2]);
process.env.XOS_DEVICE = resolve(lab, 'device');
const runtime = pathToFileURL(resolve(lab, 'tree/tools/host/shell/runtime/io.mjs'));
const { assembleTable } = await import(runtime);
const source = readFileSync(new URL('landscape.xang', import.meta.url));
writeFileSync(process.argv[3], assembleTable(source));
