// Host policy for the development shell. These are neither
// XSQT format limits nor settings that an app can raise in its own source.
export const appLimits = Object.freeze({
  sourceBytes: 16 * 1024,
  maxModules: 1024,
  pageWords: 1024,
  maxPages: 262144,
  dirtyPages: 16384,
  residentModules: 16,
  dispatches: 32,
  defaultWords: 2048,
  maxWords: 65536,
  observeWords: 4096,
  actionWords: 32,
  transfers: 20000,
  copyWords: 40960000,
  instructions: 5000000,
  includingStages: 50000000,
  bootFactor: 16,
});

// Each transfer can execute the controller and one bounded leaf. The
// instruction counts are conservative upper bounds, not elapsed CPU time.
export function transferLimit(size, leaf, boot) {
  const scale = boot ? appLimits.bootFactor : 1;
  return Math.floor(Math.min(appLimits.transfers,
    scale * appLimits.instructions / size,
    scale * appLimits.includingStages / (size + leaf)));
}
