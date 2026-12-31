"use strict";
// Fixed raw I/O adapter. No key map, numeric formatting or app-specific hit tests.
const get = id => document.getElementById(id);
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
const cells = Array.from({length:24}, () => {
  const li = document.createElement("li");
  document.querySelector("ol").append(li);
  return li;
});
let art, revision, ready = false, pending = Promise.resolve();

function tile(id) {
  if (id === 0) return;
  if (id < 1 || id > 256) throw Error("tile");
  const at = 512 + (id - 1) * 8;
  const x = art.getUint8(at), y = art.getUint8(at+1);
  const w = art.getUint8(at+2), h = art.getUint8(at+3);
  const start = art.getUint32(at+4, true);
  if (!w || !h || x+w > 90 || y+h > 160 || start < 2560 || start + w*h > art.byteLength)
    throw Error("atlas");
  const image = ctx.createImageData(w,h);
  for (let i=0; i<w*h; i++) {
    const rgb = art.getUint16(2*art.getUint8(start+i), true);
    image.data[4*i] = (rgb>>11)*255/31;
    image.data[4*i+1] = ((rgb>>5)&63)*255/63;
    image.data[4*i+2] = (rgb&31)*255/31;
    image.data[4*i+3] = 255;
  }
  ctx.putImageData(image,x,y);
}
function fail(error) {
  ready = false;
  get("status").textContent = error.message === "409" ? "ほかの画面で変更されました" : "入出力エラー";
  get("reload").hidden = false;
}
async function update(action) {
  const result = await fetch(action ? "/api/key" : "/api/state", action ? {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({revision,action})
  } : {});
  if (!result.ok) throw Error(String(result.status));
  const data = await result.json();
  // A new canvas needs the full screen. Live input only needs this frame.
  const tiles = action ? [3,4,13,14,15,16,17].map(i => data.cells[i]) : data.tiles;
  for (const id of tiles) tile(id);
  cells.forEach((li,i) => { li.textContent = String(data.cells[i]); });
  get("cpu").textContent = "SUBLEQ / " + data.cpu.toUpperCase();
  revision = data.revision;
  get("status").textContent = "保存済み";
}
function send(frame) {
  if (ready) pending = pending.then(() => ready && update(frame)).catch(fail);
}
canvas.addEventListener("pointerdown", event => {
  const r = canvas.getBoundingClientRect();
  send([Math.floor((event.clientX-r.left)*90/r.width),
        Math.floor((event.clientY-r.top)*160/r.height), -1]);
});
document.addEventListener("keydown", event => {
  if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing || event.repeat) return;
  if (event.target.closest("button,summary") && ["Enter"," "].includes(event.key)) return;
  const scalar = Array.from(event.key).length === 1 ? event.key.codePointAt(0)
    : {Enter:13, Escape:27}[event.key];
  if (typeof scalar !== "number") return;
  event.preventDefault();
  send([0,0,scalar]);
});
get("reload").onclick = () => location.reload();
function resize(large) {
  canvas.classList.toggle("large", large);
  get("scale").textContent = large ? "標準" : "拡大";
}
get("scale").onclick = () => {
  resize(!canvas.classList.contains("large"));
  try { localStorage.setItem("panel.zoom", String(canvas.classList.contains("large"))); } catch {}
  canvas.focus({preventScroll:true});
};
try { resize(localStorage.getItem("panel.zoom") === "true"); } catch {}
fetch("/panel.bin").then(r => r.arrayBuffer()).then(async buffer => {
  art = new DataView(buffer);
  await update();
  ready = true;
}).catch(fail);
