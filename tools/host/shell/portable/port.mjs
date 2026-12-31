// WebAssembly build of the same XSQT transfer driver as port.node.
// All pointers are byte offsets in private linear memory. No WASI imports.
import { readFileSync } from 'node:fs';

const bytes = readFileSync(new URL('port.wasm', import.meta.url));
const driver = await WebAssembly.compile(bytes);

// Each generated app gets its own linear memory and no imports. Only the
// trusted driver is WebAssembly. An app supplies data for its SUBLEQ port.
export function createPort() {
  return execute.bind(null, new WebAssembly.Instance(driver).exports);
}
export default createPort();

function execute({ memory, __heap_base, xos_transfer_work, xos_chain_work },
                 image, ram, fuel, stages = [], limits) {
  if (!(ram instanceof Int32Array) || stages.length > 32 ||
      (stages.length && (!(limits instanceof Uint32Array) || limits.length !== 3 * stages.length)))
    throw Error('invalid SUBLEQ memory port');
  const base = __heap_base.value;
  const images = [image, ...stages];
  if (images.some(data => !(data instanceof Uint8Array) || data.length % 4))
    throw Error('unaligned image');
  // struct xos_stage in adapters/arch/ports.h has a 32-byte stride on wasm32.
  const table = base + images.reduce((size, data) => size + data.length, 0);
  const work = table + stages.length * 32;
  const need = work + ram.byteLength - memory.buffer.byteLength;
  if (need > 0) memory.grow(Math.ceil(need / 65536));
  const heap = new Uint8Array(memory.buffer);
  let address = base;
  for (const data of images) {
    heap.set(data, address);
    address += data.length;
  }
  address = base + image.length;
  for (let i = 0; i < stages.length; i++) {
    const entry = new Uint32Array(memory.buffer, table + i * 32, 8);
    entry.set([address, stages[i].length]);
    entry.set(limits.subarray(i * 3, i * 3 + 3), 2);
    address += stages[i].length;
  }
  const cells = new Int32Array(memory.buffer, work, ram.length);
  cells.set(ram);
  const status = stages.length
    ? xos_chain_work(base, image.length, work, ram.length, fuel, table, stages.length)
    : xos_transfer_work(base, image.length, work, ram.length, fuel);
  ram.set(cells);
  return status;
}
