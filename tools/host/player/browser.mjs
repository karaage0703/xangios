const el=id=>document.getElementById(id);
function bytes(text){
  const raw=atob(text),out=new Uint8Array(raw.length);
  for(let i=0;i<raw.length;i++)out[i]=raw.charCodeAt(i);
  return out;
}
const log=t=>el('log').textContent=t;
const wasm=bytes(port);
// Access storage lazily so denied access becomes a guest-visible save error.
const storage={
  getItem:key=>localStorage.getItem(key),
  setItem:(key,value)=>localStorage.setItem(key,value)
};
// Wait for commit, not just request success. An aborted put keeps the old Blob.
function library(mode,operation){
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open('xangiOS-player',1);
    request.onupgradeneeded=()=>request.result.createObjectStore('apps');
    request.onerror=()=>reject(request.error);
    request.onblocked=()=>{
      // A blocked open can still succeed later. Never run a rejected write.
      request.onsuccess=()=>request.result.close();
      reject(Error('別のタブを閉じてください'));
    };
    request.onsuccess=()=>{
      const db=request.result;
      try{
        const tx=db.transaction('apps',mode);
        tx.onabort=()=>reject(tx.error||Error('保存先の操作が中断されました'));
        const result=operation(tx.objectStore('apps'));
        tx.oncomplete=()=>resolve(result.result);
      }catch(error){reject(error)}
      finally{db.close()}
    };
  });
}

async function checkPackage(image,saves){
  const app=await openPackage(image,wasm,saves);
  app.event(0);
  app.draw(new Uint32Array(app.width*app.height));
  return app;
}

function choosePackage(){
  const picker=el('picker'),list=el('apps');
  picker.hidden=false;
  return new Promise(resolve=>{
    async function run(action){
      if(picker.inert)return;
      picker.inert=true;
      log('');
      try{await action()}
      catch(error){log('操作できませんでした。'+error.message)}
      finally{picker.inert=false}
    }
    async function launch(image){
      const app=await checkPackage(image,storage);
      await showHash(image);
      picker.hidden=true;
      resolve(app);
    }
    async function refresh(){
      let names;
      try{
        names=await library('readonly',store=>store.getAllKeys());
      }catch{
        el('add').hidden=true;
        el('hint').textContent='保存先を利用できません。端末の .bin ファイルを保存せずに開けます。';
        list.replaceChildren();
        return;
      }
      el('add').hidden=false;
      list.replaceChildren();
      for(const name of names){
        const row=document.createElement('li');
        const open=document.createElement('button'),remove=document.createElement('button');
        open.textContent=name;
        open.onclick=()=>run(async()=>{
          const blob=await library('readonly',store=>store.get(name));
          if(!blob){await refresh();return log('アプリが見つかりません。')}
          await launch(new Uint8Array(await blob.arrayBuffer()));
        });
        remove.textContent='削除';
        remove.setAttribute('aria-label',name+' を削除');
        remove.onclick=()=>run(async()=>{
          if(!confirm(name+' を一覧から削除しますか？'))return;
          await library('readwrite',store=>store.delete(name));
          await refresh();
          log(name+' を削除しました。');
        });
        row.append(open,remove);
        list.append(row);
      }
    }
    for(const input of [el('install'),el('file')]){
      input.onchange=()=>run(async()=>{
        const file=input.files[0];
        input.value='';
        if(!file)return;
        const install=input===el('install');
        if(install&&(!/\.bin$/i.test(file.name)||!validAppName(file.name.slice(0,-4))))
          throw Error('NAME.bin の NAME は半角英数字で始め、半角英数字・_・- の32文字以内で、予約名を避けてください。');
        if(!file.size||file.size>maxPackageBytes)throw Error('ファイルサイズが範囲外です');
        const image=new Uint8Array(await file.arrayBuffer());
        if(!install)return launch(image);

        // Validate with isolated saves. Registration must not change guest state.
        await checkPackage(image);
        const name=file.name.toLowerCase();
        try{
          await library('readwrite',store=>store.put(new Blob([image]),name));
        }catch{
          return log('保存できませんでした。「保存せず開く」から起動できます。');
        }
        await refresh();
        log(name+' を保存しました。');
      });
    }
    run(refresh);
  });
}
async function showHash(image){
  if(!globalThis.crypto?.subtle)return;
  const digest=await crypto.subtle.digest('SHA-256',image);
  el('hash').title=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
}

