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

function execute(port, image, ram, fuel, stages = [], limits, copies) {
  if (typeof stages === 'number') {
    copies = stages;
    stages = [];
  }
  if (!(ram instanceof Int32Array)) throw Error('invalid SUBLEQ memory port');
  return install(port, image, ram.length, stages, limits)(ram, fuel, copies);
}

// Keep the program and stage table resident for the lifetime of one
// revision. Only the working cells cross the JS/WASM boundary per event.
export function bindApp(image, words, stages = [], limits) {
  return install(new WebAssembly.Instance(driver).exports, image, words, stages, limits);
}

function install({ memory, __heap_base, xos_transfer_work, xos_chain_work, xos_app_work, xos_module_work },
                 image, words, stages, limits) {
  if (stages.length > 32 ||
      (stages.length && (!(limits instanceof Uint32Array) || limits.length !== 3 * stages.length)))
    throw Error('invalid SUBLEQ memory port');
  const base = __heap_base.value;
  const images = [image, ...stages];
  if (images.some(data => !(data instanceof Uint8Array) || data.length % 4))
    throw Error('unaligned image');
  // struct xos_stage in adapters/arch/ports.h has a 32-byte stride on wasm32.
  const table = base + images.reduce((size, data) => size + data.length, 0);
  const work = table + stages.length * 32;
  const meter = work + words * 4;
  const need = meter + 8 - memory.buffer.byteLength;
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
  const cells = new Int32Array(memory.buffer, work, words);
  const size = image.length, count = stages.length;
  const balance = new Uint32Array(memory.buffer, meter, 2);
  return (ram, fuel, copies, usage) => {
    if (!(ram instanceof Int32Array) || ram.length !== words) throw Error('invalid SUBLEQ memory port');
    cells.set(ram);
    if (usage) {
      if (count) throw Error('module must have one controller');
      balance.set([fuel, copies]);
      const status = xos_module_work(base, size, work, words, meter);
      if (!status) {
        usage.transfers -= fuel - balance[0];
        usage.copies = balance[1];
        ram.set(cells);
      }
      return status;
    }
    const status = copies !== undefined
      ? xos_app_work(base, size, work, words, fuel, count ? table : 0, count, copies)
      : count ? xos_chain_work(base, size, work, words, fuel, table, count)
      : xos_transfer_work(base, size, work, words, fuel);
    ram.set(cells);
    return status;
  };
}
