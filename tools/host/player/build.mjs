// Build one XAZ4 application image, independent of app size and target.
import {execFileSync} from 'node:child_process';
import {openSync,closeSync,readSync,statSync,readFileSync,writeFileSync,realpathSync,mkdtempSync,rmSync} from 'node:fs';
import {resolve,join,relative,isAbsolute} from 'node:path';
import {tmpdir} from 'node:os';
import {pathToFileURL} from 'node:url';
import {deflateSync} from 'node:zlib';
import {loadBundle} from '../shell/portable/bundle.mjs';
import {packSamples} from './samples.mjs';
import {layout} from '../shell/guest/app-layout.mjs';
import {openPackage,maxArchiveBytes,pageBytes,maxCompressedPage,maxPrefixBytes} from '../../player/wasm/runtime.mjs';

// Stream the bitmap payload through a single page buffer. XAR2 offsets
// address the uncompressed byte stream, including pages split inside XSQT.
function compress(parts,size,width,height,prefix){
  const pages=Math.ceil(size/pageBytes);
  const header=Buffer.alloc(20+4*(pages+1));
  header.write('XAZ4');
  header.writeUInt32LE(size,4);
  header.writeUInt32LE(width,8);
  header.writeUInt32LE(height,12);
  header.writeUInt32LE(prefix,16);
  header.writeUInt32LE(header.length,20);
  const chunks=[header],page=Buffer.allocUnsafe(pageBytes);
  let used=0,physical=header.length;
  function flush(){
    const chunk=deflateSync(page.subarray(0,used),{level:9});
    physical+=chunk.length;
    if(chunk.length>maxCompressedPage)throw Error('Compressed page too large');
    header.writeUInt32LE(physical,20+4*chunks.length);
    chunks.push(chunk);
    used=0;
  }
  for(const part of parts){
    for(let pos=0;pos<part.length;){
      const copied=part.copy(page,used,pos);
      used+=copied;
      pos+=copied;
      if(used===page.length)flush();
    }
  }
  if(used)flush();
  return Buffer.concat(chunks,physical);
}

function* atlasPayload(path,offset,size){
  const fd=openSync(path,'r'),block=Buffer.allocUnsafe(pageBytes);
  try{
    while(offset<size){
      const n=readSync(fd,block,0,Math.min(block.length,size-offset),offset);
      if(!n)throw Error('Truncated atlas');
      yield block.subarray(0,n);
      offset+=n;
    }
  }finally{
    closeSync(fd);
  }
}

const [source,output]=process.argv.slice(2);
if(!source||!output||process.argv.length!==4)throw Error('Usage: node build.mjs PROJECT_DIR OUTPUT.bin');
const root=realpathSync(source);
const config=JSON.parse(readFileSync(join(root,'player.json'),'utf8'));
const {width,height,bundle:path,sounds,...ui}=config;
if(!((width===1280&&height===720)||(width===720&&height===1280)))throw Error('Expected 1280x720 or 720x1280');
const manifest=realpathSync(resolve(root,path));
const name=relative(root,manifest);
if(name.startsWith('..')||isAbsolute(name))throw Error('Bundle outside project');
const shell=join(import.meta.dirname,'../shell'),device=join(shell,'portable');
const tmp=mkdtempSync(join(tmpdir(),'xang-player-'));
try{
  const {app,bundle}=loadBundle(manifest,tmp);
  const spec=layout(app);
  if(spec.words!==16384||bundle.pages||spec.tiles||spec.sprites.size)
    throw Error('Player requires @memory 16384 and uses the frame list instead of shell sprites, tiles or pages');
  process.env.XOS_PORTABLE='1';
  process.env.XOS_DEVICE=device;
  const tree=join(tmp,'tree');
  execFileSync(process.execPath,[join(shell,'runtime/stage.mjs'),tree]);
  const staged=f=>import(pathToFileURL(join(tree,'tools/host/shell',f)));
  const {assembleTable}=await staged('runtime/io.mjs');
  const {moduleImage}=await staged('guest/program.mjs');
  const tables=bundle.modules.map((file,i)=>{
    try{return i?moduleImage(readFileSync(join(bundle.directory,i+'.xang'))):assembleTable(app)}
    catch(error){throw Error(file+': '+error.message)}
  });
  const assets=join(root,'assets'), atlas=join(tmp,'atlas.dat');
  const font=process.env.XANG_FONT??'/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc';
  execFileSync('uv',['run',join(import.meta.dirname,'atlas.py'),assets,font,atlas],{stdio:'inherit'});
  const atlasSize=statSync(atlas).size,count=tables.length;
  if(atlasSize>maxArchiveBytes)throw Error('Atlas exceeds 1 GiB');
  // Keep the optional control captions and help in the binary, alongside the bitmaps.
  const json=Buffer.from(JSON.stringify({ui,labels:JSON.parse(readFileSync(join(assets,'ja.json'),'utf8'))}));
  if(json.length>256*1024)throw Error('Too much metadata');
  const audio=packSamples(assets,sounds);
  const padded=4+Math.ceil(json.length/4)*4;
  const metadata=Buffer.alloc(padded+audio.length);
  metadata.writeUInt32LE(json.length+(audio.length ? 0x80000000 : 0));
  json.copy(metadata,4);
  audio.copy(metadata,padded);
  const dir=Buffer.alloc(4*(5+count));
  const set=(at,value)=>dir.writeUInt32LE(value,at*4);
  dir.write('XAR2');set(2,spec.words);set(3,count);
  const fd=openSync(atlas,'r');
  let pixels;
  try{
    const countBytes=Buffer.alloc(4);
    if(readSync(fd,countBytes)!==4)throw Error('Missing atlas');
    const n=countBytes.readUInt32LE();
    if(n>65535)throw Error('Invalid atlas count');
    pixels=Buffer.alloc(4+20*n);
    countBytes.copy(pixels);
    if(readSync(fd,pixels,4,20*n)!==20*n)throw Error('Truncated atlas directory');
  }finally{
    closeSync(fd);
  }
  const n=pixels.readUInt32LE(),prefix=dir.length+pixels.length+metadata.length;
  if(prefix>maxPrefixBytes)throw Error('Prefix exceeds 5 MiB');
  for(let i=0;i<n;i++){
    const off=20+20*i;
    if(pixels.readUInt32LE(off))pixels.writeUInt32LE(pixels.readUInt32LE(off)+dir.length+metadata.length,off);
  }
  let at=dir.length+atlasSize+metadata.length;
  for(const [i,table] of tables.entries()){
    set(i+4,at);
    at+=table.length;
  }
  set(count+4,at);set(1,at);
  if(at>maxArchiveBytes)throw Error('Archive exceeds 1 GiB');
  function* parts(){
    yield dir;
    yield pixels;
    yield metadata;
    yield* atlasPayload(atlas,pixels.length,atlasSize);
    yield* tables;
  }
  const image=compress(parts(),at,width,height,prefix);
  const vm=await openPackage(image,readFileSync(join(device,'port.wasm')));
  vm.event(0);
  vm.draw(new Uint32Array(width*height));
  writeFileSync(output,image);
  console.log(output,width+'x'+height,count+' programs',image.length+' bytes');
} finally {
  rmSync(tmp,{recursive:true,force:true});
}