async function boot(){
  if(binary)return openPackage(bytes(binary),wasm,storage);
  if(!embedded)return choosePackage();
  const response=await fetch('./image'+location.search);
  if(!response.ok)throw Error('シェルからもう一度開いてください');
  const image=new Uint8Array(await response.arrayBuffer());
  await showHash(image);
  return openPackage(image,wasm,storage);
}
const vm=await boot()
  .catch(error=>{log('起動できません '+error.message);throw error});
el('hash').textContent=el('hash').title.slice(0,12);
el('another').hidden=!!binary||embedded;
el('another').onclick=()=>location.reload();
let session, paused=embedded;
const online=()=>session&&session.model!=='none';
const names={codex:'Codex',muse:'Muse',claude:'Claude','muse-cloud':'muse.ai'};
el('home').hidden=!embedded;
for(const [button,panel] of [['assist','agent'],['tips','help']]){
  el(button).onclick=()=>{
    if(button==='assist'&&control)return handoff('手動操作に戻りました');
    el(panel).open=true;
    el(panel).scrollIntoView({block:'nearest'});
    if(panel==='agent')el('prompt').focus({preventScroll:true});
  };
}
document.body.classList.remove('opening');
const {ram,width,height,config,labels}=vm;
document.title=el('heading').textContent=config.title||'xangiOS';
el('tips').hidden=el('help').hidden=!config.help;
el('guideBox').textContent=config.help||'';
el('prompt').value=config.prompt||'';
el('guide').value=config.guide||'';


const display=el('display');
display.width=width;
display.height=height;
display.setAttribute('aria-label',document.title);
if(width<height)document.body.classList.add('portrait');
const ctx=display.getContext('2d',{alpha:false});
const frame=new ImageData(width,height),pixels=new Uint32Array(frame.data.buffer);
let background,records;
const activeCommands=()=>ram.subarray(8192,8192+8*ram[27]);
function paint(){
  const active=activeCommands();
  if(background===ram[28]&&records.length===active.length&&active.every((v,i)=>v===records[i]))return;
  vm.draw(pixels);
  ctx.putImageData(frame,0,0);
  background=ram[28];
  records=active.slice();
}

let timer,control,context,voice,master,broken=false,press;
const samples=[],playing=new Set();
function prepareAudio(){
  try{
    if(!context){
      context=new AudioContext();
      master=context.createDynamicsCompressor();
      master.threshold.value=-10;
      master.ratio.value=5;
      master.attack.value=.003;
      master.release.value=.13;
      master.connect(context.destination);
    }
    if(context.state==='suspended')context.resume().catch(()=>{});
  }catch{/* Audio is optional. */}
}
function beep(hz,ms,volume){
  if(!context||volume<=0)return;
  if(hz<0){
    const id=-hz-1,pcm=vm.clips[id];
    if(!pcm)return;
    if(!samples[id]){
      const b=context.createBuffer(1,pcm.length,16000);
      b.copyToChannel(pcm,0);
      samples[id]=b;
    }
    if(playing.size>=4){
      const oldest=playing.values().next().value;
      oldest.stop();playing.delete(oldest);
    }
    const sound=context.createBufferSource(),gain=context.createGain();
    sound.buffer=samples[id];
    gain.gain.value=Math.min(volume,100)/100;
    sound.connect(gain).connect(master);
    sound.onended=()=>playing.delete(sound);
    playing.add(sound);
    sound.start();
    return;
  }
  if(!hz||ms<=0)return;
  hz=Math.min(hz,12000);
  ms=Math.min(ms,2000);
  const o=context.createOscillator(),g=context.createGain(),t=context.currentTime;
  voice?.stop();
  voice=o;
  o.frequency.value=hz;
  g.gain.setValueAtTime(.065*Math.min(volume,100)/100,t);
  g.gain.exponentialRampToValueAtTime(.0001,t+ms/1000);
  o.connect(g).connect(context.destination);
  o.start(t);o.stop(t+ms/1000);
}
function send(...args){
  if(broken||paused)return;
  try{
    const {sounds,restored}=vm.event(...args);
    if(restored&&control)handoff('読み込みが完了し、手動操作に戻りました');
    paint();
    if(ram[588]<=0){
      for(const sound of playing)sound.stop();
      playing.clear();voice?.stop();voice=undefined;
    }else for(const sound of sounds)beep(...sound);
    if(ram[30]&&!timer)timer=setInterval(()=>send(2),100);
    if(!ram[30]&&timer){clearInterval(timer);timer=undefined}
  }catch(e){
    broken=true;clearInterval(timer);handoff('実行停止 '+e.message);
    throw e;
  }
}

