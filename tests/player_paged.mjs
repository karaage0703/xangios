import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {crc32,deflateSync} from 'node:zlib';
import {unpack} from './xaz_fixture.mjs';
import {openPackage} from '../tools/player/wasm/runtime.mjs';
import {loadPlayer} from '../tools/host/player/preview.mjs';

const root=join(import.meta.dirname,'..');
const wasm=readFileSync(join(root,'tools/host/shell/portable/port.wasm'));
const u32=(b,i)=>b.readUInt32LE(i);

function project(t){
  const dir=mkdtempSync(join(tmpdir(),'xaz4-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const write=(path,data)=>writeFileSync(join(dir,path),data);
  mkdirSync(join(dir,'assets/art'),{recursive:true});
  mkdirSync(join(dir,'assets/sounds'));
  write('assets/art/index.json','{}');
  write('assets/ja.json','{"11":"①"}');
  write('app.xapp','{"version":1,"entry":"app.xang","modules":["step.xang"]}');
  write('app.xang','# Test\n# @memory 16384\nstore 576 1\nok\n');
  write('step.xang','copy 25 100 1\nok\n');
  write('player.json',JSON.stringify({width:1280,height:720,bundle:'app.xapp',sounds:['tick.wav']}));
  const wave=Buffer.from('524946462600000057415645666d74201000000001000100803e0000007d00000200100064617461020000000040','hex');
  write('assets/sounds/tick.wav',wave);
  const path=join(dir,'app.bin');
  function build(...args){
    execFileSync(process.execPath,['tools/host/player/build.mjs',dir,path,...args],{cwd:root,stdio:'pipe'});
    return readFileSync(path);
  }
  function replay(image){
    write('replay.bin',image);
    write('actions.txt','1 0 0\n1 99 0\n');
    return execFileSync(process.env.XOS_NATIVE_PLAYER,[join(dir,'replay.bin'),join(dir,'actions.txt')],{stdio:'pipe'});
  }
  return {write,build,path,replay:process.env.XOS_NATIVE_PLAYER&&replay};
}

test('reject a single-stream XAZ3 and an XAZ4 with only its magic changed',async t=>{
  const {build,replay}=project(t);
  const paged=build(),raw=unpack(paged);
  const renamed=Buffer.from(paged);
  renamed.write('XAZ3');
  const legacy=Buffer.concat([renamed.subarray(0,16),deflateSync(raw)]);
  for(const image of [legacy,renamed]){
    await assert.rejects(openPackage(image,wasm),/XAZ4/);
    if(replay)assert.throws(()=>replay(image),err=>err.status===1&&/invalid app header/.test(err.stderr));
  }
});

test('small XAZ4 files share dispatch and audio but keep separate saves',async t=>{
  const {build,write,path,replay}=project(t);
  write('step.xang','copy 25 100 1\ncopy 26 586 1\nok\n');
  const first=build();
  write('player.json',JSON.stringify({width:1280,height:720,bundle:'app.xapp',sounds:['tick.wav'],title:'Other'}));
  const paged=build(),raw=unpack(paged);
  assert.equal(u32(paged,16),raw.indexOf('SFX1')+16);
  assert.notEqual(crc32(paged),crc32(first));
  const saves=new Map();
  const storage={getItem:k=>saves.get(k),setItem:(k,v)=>saves.set(k,v)};
  for(const image of [first,paged]){
    const vm=await openPackage(image,wasm,storage);
    assert.deepEqual([...vm.clips[0]],[0.5]);
    for(const x of [0,99]){
      assert.deepEqual(vm.event(1,x,0).trace.map(([id])=>id),[0,1]);
      assert.equal(vm.ram[100],x);
    }
    vm.event(1,0,2);
    assert.equal(vm.ram[587],-1);
    vm.event(1,0,1);
    assert.ok(saves.has('xangiOS:'+crc32(image).toString(16).padStart(8,'0')));
    assert.equal(vm.event(1,0,2).restored,true);
  }
  if(replay)assert.deepEqual(replay(paged),replay(first));
  for(const size of [raw.length-4,raw.length+4]){
    const bad=Buffer.from(paged);
    bad.writeUInt32LE(size,4);
    await assert.rejects(openPackage(bad,wasm),/Bad size/);
    if(replay)assert.throws(()=>replay(bad),{status:1});
  }
  assert.throws(()=>build('--paged'),/Usage/);
  write('step.xang','store 576 9\nok\n');
  assert.throws(()=>build(),/Module 9/);
  assert.deepEqual(readFileSync(path),paged);
});

test('reject bad lengths, metadata boundary, offsets and zlib pages',async t=>{
  const b=project(t).build(),prefix=u32(b,16);
  const n=Math.ceil(u32(b,4)/65536);
  for(const [pos,value] of [[4,24],[4,29],[4,2**30+4],[8,1],[16,prefix-4],[16,prefix+4],
      [16,prefix+1],[16,5*1024*1024+4],[20,u32(b,20)+1],[20+4*n,b.length-1]]){
    const bad=Buffer.from(b);
    bad.writeUInt32LE(value,pos);
    await assert.rejects(openPackage(bad,wasm));
  }
  await assert.rejects(openPackage(b.subarray(0,22),wasm));
  const corrupt=Buffer.from(b);
  corrupt[corrupt.length-1]^=1;
  await assert.rejects(openPackage(corrupt,wasm));
  const head=Buffer.from(b.subarray(0,28));
  head.writeUInt32LE(65536,4);
  head.writeUInt32LE(28,20);
  for(const page of [Buffer.alloc(0),Buffer.alloc(65601),deflateSync(Buffer.alloc(65535)),
      deflateSync(Buffer.alloc(65537))]){
    head.writeUInt32LE(28+page.length,24);
    await assert.rejects(openPackage(Buffer.concat([head,page]),wasm),/Bad (page )?size/);
  }
});

// Deterministic RGB noise keeps the encoded file above the old 9 MiB picker cap.
function noisePNG(width=1280,height=720){
  function chunk(name,bytes){
    const b=Buffer.alloc(12+bytes.length);
    b.writeUInt32BE(bytes.length);
    b.write(name,4);
    bytes.copy(b,8);
    b.writeUInt32BE(crc32(b.subarray(4,-4)),b.length-4);
    return b;
  }
  const header=Buffer.alloc(13),stride=width*3+1,data=Buffer.alloc(stride*height);
  header.writeUInt32BE(width);
  header.writeUInt32BE(height,4);
  header[8]=8;
  header[9]=2;
  let seed=42;
  for(let i=0;i<data.length;i++){
    seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    if(i%stride)data[i]=seed>>>24;
  }
  return Buffer.concat([Buffer.from('89504e470d0a1a0a','hex'),chunk('IHDR',header),
    chunk('IDAT',deflateSync(data)),chunk('IEND',Buffer.alloc(0))]);
}

test('XAZ4 spans the 8 MiB boundary with a four-byte final page',async t=>{
  const {write,build,replay}=project(t);
  write('assets/art/tile.png',noisePNG(128,128));
  write('assets/art/index.json',JSON.stringify(Object.fromEntries(
    Array.from({length:126},(_,i)=>[20+i,['tile.png',0,0]]))));
  function sized(padding){
    write('player.json',JSON.stringify({width:1280,height:720,bundle:'app.xapp',title:'x'.repeat(padding)}));
    return build();
  }
  const extra=8*1024*1024-u32(sized(0),4);
  for(const tail of [0,4]){
    const image=sized(extra+tail);
    assert.equal(unpack(image).length,8*1024*1024+tail);
    await openPackage(image,wasm);
    if(replay)assert.match(replay(image).toString(),/^events=2 /);
  }
});

test('large XAZ4 atlas boots in the shell and uses bounded WASM memory',async t=>{
  const {write,build,path}=project(t);
  write('assets/art/noise.png',noisePNG());
  write('assets/art/index.json',JSON.stringify(Object.fromEntries(
    [20,21,22,23].map(id=>[id,['noise.png',0,0]]))));
  write('step.xang','store 27 1\nstore 8192 2\nstore 8195 23\nstore 8196 100\nok\n');
  const b=build();
  assert.ok(b.length>9*1024*1024);
  assert.ok(u32(b,4)>8*1024*1024);
  const raw=unpack(b);
  assert.equal(raw.toString('ascii',u32(raw,16),u32(raw,16)+4),'XSQT');
  const bad=Buffer.from(b);
  bad.writeUInt32LE(u32(b,20),24);
  await assert.rejects(openPackage(bad,wasm),/page size/);
  const grow=t.mock.method(WebAssembly.Memory.prototype,'grow');
  const vm=await openPackage(b,wasm);
  vm.event(0);
  const pixels=new Uint32Array(1280*720);
  vm.draw(pixels);
  assert.equal(pixels[0],0xff389316);
  const player=await loadPlayer(path);
  assert.equal(player.info.crc,crc32(b).toString(16).padStart(8,'0'));
  assert.ok(player.html.includes(b.subarray(0,30).toString('base64')));
  assert.ok(grow.mock.calls.every(call=>call.arguments[0]<10));
});
