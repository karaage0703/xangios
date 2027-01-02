// Tap keeps its original [x,y] result. Other gestures include the event kind.
export function parseCommand(text,width=1280,height=720){
  if(text==='wait'||text==='done')return text;
  if(typeof text!=='string'||text.length>24)return;
  const [op,...args]=text.split(' ');
  if(!['tap','hold','drag'].includes(op)||args.length!==(op==='drag'?4:2))return;
  if(!args.every((s,i)=>/^(0|[1-9]\d{0,3})$/.test(s)&&+s<(i%2?height:width)))return;
  const [x,y,a,b]=args.map(Number);
  if(op==='drag')return [4,a,b,x,y];
  return op==='hold'?[5,x,y]:[x,y];
}

const crcTable=Uint32Array.from({length:256},(_,c)=>{
  for(let i=0;i<8;i++)c=(c>>>1)^((c&1)?0xedb88320:0);
  return c;
});
function crc32(data){
  let c=-1;
  for(const b of data)c=(c>>>8)^crcTable[(c^b)&255];
  return (~c)>>>0;
}

// Canvas pixels are RGBA bytes. Quantize only for comparison with the device.
export function screenCRC(pixels){
  const data=new Uint8Array(pixels.length*2);
  let i=0;
  for(const p of pixels){
    const rgb=((p&248)<<8)|((p>>>5)&2016)|((p>>>19)&31);
    data[i++]=rgb; data[i++]=rgb>>>8;
  }
  return crc32(data);
}

export const pageBytes=65536, maxCompressedPage=65600;
export const maxArchiveBytes=1024**3, maxPrefixBytes=5*1024*1024;
export const maxPackageBytes=24+(maxCompressedPage+4)*(maxArchiveBytes/pageBytes);

export function validAppName(name){
  return /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(name) &&
    !/^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/i.test(name);
}

async function inflateInto(input,archive){
  const stream=new Blob([input]).stream().pipeThrough(new DecompressionStream('deflate'));
  const size=archive.length;
  const reader=stream.getReader();
  let offset=0;
  for(;;){
    const {done,value:chunk}=await reader.read();
    if(done)break;
    if(chunk.length>size-offset){
      await reader.cancel();
      throw Error('Bad size');
    }
    archive.set(chunk,offset);
    offset+=chunk.length;
  }
  if(offset!==size)throw Error('Bad size');
}

export async function openPackage(file,wasm,storage){
  if(!(file instanceof Uint8Array)||file.length<28||file.length>maxPackageBytes)throw Error('Invalid XAZ4 package');
  const header=new DataView(file.buffer,file.byteOffset,file.byteLength);
  const at=pos=>header.getUint32(pos,true);
  if(at(0)!==0x345a4158)throw Error('Expected XAZ4. Rebuild the app from source.');
  const size=at(4),width=at(8),height=at(12);
  if(!((width===1280&&height===720)||(width===720&&height===1280)))throw Error('Bad dimensions');
  if(size<28||size>maxArchiveBytes||size%4)throw Error('Bad size');
  const pages=Math.ceil(size/pageBytes),first=20+4*(pages+1);
  const offset=i=>at(20+4*i);
  if(file.length<first||offset(0)!==first||offset(pages)!==file.length)throw Error('Bad page table');
  const prefix=at(16);
  if(prefix<28||prefix%4||prefix>Math.min(size,maxPrefixBytes))throw Error('Bad prefix');
  // Validate every span before allocating the expanded archive.
  for(let i=0;i<pages;i++){
    const length=offset(i+1)-offset(i);
    if(length<=0||length>maxCompressedPage)throw Error('Bad page size');
  }
  const archive=new Uint8Array(size);
  for(let i=0;i<pages;i++){
    await inflateInto(file.subarray(offset(i),offset(i+1)),archive.subarray(i*pageBytes,(i+1)*pageBytes));
  }
  const key='xangiOS:'+crc32(file).toString(16).padStart(8,'0');
  return openImage(archive,wasm,width,height,key,storage,prefix);
}