function point(e){
  const box=display.getBoundingClientRect();
  const px=(v,d,n)=>Math.min(n-1,Math.max(0,Math.floor(n*v/d)));
  return [px(e.clientX-box.left,box.width,width),px(e.clientY-box.top,box.height,height)];
}
display.onpointerdown=e=>{
  if(press||e.button!==0||broken)return;
  if(control)return handoff('手動操作に戻りました');
  prepareAudio();
  display.setPointerCapture(e.pointerId);
  press={id:e.pointerId,start:point(e),time:e.timeStamp};
};
display.onpointercancel=display.onlostpointercapture=e=>{
  if(press?.id===e.pointerId)press=undefined;
};
display.oncontextmenu=e=>e.preventDefault();
display.onpointerup=e=>{
  if(press?.id!==e.pointerId)return;
  const {start:[sx,sy],time}=press;
  press=undefined;
  const [x,y]=point(e);
  const requested=ram[590];
  if(Math.max(Math.abs(x-sx),Math.abs(y-sy))>=12)send(4,x,y,sx,sy);
  else send(e.timeStamp-time>=600?5:1,x,y);
  if(config.handoff&&!requested){
    if(ram[590]===-1){
      if(embedded)leave();
      else send(7,4);
    }else if(ram[590]===1){
      if(online())startControl();
      else{
        send(7,2);
        log(embedded?'シェルの AI が無効です。':'オフライン版です。AI への指示から手動で操作を試せます。');
      }
    }
  }
};

