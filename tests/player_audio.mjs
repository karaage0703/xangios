import {test} from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {unpack,repack} from './xaz_fixture.mjs';
import {fileURLToPath} from 'node:url';
import {packSamples} from '../tools/host/player/samples.mjs';
import {openPackage} from '../tools/player/wasm/runtime.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
function wave(samples=3){
  const b=Buffer.alloc(44+2*samples);
  b.write('RIFF'); b.writeUInt32LE(b.length-8,4); b.write('WAVEfmt ',8);
  b.writeUInt32LE(16,16); b.writeUInt16LE(1,20); b.writeUInt16LE(1,22);
  b.writeUInt32LE(16000,24); b.writeUInt32LE(32000,28);
  b.writeUInt16LE(2,32); b.writeUInt16LE(16,34);
  b.write('data',36); b.writeUInt32LE(2*samples,40);
  b.writeInt16LE(-32768,44); b.writeInt16LE(16384,46);
  return b;
}

test('only declared mono PCM files can become one-based sound slots',t=>{
  const dir=mkdtempSync(join(tmpdir(),'xang-clips-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  mkdirSync(join(dir,'sounds'));
  assert.equal(packSamples(dir).length,0);
  const b=wave(),path=join(dir,'sounds/tick.wav');
  writeFileSync(path,b);
  assert.equal(packSamples(dir,['tick.wav']).length,20);
  for(const list of [null,'tick.wav',['../tick.wav'],Array(33).fill('tick.wav')])
    assert.throws(()=>packSamples(dir,list));
  for(const pos of [0,4,8,12,16,20,22,24,28,32,34,36,40]){
    const invalid=Buffer.from(b);
    invalid[pos]^=1;
    writeFileSync(path,invalid);
    assert.throws(()=>packSamples(dir,['tick.wav']));
  }
});

test('sound bank round trips through the app, respects mute and rejects invalid data',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'xang-sfx-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const write=(name,body)=>writeFileSync(join(dir,name),body);
  for(const path of ['assets/art','assets/sounds'])mkdirSync(join(dir,path),{recursive:true});
  write('assets/art/index.json','{}');write('assets/ja.json','{}');
  // Place the last sample and its padding on the next page.
  const samples=32769,clip=wave(samples);
  clip.writeInt16LE(-16384,clip.length-2);
  write('assets/sounds/tick.wav',clip);
  write('player.json',JSON.stringify({width:1280,height:720,bundle:'app.xapp',sounds:['tick.wav']}));
  write('app.xapp','{"version":1,"entry":"app.xang"}');
  write('app.xang',`# Test
# @memory 16384
load r0 25
store 594 0-r0
copy 26 588 1
load r0 596
store 596 1+r0
ok
`);
  const file=join(dir,'app.bin');
  execFileSync(process.execPath,['tools/host/player/build.mjs',dir,file],{cwd:root});
  const wasm=readFileSync(join(root,'tools/host/shell/portable/port.wasm'));
  const bytes=readFileSync(file),vm=await openPackage(bytes,wasm);
  vm.event(0);
  assert.equal(vm.clips[0].length,samples);
  assert.deepEqual(Array.from(vm.clips[0].slice(0,3)),[-1,.5,0]);
  assert.equal(vm.clips[0].at(-1),-.5);
  assert.deepEqual(vm.event(1,1,50).sounds,[[-1,0,50]]);
  assert.deepEqual(vm.event(1,1,0).sounds,[]);
  assert.throws(()=>vm.event(1,2,10),/selector/);
  assert.equal(vm.ram[588],0);
  const plain=unpack(bytes),at=plain.indexOf('SFX1');
  assert.ok(at>0);
  const native=process.env.XOS_NATIVE_PLAYER;
  write('actions.txt','1 1 50\n1 1 0\n');
  const run=()=>execFileSync(native,[file,join(dir,'actions.txt')],{stdio:'pipe'});
  if(native)assert.match(run().toString(),/^events=2 /);
  for(const [pos,value] of [[0,0],[4,0],[4,33],[8,0],[8,48001],[12+2*samples,1]]){
    const raw=Buffer.from(plain);
    if(pos===12+2*samples)raw.writeUInt16LE(value,at+pos);
    else raw.writeUInt32LE(value,at+pos);
    const bad=repack(bytes,raw);
    await assert.rejects(openPackage(bad,wasm),/SFX1|clip/);
    write('app.bin',bad);
    if(native)assert.throws(run);
  }
});
