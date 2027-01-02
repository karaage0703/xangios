// Render only the app's display list, using the matching local package.
// Never accept image paths, screenshots of the desktop or guest code here.
import {crc32,deflateSync} from 'node:zlib';

function chunk(tag,bytes){
  const out=Buffer.alloc(12+bytes.length);
  out.writeUInt32BE(bytes.length);
  out.write(tag,4,4,'ascii');
  bytes.copy(out,8);
  out.writeUInt32BE(crc32(out.subarray(4,-4)),out.length-4);
  return out;
}

function png({width,height,draw},frame){
  const pixels=new Uint32Array(width*height);
  draw(pixels,frame);
  const header=Buffer.alloc(13);
  header.writeUInt32BE(width);
  header.writeUInt32BE(height,4);
  header.set([8,2],8);
  const rows=Buffer.alloc((1+3*width)*height);
  let at=0,pos=0;
  for(let y=0;y<height;y++){
    at++; // PNG row filter 0
    for(let x=0;x<width;x++){
      const rgba=pixels[pos++];
      rows[at++]=rgba;
      rows[at++]=rgba>>>8;
      rows[at++]=rgba>>>16;
    }
  }
  return Buffer.concat([Buffer.from('89504e470d0a1a0a','hex'),chunk('IHDR',header),
    chunk('IDAT',deflateSync(rows,{level:2})),chunk('IEND',Buffer.alloc(0))]);
}

function color(n){return '#'+(n&0xffffff).toString(16).padStart(6,'0')}

export function screenView(vm,scene){
  if(!Array.isArray(scene)||!Number.isInteger(scene[0])||scene[0]<0||scene[0]>512||
     scene.length!==2+scene[0]*8||!scene.every(n=>n===(n|0)))throw Error('Invalid app display');
  const frame=new Int32Array(16384);
  frame[27]=scene[0];
  frame[28]=scene[1];
  frame.set(scene.slice(2),8192);
  vm.validateFrame(frame);
  // Text models can still read captions and locate primitive shapes. Prefer
  // text to repeated decorative tiles when the description has to be cut.
  const text=[],shapes=[];
  for(let i=2;i<scene.length;i+=8){
    const [op,x,y,a,b,c,d,e]=scene.slice(i,i+8);
    if(op===1)shapes.push(`rect ${x} ${y} ${a}x${b} ${color(c)}`);
    if(op===2&&a)shapes.push(`image ${a} at ${x} ${y} scale ${b}%`);
    if(op===3&&a){
      const label=String(vm.labels[a]??'').slice(0,160)
        .replace(/[①②③]/g,k=>{const n=[b,c,d]['①②③'.indexOf(k)];return n<0?'':String(n)});
      text.push(`label ${x} ${y} ${color(e)} ${JSON.stringify(label)}`);
    }
    if(op===4)shapes.push(`line ${x} ${y} to ${a} ${b} ${color(d)}`);
  }
  const description=['Display (x y, origin top left), background '+color(frame[28]),
    ...text,...shapes].join('\n').slice(0,6500);
  return {description,png:()=>png(vm,frame)};
}