function openImage(bytes,wasm,width,height,key,storage,prefix){
  const check=(ok,reason='Invalid XAR2')=>{if(!ok)throw Error(reason)};
  check(bytes.length>=28&&bytes.length%4===0);
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
  const get=i=>view.getUint32(i*4,true);
  const words=get(2),count=get(3);
  check(get(0)===0x32524158&&get(1)===bytes.length&&words===16384&&count>0&&count<=1024);
  check(4*(6+count)<=bytes.length&&get(4+count)===bytes.length);
  const total=get(5+count),dataStart=4*(6+count+5*total),dataEnd=get(4);
  check(dataStart+4<=prefix&&prefix<=dataEnd&&dataEnd<=bytes.length);
  // Metadata is data only. Neither the server nor the page evaluates app strings.
  const flag=get(dataStart/4),length=flag&0x7fffffff;
  let end=dataStart+4+Math.ceil(length/4)*4;
  check(length>0&&length<=262144&&end<=prefix,'Invalid metadata');
  const {ui:config,labels}=JSON.parse(new TextDecoder('utf-8',{fatal:true})
    .decode(bytes.subarray(dataStart+4,dataStart+4+length)));
  check(config&&labels&&typeof config==='object'&&typeof labels==='object','Invalid metadata');
  const clips=[];
  if(flag>>>31){
    for(let i=dataStart+4+length;i<end;i++)check(bytes[i]===0,'Invalid metadata padding');
    check(end+8<=prefix&&get(end/4)===0x31584653,'Invalid SFX1');
    const count=get(end/4+1);
    check(count>0&&count<=32,'Invalid clip count');
    end+=8;
    for(let i=0;i<count;i++){
      check(end+4<=prefix,'Missing clip');
      const size=get(end/4);
      end+=4;
      const padded=4*Math.ceil(size/2);
      check(size>0&&size<=48000&&end+padded<=prefix,'Invalid clip size');
      if(size%2)check(view.getUint16(end+size*2,true)===0,'Invalid clip padding');
      const clip=new Float32Array(size);
      for(let j=0;j<size;j++)clip[j]=view.getInt16(end+2*j,true)/32768;
      clips.push(clip);
      end+=padded;
    }
  }
  check(prefix===end,'Bad prefix');
  const assets=[null];
  for(let id=1;id<=total;id++){
    const at=6+count+5*(id-1),w=get(at),h=get(at+1);
    if(!w&&!h){assets.push(null);continue}
    const px=get(at+2)|0,py=get(at+3)|0,offset=get(at+4);
    check(h>0&&(!w||(w<=width&&h<=height)),'Asset dimensions '+id);
    check(offset%4===0&&offset>=end&&offset+4*(w||1)*h<=dataEnd,'Asset offset '+id);
    assets.push({w,h,px,py,base:offset/4});
  }
  function checkGlyph(id){
    const g=assets[id];
    check(g?.w&&g.h===32&&g.px===0&&g.py===16,'Invalid glyph '+id);
  }
  let digits=false;
  for(const asset of assets){
    if(asset?.w!==0)continue;
    for(let i=0;i<asset.h;i++){
      const code=get(asset.base+i)|0;
      if(code>0)checkGlyph(code);
      else{
        check(code>=-3&&code<=-1,'Invalid text argument');
        digits=true;
      }
    }
  }
  if(digits)for(let id=1;id<=10;id++)checkGlyph(id);

  function validateFrame(state){
    check((state[30]===0||state[30]===1)&&state[27]>=0&&state[27]<=512,'Invalid frame');
    for(let i=0;i<state[27];i++){
      const at=8192+8*i,op=state[at],id=state[at+3],scale=state[at+4];
      check(op>=0&&op<=4,'Invalid op '+i);
      if(op===2&&id)check(assets[id]?.w&&scale>=1&&scale<=400,'Invalid image '+i);
      if(op===3&&id)check(assets[id]?.w===0,'Invalid text '+i);
      if(op===4)check(state[at+5]>0,'Invalid line width '+i);
    }
  }
  const {memory,__heap_base,xos_module_work}=new WebAssembly.Instance(new WebAssembly.Module(wasm)).exports;
  const modules=Array.from({length:count},(_,i)=>{
    const base=get(4+i),end=get(5+i);
    check(base%4===0&&end>=base+24&&end<=bytes.length&&get(base/4)===0x54515358);
    const index=base/4,cost=get(index+5),length=get(index+4);
    check(get(index+1)===1&&get(index+2)===1&&get(index+3)===20&&cost>0&&cost<=65535&&
      length===4+6*cost&&end-base===20+Math.ceil(length/4)*4,"Invalid XSQT");
    return {base,n:end-base,cost};
  });
  // Reserve one reusable XSQT slot. Grow before taking views into WASM memory.
  const start=__heap_base.value,capacity=Math.max(...modules.map(m=>m.n));
  const ptr=start+capacity,meter=ptr+4*words;
  const missing=meter+8-memory.buffer.byteLength;
  if(missing>0)memory.grow(Math.ceil(missing/65536));
  const program=new Uint8Array(memory.buffer,start,capacity);
  const next=new Int32Array(memory.buffer,ptr,words), ram=new Int32Array(words);
  const budget=new Uint32Array(memory.buffer,meter,2);
  // Both dispatches run on the work buffer. Publish only a complete frame.
  function execute(kind,x,y,sx,sy){
    next.set([kind,x,y],24);
    next[584]=sx;
    next[585]=sy;
    let left=20000,used=0,id=0,limit=kind===0?80000000:5000000;
    budget[1]=40960000;
    const trace=[];
    for(let n=0;n<32;n++){
      const m=modules[id];
      check(m,'Module '+id);
      next.fill(0,576,580);
      const fuel=Math.min(left,Math.floor((limit-used)/m.cost));
      budget[0]=fuel;
      program.set(bytes.subarray(m.base,m.base+m.n));
      const status=fuel?xos_module_work(start,m.n,ptr,words,meter):-1;
      if(status||next[577])throw Error('Module '+id+' status '+status+' fuel '+fuel+' trace '+JSON.stringify(trace));
      const size=(fuel-budget[0])*m.cost;
      used+=size; left-=fuel-budget[0]; trace.push([id,size]);
      id=next[576];
      if(!id){
        next.fill(0,576,580);
        validateFrame(next);
        return {used,trace};
      }
    }
    throw Error('Dispatch limit');
  }
  let slot;
  function transfer(request){
    if(request===1){
      const data=Array.from(next).join(',');
      const value=crc32(new Uint8Array(next.buffer,ptr,next.byteLength))+':'+data;
      if(storage===undefined)slot=value;
      else storage.setItem(key,value);
      return;
    }
    const value=storage===undefined?slot:storage.getItem(key);
    check(typeof value==='string'&&value.length<=12*words+11,'Missing save');
    const [sum,data,...extra]=value.split(':');
    check(!extra.length&&data,'Invalid save');
    const saved=Int32Array.from(data.split(','));
    check(saved.length===words&&saved.join(',')===data&&saved[586]===0&&
      String(crc32(new Uint8Array(saved.buffer)))===sum,'Invalid save');
    validateFrame(saved);
    next.set(saved);
  }
  function event(kind,x=0,y=0,sx=0,sy=0){
    const inside=(v,n)=>Number.isInteger(v)&&v>=0&&v<n;
    check([0,1,2,4,5,7].includes(kind)&&inside(x,width)&&inside(y,height)&&
      inside(sx,width)&&inside(sy,height),'Bad input');
    next.set(ram);
    const sounds=[];
    function dispatch(...input){
      // A load changes the counter between dispatches, never within one.
      const serial=next[596];
      const result=execute(...input);
      if(next[596]!==serial&&next[588]>0){
        const source=next[594];
        check(source>=-clips.length,'Invalid sound selector');
        sounds.push([source,source<0?0:next[595],next[588]]);
      }
      return result;
    }
    const result=dispatch(kind,x,y,kind===4?sx:0,kind===4?sy:0);
    const request=next[586];
    if(request===1||request===2){
      next[586]=0;
      try{
        transfer(request);
        next[587]=request;
      }catch{
        next[587]=-1;
      }
      result.restored=next[587]===2;
      // Handoff requests belong to the live session, never to a saved game.
      if(result.restored)next[590]=0;
      const reply=dispatch(6,0,0,0,0);
      next[586]=0;
      result.used+=reply.used;
      result.trace.push(...reply.trace);
    }
    ram.set(next);
    result.sounds=sounds;
    return result;
  }
  // An AI observation may use a remote frame from the same immutable package.
  // Rendering it must never modify the running app or dispatch guest code.
  function draw(pixels,frame=ram){
    check(pixels instanceof Uint32Array&&pixels.length===width*height,'Invalid pixels');
    validateFrame(frame);
    const color=rgb=>0xff000000|(rgb&255)<<16|(rgb&65280)|(rgb>>16&255);
    function rect(x,y,w,h,ink){
      const left=Math.max(0,x),right=Math.min(width,x+w);
      if(left>=right)return;
      for(let r=Math.max(0,y);r<Math.min(height,y+h);r++)pixels.fill(ink,r*width+left,r*width+right);
    }
    function blit(asset,x,y,scale,ink){
      const {w,h,px,py,base}=asset;
      x-=Math.trunc(px*scale/100);
      y-=Math.trunc(py*scale/100);
      const right=Math.min(width,x+Math.trunc(w*scale/100));
      const bottom=Math.min(height,y+Math.trunc(h*scale/100));
      if(x>=right||right<=0)return;
      for(let r=Math.max(0,y);r<bottom;r++){
        const row=base+w*Math.floor((r-y)*100/scale);
        for(let col=Math.max(0,x);col<right;col++){
          const rgb=get(row+Math.floor((col-x)*100/scale));
          if(rgb!==0xffffffff)pixels[r*width+col]=ink??color(rgb);
        }
      }
    }
    function text(asset,x,y,args,ink){
      const numbers=args.map(n=>n<0?'':String(n));
      function* glyphs(){
        for(let i=0;i<asset.h;i++){
          const code=get(asset.base+i)|0;
          if(code>0)yield assets[code];
          else for(const digit of numbers[-code-1])yield assets[Number(digit)+1];
        }
      }
      let advance=0;
      for(const glyph of glyphs())advance+=glyph.w;
      x-=Math.floor(advance/2);
      for(const glyph of glyphs()){
        if(x>=width)break;
        blit(glyph,x,y,100,ink);
        x+=glyph.w;
      }
    }
    function line(x,y,a,b,size,ink){
      // Union of Bresenham's square stamps per visible major-axis column.
      // Skip offscreen steps without changing the rounding phase at the edge.
      const steep=Math.abs(b-y)>Math.abs(a-x);
      const [u,v,endU,endV]=steep?[y,x,b,a]:[x,y,a,b];
      const length=Math.abs(endU-u),rise=Math.abs(endV-v);
      const half=Math.floor(size/2),tail=size-half-1;
      const start=Math.max(0,Math.min(u,endU)-half);
      const stop=Math.min((steep?height:width)-1,Math.max(u,endU)+tail);
      function minor(step){
        if(!length)return v;
        const offset=length*rise<=Number.MAX_SAFE_INTEGER/2
          ? Math.floor((step*rise+Math.floor(length/2))/length)
          : Number((BigInt(step)*BigInt(rise)+BigInt(length)/2n)/BigInt(length));
        return v+Math.sign(endV-v)*offset;
      }
      for(let p=start;p<=stop;p++){
        const pos=endU>=u?p-u:u-p;
        const first=minor(Math.max(0,pos-(endU>=u?tail:half)));
        const last=minor(Math.min(length,pos+(endU>=u?half:tail)));
        const low=Math.min(first,last)-half,span=Math.abs(last-first)+size;
        if(steep)rect(low,p,span,1,ink);
        else rect(p,low,1,span,ink);
      }
    }
    pixels.fill(color(frame[28]));
    for(let i=0;i<frame[27];i++){
      const at=8192+8*i;
      const [op,x,y,a,b,c,d,e]=frame.subarray(at,at+8);
      if(op===1)rect(x,y,a,b,color(c));
      if(op===2&&a)blit(assets[a],x,y,b);
      if(op===3&&a)text(assets[a],x,y,[b,c,d],color(e));
      if(op===4)line(x,y,a,b,c,color(d));
    }
  }
  return {ram,event,draw,validateFrame,width,height,config,labels,clips};
}

