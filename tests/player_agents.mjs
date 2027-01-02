import assert from 'node:assert/strict';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import test from 'node:test';
import {prepare} from '../tools/host/shell/portable/prepare.mjs';
import {application} from '../tools/host/player/bridge.mjs';

// Use real guest input and the terminal's own adapters. No provider process is spawned.
test('the launcher and slash commands use the model already selected in this terminal',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'shell-app-'));
  const {MachineRoom,options}=await prepare(dir,{quiet:true});
  const calls=[];
  let slow;
  const model=name=>async (prompt,schema,notify,signal,context)=>{
    calls.push({name,prompt,schema,notify,context});
    if(slow)return new Promise(resolve=>{
      signal.addEventListener('abort',()=>resolve('tap 12 34'),{once:true});
      slow();
    });
    return 'tap 1 2';
  };
  const info={slug:'demo',title:'Demo',crc:'12345678'};
  const player={info,request:application({config:{},width:1280,height:720},info.crc)};
  const room=new MachineRoom({...options,player,initialProvider:'claude',model:model('codex'),
    localModel:model('muse'),claudeModel:model('claude'),cloudModel:model('muse-cloud')});
  t.after(async()=>{await room.close();rmSync(dir,{recursive:true,force:true})});
  const signal=new AbortController().signal;
  const query={prompt:'Explore',state:'Controls'};
  const boot=provider=>room.frame({token:'',event:['draw'],provider});
  const event=(token,...event)=>room.frame({token,event});
  const command=async (token,line)=>{
    await event(token,'key',-2,line,false);
    return event(token,'key',13,'',false);
  };
  const {token}=await room.frame({event:['draw'],token:'',provider:'muse',followShell:true});
  await assert.rejects(room.play({token,...query},signal));
  assert.equal((await command(token,'/apps')).launch,undefined);
  for(const cmd of ['/app demo2','/app other test']){
    const result=await command(token,cmd);
    assert.equal(result.launch,undefined,cmd);
    assert.equal(result.pending,false,cmd);
  }
  for(const [cmd,goal] of [
    ['/app demo',''],['/app',''],['/app demo test 123','test 123'],
    ['/app demo   農場を開いて','農場を開いて']
  ]){
    const result=await command(token,cmd);
    assert.equal(result.launch,info.crc,cmd);
    assert.equal(result.appName,info.slug,cmd);
    assert.equal(result.goal,goal,cmd);
    assert.equal(result.provider,'claude');
    assert.equal(result.pending,false);
    await event(token,'poll');
  }
  assert.equal(calls.length,0);
  for(const name of ['none','muse','muse-cloud','claude','codex']){
    const {token}=await boot(name);
    const opened=await event(token,'play');
    assert.equal(opened.launch,info.crc);
    assert.equal(opened.provider,name);
    const q={token,...query};
    await assert.rejects(room.play({...q,agent:'other'},signal));
    await assert.rejects(room.play({...q,provider:'other'},signal));
    if(name==='none'){
      await assert.rejects(room.play(q,signal));
      assert.equal(calls.length,0);
      continue;
    }
    assert.equal(await room.play(q,signal),'tap 1 2');
    const call=calls.at(-1);
    assert.equal(call.name,name);
    assert.equal(call.schema,'text');
    assert.equal(call.notify,undefined);
    assert.match(call.prompt,/Explore/);
    if(name==='muse-cloud')assert.equal(call.context,room.sessions.get(token).conversation);
    else assert.equal(call.context,false);
    await event(token,'poll');
    await assert.rejects(room.play(q,signal));
  }
  const ready=new Promise(resolve=>{slow=resolve});
  await event(token,'play');
  const pending=room.play({token,...query},signal);
  await ready;
  await assert.rejects(room.play({token,...query},signal));
  const cancelled=assert.rejects(pending);
  await event(token,'poll');
  await cancelled;
  assert.equal(room.active.size,0);
});
