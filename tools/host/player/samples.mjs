// Store each effect once. App code selects clips by 1-based index.
import {lstatSync, readFileSync} from 'node:fs';
import {join} from 'node:path';

function readWave(path){
  const st=lstatSync(path);
  const invalid=()=>{throw Error('Expected 16 kHz mono PCM16 WAV (up to 3 s): '+path)};
  if(!st.isFile()||st.size<46||st.size>128*1024)invalid();
  const wav=readFileSync(path);
  const tag=i=>wav.toString('latin1',i,i+4);
  const u32=i=>wav.readUInt32LE(i),u16=i=>wav.readUInt16LE(i);
  if(tag(0)!=='RIFF'||u32(4)+8!==wav.length||tag(8)!=='WAVE')invalid();
  let format=false,pcm;
  for(let pos=12;pos<wav.length;){
    if(pos+8>wav.length)invalid();
    const id=tag(pos),n=u32(pos+4),at=pos+8;
    pos=at+n+(n%2);
    if(pos>wav.length)invalid();
    if(id==='fmt '){
      if(format||n<16||u16(at)!==1||u16(at+2)!==1||u32(at+4)!==16000||
        u32(at+8)!==32000||u16(at+12)!==2||u16(at+14)!==16)invalid();
      format=true;
    }
    if(id==='data'){
      if(pcm||!format||!n||n>96000||n%2)invalid();
      pcm=wav.subarray(at,at+n);
    }
  }
  if(!pcm)invalid();
  return pcm;
}

export function packSamples(assets,files=[]){
  if(!Array.isArray(files)||files.length>32)throw Error('Expected up to 32 sounds');
  if(!files.length)return Buffer.alloc(0);
  const header=Buffer.alloc(8);
  header.write('SFX1');
  header.writeUInt32LE(files.length,4);
  const clips=files.map(file=>{
    if(typeof file!=='string'||!/^[a-zA-Z0-9_-]+\.wav$/.test(file))throw Error('Invalid sound filename');
    const pcm=readWave(join(assets,'sounds',file));
    const record=Buffer.alloc(4+Math.ceil(pcm.length/4)*4);
    record.writeUInt32LE(pcm.length/2);
    pcm.copy(record,4);
    return record;
  });
  return Buffer.concat([header,...clips]);
}
