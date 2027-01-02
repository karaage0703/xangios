import assert from 'node:assert/strict';
import {deflateSync,inflateSync} from 'node:zlib';

const u32=(b,i)=>b.readUInt32LE(i);

export function unpack(b){
  assert.equal(b.toString('ascii',0,4),'XAZ4');
  const size=u32(b,4),n=Math.ceil(size/65536),offset=i=>u32(b,20+4*i);
  assert.equal(offset(0),20+4*(n+1));
  assert.equal(offset(n),b.length);
  const parts=[];
  for(let i=0;i<n;i++){
    const chunk=b.subarray(offset(i),offset(i+1));
    assert.ok(chunk.length>0&&chunk.length<=65600);
    const page=inflateSync(chunk);
    assert.equal(page.length,Math.min(65536,size-i*65536));
    parts.push(page);
  }
  return Buffer.concat(parts);
}

// Same-size edits keep the prefix and page count, but change compressed offsets.
export function repack(image,raw){
  assert.equal(raw.length,u32(image,4));
  const header=Buffer.from(image.subarray(0,u32(image,20))),parts=[header];
  let offset=header.length;
  for(let i=0;i<raw.length;i+=65536){
    const page=deflateSync(raw.subarray(i,i+65536));
    offset+=page.length;
    header.writeUInt32LE(offset,20+4*parts.length);
    parts.push(page);
  }
  return Buffer.concat(parts);
}
