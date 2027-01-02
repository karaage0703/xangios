import test from 'node:test';
import assert from 'node:assert/strict';
import {crc32,deflateSync} from 'node:zlib';
import {application} from '../tools/host/player/bridge.mjs';

const hex=buf=>crc32(buf).toString(16).padStart(8,'0');
const crc='41ec8e78';
const app={width:1280,height:720,labels:{},
  config:{handoff:true,observe:[[50,1]],prompt:'Explore',guide:'Tap to play'}};
function packet(seq,{enable=1,requested=enable,n=65536,id=50,image=crc}={}){
  const bytes=Buffer.alloc(n);
  bytes.writeInt32LE(requested,590*4);
  bytes.writeInt32LE(-15,50*4);
  bytes.writeInt32LE(123456,51*4);
  const data=deflateSync(bytes);
  return ['@XOS1',image,id,seq,enable,hex(data),data.toString('hex')].join(' ');
}
function serial(request,goal){
  const run=application(app,crc);
  const lines=[],tab={goal},signal=new AbortController().signal;
  return {lines,read:line=>run(tab,{line},signal,request,l=>lines.push(l))};
}

test('USB matches the mounted app, exposes declared cells and validates actions',async ()=>{
  const calls=[];
  const replies=['tap 10 20','hold 70 0','drag 1 2 3 4','wait','tap 1 720','done'];
  const {lines,read}=serial(async prompt=>{
    calls.push(prompt);
    return replies.shift();
  },'Play');
  for(const [i,out] of ['1 10 20 0 0','5 70 0 0 0','4 3 4 1 2','2 0 0 0 0','0 0 0 0 0','9 0 0 0 0'].entries()){
    await read(packet(i+1));
    await read(packet(i+1));
    const prefix='@ACT1 50 '+(i+1)+' ';
    assert.deepEqual(lines.splice(0),[prefix+'8 0 0 0 0\n',prefix+out+'\n']);
  }
  assert.equal(calls.length,6);
  assert.match(calls[0],/Play\nTap to play/);
  assert.match(calls[0],/RAM 50\.\.50 -15\nRecent inputs $/);
  assert.doesNotMatch(calls[0],/123456/);
  assert.match(calls[1],/Recent inputs tap 10 20$/);
  for(const line of [packet(7,{image:'00000000'}),packet(7,{enable:2}),
    packet(7,{requested:0}),packet(7,{n:65535}),packet(7,{n:65537}),
    packet(7).replace(/ [a-f0-9]{8} ([a-f0-9]+)$/,' broken $1')]){
    await read(line);
    assert.deepEqual(lines.splice(0),['@ACT1 50 7 0 0 0 0 0\n']);
  }
  assert.equal(calls.length,6);
  const off=application({...app,config:{}},crc);
  await assert.rejects(off({},{line:packet(8)},null,()=>{},()=>{}),/Invalid USB/);
});

test('takeover and a new session discard in-flight answers',async ()=>{
  const jobs=[];
  const {read,lines}=serial((prompt,signal)=>new Promise(resolve=>jobs.push({signal,resolve,prompt})));
  const a=read(packet(1));
  await read('@END1 51');
  assert.ok(!jobs[0].signal.aborted);
  await read('@END1 50');
  assert.ok(jobs[0].signal.aborted);
  const b=read(packet(1,{id:55}));
  const c=read(packet(1,{id:56}));
  assert.ok(jobs[1].signal.aborted);
  for(const job of jobs)job.resolve('tap 1 2');
  await Promise.all([a,b,c]);
  assert.match(jobs[2].prompt,/Explore\nTap to play/);
  assert.deepEqual(lines.filter(l=>!l.includes(' 8 ')),['@ACT1 56 1 1 1 2 0 0\n']);
});