const observe=history=>describeState(vm,history);
function handoff(text){
  control?.abort();control=undefined;
  if(!broken&&config.handoff&&ram[590]===1)send(7,0);
  el('assist').textContent='AI への指示';showSource();
  el('stop').disabled=true;el('go').disabled=broken||!online();log(text);
}
el('stop').onclick=()=>handoff('手動操作に戻りました');
function applyCommand(action){
  if(Array.isArray(action)){
    send(...(action.length===2?[1,...action]:action));
    if(config.handoff&&ram[590]===-1){
      if(embedded)leave();
      else send(7,4);
    }else if(config.handoff&&!control&&ram[590]===1)send(7,0);
  }
}
function leave(){
  if(!embedded||paused)return;
  handoff('');
  if(config.handoff&&ram[590]===-1)send(7,3);
  paused=true;press=undefined;
  clearInterval(timer);timer=undefined;
  for(const sound of playing)sound.stop();
  playing.clear();voice?.stop();voice=undefined;
  el('agent').open=el('help').open=false;
  session=undefined;
  parent.postMessage('xos-home',location.origin);
}
function showSource(){
  el('hash').textContent=online()?'シェル · '+names[session.model]:el('hash').title.slice(0,12);
}
function settings(){
  showSource();
  el('shellModel').textContent=online()?'シェルと同じ AI　'+names[session.model]:
    embedded?'シェルの AI は無効です。':'オフラインでの操作';
  el('notice').hidden=el('go').parentNode.hidden=!online();
  el('handoffNotice').hidden=!online()||!config.handoff;
  el('go').disabled=!online()||broken;
  el('command').value=el('share').value='';
}
if(embedded){
  el('home').onclick=leave;
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!e.isComposing){e.preventDefault();leave()}
  });
  window.addEventListener('message',e=>{
    if(e.origin!==location.origin||e.source!==parent)return;
    if(e.data==='xos-close')return leave();
    if(!paused||e.data?.type!=='xos-open')return;
    session=e.data;paused=false;
    el('prompt').value=session.goal||config.prompt||'';
    el('guide').value=config.guide||'';
    settings();log('');window.scrollTo(0,0);
    if(ram[30]&&!timer)timer=setInterval(()=>send(2),100);
  });
}
el('copy').onclick=async()=>{
  const share=el('share');
  share.value=[el('prompt').value,el('guide').value,width+'×'+height,
    '次の操作を1行で返して。tap X Y / hold X Y / drag X1 Y1 X2 Y2 / wait / done',observe([])].join('\n');
  share.select();
  try{
    await navigator.clipboard.writeText(share.value);
    el('copy').textContent='コピー済み ・ 最新の状態を再取得';
  }catch{el('copy').textContent='下の選択範囲を手動でコピーしてください'}
};
el('apply').onclick=()=>{
  const input=el('command'),action=parseCommand(input.value.trim(),width,height);
  if(!action)return log('操作を1行で入力してください。例　tap 100 200');
  prepareAudio();
  input.value=el('share').value='';
  el('copy').textContent='指示と状態をコピー';
  log(action==='done'?'操作を終了しました':action==='wait'?'待機中':'一手実行しました');
  applyCommand(action);
  display.scrollIntoView({block:'center'});
};
el('go').onclick=()=>startControl();
async function startControl(){
  if(control||broken||press||!online())return;
  const prompt=el('prompt').value.trim();
  if(!prompt){
    if(config.handoff&&ram[590]===1)send(7,0);
    return log('指示を入力してください');
  }
  const name=names[session.model];
  if(config.handoff&&ram[590]===1)send(7,1);
  el('assist').textContent='AI を止める';
  el('hash').textContent=name+' が操作中';
  display.scrollIntoView({block:'center'});
  prepareAudio();
  control=new AbortController();
  const {signal}=control,history=[];
  el('stop').disabled=false;el('go').disabled=true;
  try{
    while(!signal.aborted){
      log(name+' が次の操作を考えています\n'+history.slice(-3).join(' / '));
      const response=await fetch('./turn',{method:'POST',signal,headers:{'content-type':'application/json'},
        body:JSON.stringify({token:session.token,prompt:prompt+'\n'+el('guide').value,state:observe(history),
          scene:[ram[27],ram[28],...activeCommands()]})});
      if(!response.ok)throw Error();
      const {command}=await response.json();
      if(signal.aborted)return;
      const action=parseCommand(command,width,height);
      if(!action)throw Error();
      if(action==='done')return handoff(name+' から操作が戻りました');
      history.push(command);
      if(history.length>10)history.shift();
      applyCommand(action);
      await new Promise(resolve=>setTimeout(resolve,action==='wait'?1000:350));
    }
  }catch{
    if(!signal.aborted){
      if(config.handoff&&ram[590]===1)send(7,2);
      handoff(name+' に接続できないか、応答を読めませんでした。手動操作に戻りました');
    }
  }
}
if(binary||embedded){paused=false;send(0);paused=embedded;if(paused){clearInterval(timer);timer=undefined}}
else {
  // choosePackage already ran boot, including any save or load request.
  paint();
  if(ram[30])timer=setInterval(()=>send(2),100);
}
settings();
if(embedded)parent.postMessage('xos-ready',location.origin);
