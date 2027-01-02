import {crc32} from 'node:zlib';
import {readFileSync,writeFileSync,lstatSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {resolve,basename} from 'node:path';
import {fileURLToPath} from 'node:url';
import {application} from './bridge.mjs';
import {openPackage} from '../../player/wasm/runtime.mjs';

async function readPackage(path,wasm,snapshot){
  const image=snapshot??embed(path);
  const vm=await openPackage(image,wasm);
  vm.event(0);
  vm.draw(new Uint32Array(vm.width*vm.height));
  return {image,vm};
}

function embed(path){
  const st=lstatSync(path);
  // HTML embeds the entire base64 string plus the player in one JS module.
  if(!st.isFile()||st.size>128*1024*1024)
    throw Error('Expected a regular .bin file up to 128 MiB for embedding. Use --player for larger files.');
  return readFileSync(path);
}

// A standalone player ships the runtime once. The user supplies a local .bin.
export async function render(path){
  const pkg=path===null?null:await readPackage(path,readFileSync(new URL('../shell/portable/port.wasm',import.meta.url)));
  return page(pkg?.image,false);
}

function page(image,embedded){
  const read=file=>readFileSync(new URL(file,import.meta.url));
  const wasm=read('../shell/portable/port.wasm');
  const fields={
    EMBEDDED:String(embedded),
    SHA:image ? createHash('sha256').update(image).digest('hex') : '',
    IMAGE:image ? image.toString('base64') : '',WASM:wasm.toString('base64'),
    PLAYER:read('../../player/wasm/runtime.mjs')+'\n'+read('browser.mjs')
  };
  return Buffer.from(read('index.html').toString().replace(/@(EMBEDDED|SHA|IMAGE|WASM|PLAYER)@/g,(_,key)=>fields[key]));
}

export async function loadPlayer(path,snapshot){
  const {image,vm}=await readPackage(path,readFileSync(new URL('../shell/portable/port.wasm',import.meta.url)),snapshot);
  const name=basename(path).slice(0,-4);
  const slug=/^[a-zA-Z0-9_-]{1,32}$/.test(name)?name:'game';
  const title=[...String(vm.config.title||slug).replace(/[\x00-\x1f\x7f]/g,' ')].slice(0,40).join('');
  const crc=crc32(image).toString(16).padStart(8,'0');
  return {info:{slug,title,crc},image:snapshot,html:page(snapshot?null:image,true),request:application(vm,crc)};
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const [image,output]=process.argv.slice(2);
  if(!image||!output||process.argv.length!==4)throw Error('Usage: node preview.mjs APP.bin|--player OUTPUT.html');
  writeFileSync(output,await render(image==='--player' ? null : image));
}