// Read only published controls and the ranges selected by the app.
export function describeState({ram,config,labels},history){
  const read=(first,count)=>{
    if(!Number.isInteger(first)||!Number.isInteger(count)||first<0||count<0||first+count>ram.length)
      throw Error('Invalid observation range');
    return Array.from(ram.subarray(first,first+count));
  };
  const lines=[];
  if(config.controls){
    const {start,count,values,status}=config.controls;
    lines.push('画面 '+(labels[ram[status]]??''),'表示名 X Y 操作可否');
    for(let i=0;i<count&&i<128;i++){
      const [x,y,,,id,action]=read(start+8*i,6);
      if(!id)continue;
      const caption=labels[id]?.replace(/[①②③]/gu,v=>ram[values['①②③'.indexOf(v)]+i])??'';
      lines.push([caption,x,y,action?'tap':'label'].join(' '));
    }
  }
  for(const [start,n] of config.observe??[])lines.push('RAM '+start+'..'+(start+n-1)+' '+read(start,n));
  if(config.map){
    const {count,columns}=config.map;
    const [n]=read(count,1);
    const data=columns.map(base=>read(base+1,n));
    const rows=Array.from({length:n},(_,i)=>data.map(column=>column[i]));
    lines.push('Map 1..'+n+' columns '+columns+' '+JSON.stringify(rows));
  }
  lines.push('Recent inputs '+history.join(', '));
  return lines.join('\n');
}
